"""
Médico 360 — Camada de abstração para providers de IA.
Providers por tipo, modelos vêm do banco (model_pricing).
O prompt de sistema é obrigatório: quem chama manda o do modo (ver
`_exigir_prompt_de_sistema`).

Todos os providers reutilizam o httpx.AsyncClient compartilhado
(app.core.http_client) para aproveitar keep-alive de conexões; o timeout
continua sendo aplicado por-requisição.
"""

import asyncio
import json as json_lib
import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass

from app.core.citacoes_fonte import Citacao, criar_citacao
from app.core.config import get_settings
from app.core.dado_delimitado import AVISO_ANEXOS, delimitar
from app.core.http_client import get_client, get_stream_client
from app.core.telemetry import _set_llm_output, async_llm_span, start_llm_span
from app.middleware.dlp import sanitize_prompt_async

logger = logging.getLogger(__name__)
settings = get_settings()


WEB_SEARCH_COST_USD: dict[str, float] = {
    "anthropic": 0.01,
    "openai": 0.025,
    "google": 0.0,
    "perplexity": 0.0,
}


def _citacoes_perplexity(data: dict) -> list[Citacao] | None:
    """
    Fontes de uma resposta da Perplexity.

    A API expõe as mesmas fontes de duas formas: `search_results`, com
    `{title, url, date}`, e o campo legado `citations`, um array só de URLs.
    Preferimos o primeiro — é o único que tem título — e caímos no segundo
    quando ele não vem, o que mantém o comportamento antigo intacto para
    respostas (ou versões da API) que só trazem o legado.
    """
    resultados = data.get("search_results")
    if isinstance(resultados, list) and resultados:
        achadas = [
            cit for r in resultados
            if isinstance(r, dict)
            if (cit := criar_citacao(r.get("url"), r.get("title"))) is not None
        ]
        if achadas:
            return achadas

    legado = data.get("citations")
    if isinstance(legado, list) and legado:
        return [
            cit for u in legado
            if (cit := criar_citacao(u if isinstance(u, str) else None)) is not None
        ] or None
    return None


def _responses_cortada(data: dict) -> bool:
    """Responses API da OpenAI: cortada por limite de tokens.

    `incomplete` também sai por filtro de conteúdo; só o corte de tamanho conta.
    """
    detalhes = data.get("incomplete_details") or {}
    return data.get("status") == "incomplete" and detalhes.get("reason") == "max_output_tokens"


def _motivo_responses(data: dict) -> str | None:
    """Responses API: o motivo do `incomplete`, ou o próprio status."""
    if data.get("status") == "incomplete":
        return (data.get("incomplete_details") or {}).get("reason") or "incomplete"
    return data.get("status")


@dataclass
class ProviderResponse:
    """Resposta padronizada de qualquer provider."""
    text: str
    tokens_in: int | None = None
    tokens_out: int | None = None
    model_id: str = ""
    provider: str = ""
    # Fontes citadas pela busca web. `Citacao` carrega URL E título — os quatro
    # provedores enviam o título junto com o resultado, e por muito tempo a
    # extração descartava, deixando a tela mostrar URL crua. Ver
    # `app/core/citacoes_fonte.py`.
    citations: list[Citacao] | None = None
    search_cost_usd: float = 0.0
    # Consumo de ferramentas integradas, quando o provider as executa do lado
    # dele (hoje, só a Maritaca). `search_cost_usd` acima não serve: ele é um
    # valor JÁ convertido em dólar, com preço fixo por busca, enquanto aqui o
    # custo depende de GB processados, páginas lidas e minutos de execução —
    # grandezas diferentes, cada uma com sua tabela.
    #
    # Guardar o dado CRU (e não o dólar) é deliberado: a conversão depende de
    # uma tabela de preços que muda, e um custo calculado com a tabela errada
    # é pior que um custo não calculado, porque parece certo.
    tool_usage: dict | None = None
    # O modelo parou por limite de tokens, e não porque terminou. Quem mostra a
    # resposta ao médico anexa o aviso: ver `app/services/resposta_truncada.py`.
    truncado: bool = False
    # O motivo de parada como o provedor devolve (`end_turn`, `max_tokens`,
    # `refusal`, `stop`, `length`, `STOP`, `SAFETY`...). `truncado` é a leitura
    # que o produto usa; este é o dado cru, para a avaliação (C35) separar
    # recusa e filtro de conteúdo de um fim normal.
    motivo_parada: str | None = None
    # Tokens de cache da Anthropic, que a API informa FORA de `tokens_in`.
    # Sem eles o cache não entrava no custo (C28). Os outros provedores não
    # preenchem.
    cache_leitura: int | None = None
    cache_escrita: int | None = None


@dataclass
class StreamToken:
    """Token individual para streaming."""
    delta: str
    done: bool = False
    tokens_in: int | None = None
    tokens_out: int | None = None
    citations: list[Citacao] | None = None
    search_cost_usd: float = 0.0
    # Ver `ProviderResponse.tool_usage`. Só vem no token final (`done=True`).
    tool_usage: dict | None = None
    # Ver `ProviderResponse.truncado`. Só vem no token final (`done=True`).
    truncado: bool = False
    # Ver `ProviderResponse.motivo_parada`. Só vem no token final (`done=True`).
    motivo_parada: str | None = None
    # Ver `ProviderResponse.cache_leitura`. Só vem no token final (`done=True`).
    cache_leitura: int | None = None
    cache_escrita: int | None = None


def normalize_images(image_content: dict | list | None) -> list[dict]:
    """
    Aceita uma imagem só ou uma lista delas.

    O parâmetro nasceu singular (`image_content: dict`) e o agregador ainda
    passa assim. A sessão de exames precisa de várias — um raio-x em duas
    incidências, ou o laudo mais a imagem. Normalizar aqui evita duplicar cada
    assinatura de provider em versões singular e plural.
    """
    if not image_content:
        return []
    if isinstance(image_content, dict):
        return [image_content]
    return list(image_content)


def _exigir_prompt_de_sistema(system_prompt: str | None) -> str:
    """O prompt de sistema de quem chama, ou erro: o provider não tem padrão.

    Até a Q5 do plano-correcoes-2 (2026-12-22), prompt ausente ou vazio virava
    o prompt do agregador: um chamador que esquecesse o do modo respondia ao
    médico com as regras de outro produto, sem erro nenhum. Hoje todo chamador
    (orquestrador e farmácia) manda o prompt do modo.
    """
    if not system_prompt:
        raise ValueError("Chamada de modelo sem prompt de sistema: passe o prompt do modo.")
    return system_prompt


class BaseProvider(ABC):
    """Interface base para todos os providers de IA."""

    @abstractmethod
    async def complete(self, model_id: str, prompt: str, timeout: int = 30, system_prompt: str | None = None, temperature: float = 1.0, web_search: bool = False, image_content: dict | None = None, max_tokens: int = 4096, history: list[dict] | None = None, esforco: str | None = None) -> ProviderResponse:
        ...

    @abstractmethod
    async def stream(self, model_id: str, prompt: str, timeout: int = 30, system_prompt: str | None = None, temperature: float = 1.0, web_search: bool = False, image_content: dict | None = None, max_tokens: int = 4096, history: list[dict] | None = None, esforco: str | None = None) -> AsyncIterator[StreamToken]:
        ...


# ── Anthropic ────────────────────────────────────────────────

class AnthropicProvider(BaseProvider):

    # Versão da ferramenta de busca. A `_20260209` traz filtragem dinâmica e é
    # suportada pelo Sonnet 4.6 (e pela geração seguinte).
    #
    # NÃO declare `code_execution` junto: a filtragem dinâmica já roda execução
    # de código por baixo, e um segundo ambiente declarado confunde o modelo.
    FERRAMENTA_BUSCA = "web_search_20260209"

    # Modelos que REJEITAM `temperature` — a partir do Sonnet 5 e do Opus 5, os
    # parâmetros de sampling (`temperature`, `top_p`, `top_k`) foram removidos da
    # API e um payload que os inclua volta 400.
    #
    # Mandar o parâmetro "por garantia" não é neutro aqui: é a diferença entre o
    # modo clínico funcionar e quebrar em TODA requisição. Mesmo motivo (e mesmo
    # formato) de `OpenAIProvider._NO_TEMPERATURE_PREFIXES`, que existe porque a
    # o-series e o gpt-5 fizeram a mesma remoção antes.
    _NO_TEMPERATURE_PREFIXES = (
        "claude-sonnet-5",
        "claude-opus-5",
        "claude-opus-4-7",
        "claude-opus-4-8",
        "claude-fable-5",
        "claude-mythos-5",
    )

    @classmethod
    def _supports_temperature(cls, model_id: str) -> bool:
        return not model_id.startswith(cls._NO_TEMPERATURE_PREFIXES)

    def _web_search_tool(self) -> list:
        return [{"type": self.FERRAMENTA_BUSCA, "name": "web_search", "max_uses": 5}]

    @staticmethod
    def _com_breakpoint_de_cache(history: list[dict] | None) -> list[dict]:
        """Marca o fim do histórico como ponto de leitura do prompt caching.

        POR QUE NO FIM DO HISTÓRICO, E NÃO NO SYSTEM
        Caching é prefix match, e o mínimo cacheável no Sonnet é 1024 tokens. O
        system prompt clínico tem ~460 (com o sufixo do médico), então um
        breakpoint ali NUNCA criaria entrada — a API não erra, apenas devolve
        `cache_creation_input_tokens: 0`. O que atinge o mínimo é system +
        histórico, e o prefixo cresce a cada turno.

        POR QUE EXPLÍCITO, E NÃO O AUTOMÁTICO
        O breakpoint automático se coloca no último bloco cacheável — que aqui é
        a PERGUNTA ATUAL, única por requisição. Pagaria o prêmio de escrita
        (1,25x) em bytes que ninguém relê, toda vez. Marcar o fim do histórico
        deixa a pergunta depois do corte, que é onde ela deve estar.

        O QUE NÃO É CACHEADO, DE PROPÓSITO
        Em conversa dentro de pasta, `load_context_messages` injeta o bloco de
        trechos ANTES do histórico, e ele é recuperado por similaridade contra a
        pergunta — muda a cada turno e invalida tudo depois dele. Reordenar
        resolveria o cache, mas contraria a decisão de qualidade registrada em
        `orquestrador_shared.load_context_messages` ("é pano de fundo, não a
        última coisa dita"). A escolha foi preservar a qualidade: fora de pasta
        o cache funciona pleno; dentro de pasta, não cacheia. Ver T12 em
        `c6a996e:docs/plano-correcoes.md`.

        NOTA SOBRE ESCOPO: o system prompt carrega especialidade e status do
        médico (`_user_context_suffix`), então o prefixo é por-usuário. O cache
        serve o mesmo médico entre turnos, nunca entre médicos.
        """
        if not history:
            return []

        mensagens = [dict(m) for m in history]
        ultima = mensagens[-1]
        conteudo = ultima.get("content", "")

        # `cache_control` vai num bloco de conteúdo, não na mensagem: uma string
        # solta não tem onde carregá-lo.
        if isinstance(conteudo, str):
            ultima["content"] = [{
                "type": "text",
                "text": conteudo,
                "cache_control": {"type": "ephemeral"},
            }]
        elif isinstance(conteudo, list) and conteudo:
            blocos = [dict(b) if isinstance(b, dict) else b for b in conteudo]
            if isinstance(blocos[-1], dict):
                blocos[-1]["cache_control"] = {"type": "ephemeral"}
            ultima["content"] = blocos
        else:
            return mensagens  # conteúdo em formato inesperado: não marca nada

        return mensagens

    @staticmethod
    def _build_user_content(prompt: str, image_content: dict | list | None) -> list | str:
        imagens = normalize_images(image_content)
        if not imagens:
            return prompt
        # Imagens antes do texto: a Anthropic recomenda essa ordem quando a
        # pergunta se refere ao que está nelas.
        return [
            *(
                {"type": "image", "source": {"type": "base64", "media_type": img["media_type"], "data": img["base64"]}}
                for img in imagens
            ),
            {"type": "text", "text": prompt},
        ]

    async def complete(self, model_id: str, prompt: str, timeout: int = 30, system_prompt: str | None = None, temperature: float = 1.0, web_search: bool = False, image_content: dict | None = None, max_tokens: int = 4096, history: list[dict] | None = None, esforco: str | None = None) -> ProviderResponse:
        sys_prompt = _exigir_prompt_de_sistema(system_prompt)
        client = get_client()
        payload: dict = {
            "model": model_id,
            "max_tokens": max_tokens,
            **({"temperature": temperature} if self._supports_temperature(model_id) else {}),
            "system": sys_prompt,
            "messages": [
                *self._com_breakpoint_de_cache(history),
                {"role": "user", "content": self._build_user_content(prompt, image_content)},
            ],
        }
        if esforco:
            payload["output_config"] = {"effort": esforco}
        if web_search:
            payload["tools"] = self._web_search_tool()
        headers = {
            "x-api-key": settings.anthropic_api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        if web_search:
            headers["anthropic-beta"] = "web-search-2025-03-05"
        async with async_llm_span("anthropic", model_id, prompt) as span:
            resp = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers=headers,
                json=payload,
                timeout=timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            text = "".join(
                block["text"] for block in data["content"] if block["type"] == "text"
            )
            citations: list[Citacao] | None = None
            if web_search:
                # O `web_search_result` traz `title` e `page_age` além da URL.
                citations = [
                    c for block in data["content"]
                    if block.get("type") == "tool_result"
                    for r in (block.get("content") or [])
                    if r.get("type") == "web_search_result"
                    if (c := criar_citacao(r.get("url"), r.get("title"))) is not None
                ] or None
            usage = data.get("usage", {})
            result = ProviderResponse(
                text=text,
                tokens_in=usage.get("input_tokens"),
                tokens_out=usage.get("output_tokens"),
                model_id=model_id,
                provider="Anthropic",
                citations=citations,
                truncado=data.get("stop_reason") == "max_tokens",
                motivo_parada=data.get("stop_reason"),
                cache_leitura=usage.get("cache_read_input_tokens"),
                cache_escrita=usage.get("cache_creation_input_tokens"),
            )
            _set_llm_output(span, result.text, result.tokens_in, result.tokens_out)
            return result

    async def stream(self, model_id: str, prompt: str, timeout: int = 30, system_prompt: str | None = None, temperature: float = 1.0, web_search: bool = False, image_content: dict | None = None, max_tokens: int = 4096, history: list[dict] | None = None, esforco: str | None = None) -> AsyncIterator[StreamToken]:
        sys_prompt = _exigir_prompt_de_sistema(system_prompt)
        client = get_stream_client()
        tokens_in: int | None = None
        uso_inicial: dict = {}
        payload: dict = {
            "model": model_id,
            "max_tokens": max_tokens,
            "stream": True,
            **({"temperature": temperature} if self._supports_temperature(model_id) else {}),
            "system": sys_prompt,
            "messages": [
                *self._com_breakpoint_de_cache(history),
                {"role": "user", "content": self._build_user_content(prompt, image_content)},
            ],
        }
        if esforco:
            payload["output_config"] = {"effort": esforco}
        if web_search:
            payload["tools"] = self._web_search_tool()
        stream_headers = {
            "x-api-key": settings.anthropic_api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        if web_search:
            stream_headers["anthropic-beta"] = "web-search-2025-03-05"
        span = start_llm_span("anthropic", model_id, prompt)
        full_text: list[str] = []
        try:
            async with client.stream(
                "POST",
                "https://api.anthropic.com/v1/messages",
                headers=stream_headers,
                json=payload,
                timeout=timeout,
            ) as response:
                response.raise_for_status()
                citations: list[Citacao] = []
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    payload_str = line[6:]
                    if payload_str == "[DONE]":
                        break
                    event = json_lib.loads(payload_str)
                    event_type = event.get("type", "")
                    if event_type == "message_start":
                        uso_inicial = event.get("message", {}).get("usage", {})
                        tokens_in = uso_inicial.get("input_tokens")
                    elif event_type == "content_block_delta":
                        delta = event.get("delta", {})
                        if delta.get("type") == "text_delta":
                            text = delta.get("text", "")
                            full_text.append(text)
                            yield StreamToken(delta=text)
                        elif web_search and delta.get("type") == "web_search_result_delta":
                            citacao = criar_citacao(delta.get("url"), delta.get("title"))
                            if citacao is not None:
                                citations.append(citacao)
                    elif event_type == "message_delta":
                        usage = event.get("usage", {})
                        token = StreamToken(
                            delta="", done=True,
                            tokens_in=tokens_in,
                            tokens_out=usage.get("output_tokens"),
                            citations=citations or None,
                            search_cost_usd=WEB_SEARCH_COST_USD["anthropic"] if web_search else 0.0,
                            truncado=event.get("delta", {}).get("stop_reason") == "max_tokens",
                            motivo_parada=event.get("delta", {}).get("stop_reason"),
                            cache_leitura=uso_inicial.get("cache_read_input_tokens"),
                            cache_escrita=uso_inicial.get("cache_creation_input_tokens"),
                        )
                        if span:
                            _set_llm_output(span, "".join(full_text), token.tokens_in, token.tokens_out)
                            span.end()
                            span = None
                        yield token
        except Exception as exc:
            if span:
                span.record_exception(exc)
                span.end()
            raise


# ── OpenAI ───────────────────────────────────────────────────

class OpenAIProvider(BaseProvider):

    # Modelos de raciocínio da OpenAI (o-series e gpt-5) rejeitam o parâmetro
    # `temperature` tanto no /chat/completions quanto no /responses.
    _NO_TEMPERATURE_PREFIXES = ("o1", "o3", "o4", "gpt-5")
    # Exceção conferida na API em 2026-12-21 (C22 do plano-correcoes-2): a
    # família gpt-5.4 aceita `temperature` nos dois endpoints, inclusive com
    # busca web. As chamadas diretas da triagem, do tagger e dos extratores já
    # mandavam `temperature: 0` a esses modelos, e funcionam.
    _COM_TEMPERATURE_PREFIXES = ("gpt-5.4",)

    @classmethod
    def _supports_temperature(cls, model_id: str) -> bool:
        if model_id.startswith(cls._COM_TEMPERATURE_PREFIXES):
            return True
        return not model_id.startswith(cls._NO_TEMPERATURE_PREFIXES)

    @staticmethod
    def _build_user_content(prompt: str, image_content: dict | list | None) -> list | str:
        imagens = normalize_images(image_content)
        if not imagens:
            return prompt
        return [
            *(
                {"type": "image_url", "image_url": {"url": f"data:{img['media_type']};base64,{img['base64']}"}}
                for img in imagens
            ),
            {"type": "text", "text": prompt},
        ]

    @staticmethod
    def _build_responses_input(prompt: str, image_content: dict | list | None) -> list | str:
        """Monta o campo `input` da Responses API, incluindo imagens quando houver."""
        imagens = normalize_images(image_content)
        if not imagens:
            return prompt
        return [{
            "role": "user",
            "content": [
                {"type": "input_text", "text": prompt},
                *(
                    {"type": "input_image", "image_url": f"data:{img['media_type']};base64,{img['base64']}"}
                    for img in imagens
                ),
            ],
        }]

    async def complete(self, model_id: str, prompt: str, timeout: int = 30, system_prompt: str | None = None, temperature: float = 1.0, web_search: bool = False, image_content: dict | None = None, max_tokens: int = 4096, history: list[dict] | None = None, esforco: str | None = None) -> ProviderResponse:
        sys_prompt = _exigir_prompt_de_sistema(system_prompt)
        client = get_client()
        async with async_llm_span("openai", model_id, prompt) as span:
            if web_search:
                # Responses API com web_search_preview
                resp = await client.post(
                    "https://api.openai.com/v1/responses",
                    headers={
                        "Authorization": f"Bearer {settings.openai_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": model_id,
                        "instructions": sys_prompt,
                        "input": self._build_responses_input(prompt, image_content),
                        "tools": [{"type": "web_search_preview"}],
                        "max_output_tokens": max_tokens,
                        **({"temperature": temperature} if self._supports_temperature(model_id) else {}),
                    },
                    timeout=timeout,
                )
                resp.raise_for_status()
                data = resp.json()
                text = "".join(
                    c["text"]
                    for item in data.get("output", [])
                    if item.get("type") == "message"
                    for c in item.get("content", [])
                    if c.get("type") == "output_text" and "text" in c
                ) or data.get("output_text", "")
                # extrai citations de annotations
                citations: list[Citacao] | None = None
                # A annotation `url_citation` traz `title` além de `url`.
                raw_citations = [
                    cit
                    for item in data.get("output", [])
                    if item.get("type") == "message"
                    for c in item.get("content", [])
                    if c.get("type") == "output_text"
                    for ann in c.get("annotations", [])
                    if ann.get("type") == "url_citation"
                    if (cit := criar_citacao(ann.get("url"), ann.get("title"))) is not None
                ]
                if raw_citations:
                    citations = raw_citations
                usage = data.get("usage", {})
                result = ProviderResponse(
                    text=text,
                    tokens_in=usage.get("input_tokens"),
                    tokens_out=usage.get("output_tokens"),
                    model_id=model_id,
                    provider="OpenAI",
                    citations=citations,
                    truncado=_responses_cortada(data),
                    motivo_parada=_motivo_responses(data),
                )
                _set_llm_output(span, result.text, result.tokens_in, result.tokens_out)
                return result
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.openai_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model_id,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        *(history or []),
                        {"role": "user", "content": self._build_user_content(prompt, image_content)},
                    ],
                    "max_completion_tokens": max_tokens,
                    **({"temperature": temperature} if self._supports_temperature(model_id) else {}),
                },
                timeout=timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            choice = data["choices"][0]
            usage = data.get("usage", {})
            result = ProviderResponse(
                text=choice["message"]["content"],
                tokens_in=usage.get("prompt_tokens"),
                tokens_out=usage.get("completion_tokens"),
                model_id=model_id,
                provider="OpenAI",
                truncado=choice.get("finish_reason") == "length",
                motivo_parada=choice.get("finish_reason"),
            )
            _set_llm_output(span, result.text, result.tokens_in, result.tokens_out)
            return result

    async def stream(self, model_id: str, prompt: str, timeout: int = 30, system_prompt: str | None = None, temperature: float = 1.0, web_search: bool = False, image_content: dict | None = None, max_tokens: int = 4096, history: list[dict] | None = None, esforco: str | None = None) -> AsyncIterator[StreamToken]:
        sys_prompt = _exigir_prompt_de_sistema(system_prompt)
        client = get_stream_client()
        span = start_llm_span("openai", model_id, prompt)
        full_text: list[str] = []
        try:
            if web_search:
                # Responses API com streaming
                async with client.stream(
                    "POST",
                    "https://api.openai.com/v1/responses",
                    headers={
                        "Authorization": f"Bearer {settings.openai_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": model_id,
                        "instructions": sys_prompt,
                        "input": self._build_responses_input(prompt, image_content),
                        "tools": [{"type": "web_search_preview"}],
                        "max_output_tokens": max_tokens,
                        **({"temperature": temperature} if self._supports_temperature(model_id) else {}),
                        "stream": True,
                    },
                    timeout=timeout,
                ) as response:
                    response.raise_for_status()
                    tokens_in: int | None = None
                    tokens_out: int | None = None
                    truncado = False
                    motivo: str | None = None
                    citations: list[Citacao] = []
                    async for line in response.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        payload = line[6:]
                        if payload == "[DONE]":
                            break
                        event = json_lib.loads(payload)
                        etype = event.get("type", "")
                        if etype == "response.output_text.delta":
                            text = event.get("delta", "")
                            full_text.append(text)
                            yield StreamToken(delta=text)
                        elif etype == "response.output_item.added":
                            pass
                        elif etype in ("response.completed", "response.incomplete"):
                            # Cortada por limite, a resposta termina em
                            # `response.incomplete`, e não em `completed`.
                            resp_data = event.get("response", {})
                            truncado = _responses_cortada(resp_data)
                            motivo = _motivo_responses(resp_data)
                            usage = resp_data.get("usage", {})
                            tokens_in = usage.get("input_tokens")
                            tokens_out = usage.get("output_tokens")
                            for out_item in resp_data.get("output", []):
                                for c in out_item.get("content", []):
                                    for ann in c.get("annotations", []):
                                        if ann.get("type") != "url_citation":
                                            continue
                                        cit = criar_citacao(ann.get("url"), ann.get("title"))
                                        if cit is not None:
                                            citations.append(cit)
                token = StreamToken(delta="", done=True, tokens_in=tokens_in, tokens_out=tokens_out, citations=citations or None, search_cost_usd=WEB_SEARCH_COST_USD["openai"], truncado=truncado, motivo_parada=motivo)
                if span:
                    _set_llm_output(span, "".join(full_text), token.tokens_in, token.tokens_out)
                    span.end()
                    span = None
                yield token
                return
            async with client.stream(
                "POST",
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.openai_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model_id,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        *(history or []),
                        {"role": "user", "content": self._build_user_content(prompt, image_content)},
                    ],
                    "max_completion_tokens": max_tokens,
                    **({"temperature": temperature} if self._supports_temperature(model_id) else {}),
                    "stream": True,
                    "stream_options": {"include_usage": True},
                },
                timeout=timeout,
            ) as response:
                response.raise_for_status()
                tokens_in = None
                tokens_out = None
                truncado = False
                motivo: str | None = None
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    payload = line[6:]
                    if payload == "[DONE]":
                        token = StreamToken(delta="", done=True, tokens_in=tokens_in, tokens_out=tokens_out, truncado=truncado, motivo_parada=motivo)
                        if span:
                            _set_llm_output(span, "".join(full_text), token.tokens_in, token.tokens_out)
                            span.end()
                            span = None
                        yield token
                        break
                    event = json_lib.loads(payload)
                    usage = event.get("usage")
                    if usage:
                        tokens_in = usage.get("prompt_tokens")
                        tokens_out = usage.get("completion_tokens")
                    choices = event.get("choices", [])
                    if choices:
                        motivo = choices[0].get("finish_reason") or motivo
                        if choices[0].get("finish_reason") == "length":
                            truncado = True
                        delta = choices[0].get("delta", {})
                        content = delta.get("content", "")
                        if content:
                            full_text.append(content)
                            yield StreamToken(delta=content)
        except Exception as exc:
            if span:
                span.record_exception(exc)
                span.end()
            raise


# ── Google (Gemini) ──────────────────────────────────────────

class GeminiProvider(BaseProvider):

    @staticmethod
    def _build_parts(prompt: str, image_content: dict | list | None) -> list:
        parts = [
            {"inlineData": {"mimeType": img["media_type"], "data": img["base64"]}}
            for img in normalize_images(image_content)
        ]
        parts.append({"text": prompt})
        return parts

    @staticmethod
    def _history_to_contents(history: list[dict] | None) -> list:
        """
        Traduz o histórico para o formato do Gemini.

        Duas diferenças em relação aos outros provedores: o papel do assistente
        chama-se `model`, e o texto vai dentro de `parts` em vez de `content`.
        """
        if not history:
            return []
        return [
            {
                "role": "model" if m.get("role") == "assistant" else "user",
                "parts": [{"text": m.get("content", "")}],
            }
            for m in history
        ]

    async def complete(self, model_id: str, prompt: str, timeout: int = 15, system_prompt: str | None = None, temperature: float = 1.0, web_search: bool = False, image_content: dict | None = None, max_tokens: int = 4096, history: list[dict] | None = None, esforco: str | None = None) -> ProviderResponse:
        sys_prompt = _exigir_prompt_de_sistema(system_prompt)
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}"
            f":generateContent"
        )
        client = get_client()
        payload: dict = {
            "system_instruction": {"parts": [{"text": sys_prompt}]},
            "contents": [*self._history_to_contents(history), {"role": "user", "parts": self._build_parts(prompt, image_content)}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        if web_search:
            payload["tools"] = [{"google_search": {}}]
        async with async_llm_span("google", model_id, prompt) as span:
            resp = await client.post(
                url, json=payload, headers={"x-goog-api-key": settings.google_ai_api_key}, timeout=timeout
            )
            resp.raise_for_status()
            data = resp.json()
            candidate = data["candidates"][0]
            # Sem `parts` quando o limite acabou antes do primeiro texto (o
            # raciocínio do modelo também consome `maxOutputTokens`).
            text = "".join(p.get("text", "") for p in candidate.get("content", {}).get("parts", []))
            citations: list[Citacao] | None = None
            if web_search:
                chunks = (
                    data.get("groundingMetadata", {}).get("groundingChunks", [])
                    or candidate.get("groundingMetadata", {}).get("groundingChunks", [])
                )
                # `web` tem `uri` e `title`.
                raw_cit = [
                    cit for c in chunks
                    if (cit := criar_citacao(
                        c.get("web", {}).get("uri"), c.get("web", {}).get("title")
                    )) is not None
                ]
                citations = raw_cit or None
            usage = data.get("usageMetadata", {})
            result = ProviderResponse(
                text=text,
                tokens_in=usage.get("promptTokenCount"),
                tokens_out=usage.get("candidatesTokenCount"),
                model_id=model_id,
                provider="Google",
                citations=citations,
                truncado=candidate.get("finishReason") == "MAX_TOKENS",
                motivo_parada=candidate.get("finishReason"),
            )
            _set_llm_output(span, result.text, result.tokens_in, result.tokens_out)
            return result

    async def stream(self, model_id: str, prompt: str, timeout: int = 15, system_prompt: str | None = None, temperature: float = 1.0, web_search: bool = False, image_content: dict | None = None, max_tokens: int = 4096, history: list[dict] | None = None, esforco: str | None = None) -> AsyncIterator[StreamToken]:
        sys_prompt = _exigir_prompt_de_sistema(system_prompt)
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}"
            f":streamGenerateContent?alt=sse"
        )
        client = get_stream_client()
        payload: dict = {
            "system_instruction": {"parts": [{"text": sys_prompt}]},
            "contents": [*self._history_to_contents(history), {"role": "user", "parts": self._build_parts(prompt, image_content)}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        if web_search:
            payload["tools"] = [{"google_search": {}}]
        span = start_llm_span("google", model_id, prompt)
        full_text: list[str] = []
        try:
            async with client.stream(
                "POST", url, json=payload, headers={"x-goog-api-key": settings.google_ai_api_key}, timeout=timeout
            ) as response:
                response.raise_for_status()
                citations: list[Citacao] = []
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    event = json_lib.loads(line[6:])
                    candidates = event.get("candidates", [])
                    if candidates:
                        parts = candidates[0].get("content", {}).get("parts", [])
                        for part in parts:
                            if "text" in part:
                                full_text.append(part["text"])
                                yield StreamToken(delta=part["text"])
                        finish = candidates[0].get("finishReason")
                        if finish:
                            if web_search:
                                chunks = (
                                    event.get("groundingMetadata", {}).get("groundingChunks", [])
                                    or candidates[0].get("groundingMetadata", {}).get("groundingChunks", [])
                                )
                                citations = [
                                    cit for c in chunks
                                    if (cit := criar_citacao(
                                        c.get("web", {}).get("uri"),
                                        c.get("web", {}).get("title"),
                                    )) is not None
                                ]
                            usage = event.get("usageMetadata", {})
                            token = StreamToken(
                                delta="", done=True,
                                tokens_in=usage.get("promptTokenCount"),
                                tokens_out=usage.get("candidatesTokenCount"),
                                citations=citations or None,
                                search_cost_usd=WEB_SEARCH_COST_USD["google"] if web_search else 0.0,
                                truncado=finish == "MAX_TOKENS",
                                motivo_parada=finish,
                            )
                            if span:
                                _set_llm_output(span, "".join(full_text), token.tokens_in, token.tokens_out)
                                span.end()
                                span = None
                            yield token
        except Exception as exc:
            if span:
                span.record_exception(exc)
                span.end()
            raise


# ── Perplexity ───────────────────────────────────────────────

# Domínios técnico-científicos priorizados na busca — evita que o Perplexity
# traga Wikipédia, blogs de saúde e outras fontes leigas para respostas clínicas.
PERPLEXITY_TRUSTED_DOMAINS = [
    "pubmed.ncbi.nlm.nih.gov",
    "ncbi.nlm.nih.gov",
    "scielo.br",
    "bvsms.saude.gov.br",
    "gov.br",
    "nejm.org",
    "thelancet.com",
    "jamanetwork.com",
    "bmj.com",
    "uptodate.com",
]


class PerplexityProvider(BaseProvider):

    @staticmethod
    def _apply_image_fallback(prompt: str, image_content: dict | list | None) -> str:
        """Perplexity não suporta visão — injeta as descrições geradas pelo Haiku."""
        descricoes = [
            delimitar(
                "anexo", img["fallback_text"], arquivo=img.get("file_name", ""),
                tipo="descrição automática da imagem",
            )
            for img in normalize_images(image_content)
            if img.get("fallback_text")
        ]
        if not descricoes:
            return prompt
        # A descrição foi gerada a partir da imagem, e o que estava escrito na
        # imagem vai junto: delimitada como dado, igual ao anexo (C39).
        return "\n\n".join([AVISO_ANEXOS, *descricoes, "---", prompt])

    async def complete(self, model_id: str, prompt: str, timeout: int = 45, system_prompt: str | None = None, temperature: float = 1.0, web_search: bool = False, image_content: dict | None = None, max_tokens: int = 4096, history: list[dict] | None = None, esforco: str | None = None) -> ProviderResponse:
        prompt = self._apply_image_fallback(prompt, image_content)
        sys_prompt = _exigir_prompt_de_sistema(system_prompt)
        client = get_client()
        async with async_llm_span("perplexity", model_id, prompt) as span:
            resp = await client.post(
                "https://api.perplexity.ai/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.perplexity_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model_id,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        # A API exige alternância estrita começando por `user`
                        # depois do system. `fit_turns_to_budget` já garante
                        # isso ao nunca devolver histórico iniciado por
                        # assistente.
                        *(history or []),
                        {"role": "user", "content": prompt},
                    ],
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                    "search_domain_filter": PERPLEXITY_TRUSTED_DOMAINS,
                },
                timeout=timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            choice = data["choices"][0]
            usage = data.get("usage", {})
            citations = _citacoes_perplexity(data)
            result = ProviderResponse(
                text=choice["message"]["content"],
                tokens_in=usage.get("prompt_tokens"),
                tokens_out=usage.get("completion_tokens"),
                model_id=model_id,
                provider="Perplexity",
                citations=citations,
                truncado=choice.get("finish_reason") == "length",
                motivo_parada=choice.get("finish_reason"),
            )
            _set_llm_output(span, result.text, result.tokens_in, result.tokens_out)
            return result

    async def stream(self, model_id: str, prompt: str, timeout: int = 45, system_prompt: str | None = None, temperature: float = 1.0, web_search: bool = False, image_content: dict | None = None, max_tokens: int = 4096, history: list[dict] | None = None, esforco: str | None = None) -> AsyncIterator[StreamToken]:
        """Streaming REAL, com `usage` pedido explicitamente.

        Antes isto chamava `complete()` e fatiava o texto em pedaços de 20
        caracteres. O comentário justificava assim: "Perplexity não retorna
        usage no modo streaming — usamos complete() para garantir contagem de
        tokens e custo corretos".

        A justificativa deixou de valer: a API é compatível com a da OpenAI e
        aceita `stream_options: {"include_usage": True}`, que faz o `usage`
        chegar no último evento. É o mesmo mecanismo que `OpenAIProvider.stream`
        já usa neste arquivo.

        O que se ganha: QUICK_SEARCH é o modo mais usado da plataforma e o que
        se chama "busca rápida". Com o fatiamento, o médico não via nada até a
        Perplexity terminar de buscar e gerar — tipicamente 3 a 15 segundos de
        tela parada — e só então o texto aparecia de uma vez.

        O que se protege: se o `usage` não vier (mudança de API, erro do
        provedor), `tokens_in`/`tokens_out` ficam `None` — e é isso que
        `calculate_cost` já trata como zero. Um custo zerado em silêncio era o
        risco que a versão antiga evitava, então ele é REGISTRADO em log de
        aviso, com o modelo, para aparecer no Sentry em vez de sumir.
        """
        prompt = self._apply_image_fallback(prompt, image_content)
        sys_prompt = _exigir_prompt_de_sistema(system_prompt)
        client = get_stream_client()
        span = start_llm_span("perplexity", model_id, prompt)
        full_text: list[str] = []
        tokens_in = None
        tokens_out = None
        citations = None
        truncado = False
        motivo: str | None = None

        try:
            async with client.stream(
                "POST",
                "https://api.perplexity.ai/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.perplexity_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model_id,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        *(history or []),
                        {"role": "user", "content": prompt},
                    ],
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                    "search_domain_filter": PERPLEXITY_TRUSTED_DOMAINS,
                    "stream": True,
                    "stream_options": {"include_usage": True},
                },
                timeout=timeout,
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    payload = line[6:]
                    if payload == "[DONE]":
                        break
                    event = json_lib.loads(payload)

                    usage = event.get("usage")
                    if usage:
                        tokens_in = usage.get("prompt_tokens")
                        tokens_out = usage.get("completion_tokens")

                    # As citações chegam em algum evento do meio, não no último.
                    # Sobrescrever a cada ocorrência mantém a lista mais completa.
                    achadas = _citacoes_perplexity(event)
                    if achadas:
                        citations = achadas

                    choices = event.get("choices", [])
                    if choices:
                        motivo = choices[0].get("finish_reason") or motivo
                        if choices[0].get("finish_reason") == "length":
                            truncado = True
                        content = choices[0].get("delta", {}).get("content", "")
                        if content:
                            full_text.append(content)
                            yield StreamToken(delta=content)

            if tokens_out is None:
                # Não interrompe a resposta — o médico já a recebeu. Mas o custo
                # desta interação vai para o banco como zero, e isso precisa ser
                # visível em vez de virar buraco silencioso na contabilidade.
                logger.warning(
                    "Perplexity não devolveu usage no streaming (modelo %s): "
                    "o custo desta interação será gravado como zero.",
                    model_id,
                )

            token = StreamToken(
                delta="",
                done=True,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                citations=citations,
                truncado=truncado,
                motivo_parada=motivo,
            )
            if span:
                _set_llm_output(span, "".join(full_text), tokens_in, tokens_out)
                span.end()
                span = None
            yield token
        except Exception as exc:
            if span:
                span.record_exception(exc)
                span.end()
            raise


class MaritacaProvider(BaseProvider):
    """Sabiá (Maritaca) com o Data Ocean — bases de dados públicas brasileiras.

    O que o Data Ocean é, do ponto de vista desta camada: uma flag no corpo da
    requisição que liga um fluxo AGÊNTICO do lado da Maritaca. O modelo decide
    quais bases consultar, escreve e executa as consultas, cruza fontes e
    devolve só a mensagem final. Nada disso roda aqui.

    Três consequências que moldam esta classe:

    1. `stream: true` com ferramenta integrada devolve **400**. O streaming é
       simulado em `stream()` — mesmo caminho já trilhado pelo Perplexity.
    2. Ligar `data_ocean` liga junto `web_search` e `code_execution`, e as três
       são cobradas. `usage.tool_execution_details` diz quanto de cada uma foi
       usado, e é o que permite gravar o custo real.
    3. O fluxo agêntico demora: são várias consultas em sequência antes do
       primeiro caractere. O timeout aqui é generoso de propósito.
    """

    BASE_URL = "https://chat.maritaca.ai/api/chat/completions"

    # Modelos que aceitam `data_ocean` e `code_execution`. A doc é explícita:
    # em modelo incompatível a API devolve 400. Falhar aqui, antes da chamada,
    # transforma um erro de rede opaco numa mensagem que diz o que houve.
    MODELOS_COM_FERRAMENTAS: frozenset[str] = frozenset({"sabia-4", "sabia-4-thinking"})

    # Timeout do fluxo agêntico completo.
    #
    # Não é chute nem margem de segurança arbitrária: a resposta só volta
    # DEPOIS de o modelo consultar várias bases, cruzar resultados e às vezes
    # executar código. O padrão de 30s dos outros providers cortaria consultas
    # legítimas no meio. 120s é o teto para desistir, não o tempo esperado.
    TIMEOUT_FERRAMENTAS = 120

    @staticmethod
    def _extrair_uso_de_ferramentas(usage: dict) -> dict:
        """Normaliza `tool_execution_details`, que só existe quando houve ferramenta.

        Devolve sempre as quatro chaves, zeradas quando ausentes: quem grava
        custo não deveria precisar saber se o campo veio ou não.
        """
        detalhes = usage.get("tool_execution_details") or {}
        return {
            "web_search_calls": detalhes.get("web_search_calls", 0) or 0,
            "page_reads": detalhes.get("page_reads", 0) or 0,
            "data_ocean_gb_processed": detalhes.get("data_ocean_gb_processed", 0.0) or 0.0,
            "code_execution_minutes": detalhes.get("code_execution_minutes", 0) or 0,
        }

    async def complete(
        self,
        model_id: str,
        prompt: str,
        timeout: int = TIMEOUT_FERRAMENTAS,
        system_prompt: str | None = None,
        temperature: float = 1.0,
        web_search: bool = False,
        image_content: dict | None = None,
        max_tokens: int = 4096,
        history: list[dict] | None = None,
        data_ocean: bool = True,
        esforco: str | None = None,
    ) -> ProviderResponse:
        if data_ocean and model_id not in self.MODELOS_COM_FERRAMENTAS:
            raise ValueError(
                f"O modelo {model_id} não aceita a ferramenta Data Ocean "
                f"(disponível em: {', '.join(sorted(self.MODELOS_COM_FERRAMENTAS))})."
            )

        sys_prompt = _exigir_prompt_de_sistema(system_prompt)
        client = get_client()

        corpo: dict = {
            "model": model_id,
            # Explícito, não omitido: com ferramenta ligada a API rejeita
            # streaming, e deixar o default implícito esconderia essa relação.
            "stream": False,
            "messages": [
                {"role": "system", "content": sys_prompt},
                *(history or []),
                {"role": "user", "content": prompt},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if data_ocean:
            # Uma flag só: `web_search` e `code_execution` vêm juntas por
            # decisão da Maritaca, não por escolha nossa.
            corpo["data_ocean"] = True

        async with async_llm_span("maritaca", model_id, prompt) as span:
            resp = await client.post(
                self.BASE_URL,
                headers={
                    "Authorization": f"Bearer {settings.maritaca_api_key}",
                    "Content-Type": "application/json",
                },
                json=corpo,
                timeout=timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            choice = data["choices"][0]
            usage = data.get("usage", {}) or {}

            result = ProviderResponse(
                text=choice["message"]["content"],
                tokens_in=usage.get("prompt_tokens"),
                tokens_out=usage.get("completion_tokens"),
                model_id=model_id,
                provider="Maritaca",
                tool_usage=self._extrair_uso_de_ferramentas(usage) if data_ocean else None,
                truncado=choice.get("finish_reason") == "length",
                motivo_parada=choice.get("finish_reason"),
            )
            _set_llm_output(span, result.text, result.tokens_in, result.tokens_out)
            return result

    async def stream(
        self,
        model_id: str,
        prompt: str,
        timeout: int = TIMEOUT_FERRAMENTAS,
        system_prompt: str | None = None,
        temperature: float = 1.0,
        web_search: bool = False,
        image_content: dict | None = None,
        max_tokens: int = 4096,
        history: list[dict] | None = None,
        esforco: str | None = None,
    ) -> AsyncIterator[StreamToken]:
        """Streaming SIMULADO: chama `complete()` e fatia o texto.

        A API devolve 400 para `stream: true` com ferramenta integrada — não é
        uma limitação que dê para contornar aqui. O mesmo caminho já é usado
        pelo Perplexity, por motivo diferente (lá, falta de `usage`).

        O efeito visível para o médico: a resposta não aparece progressivamente
        enquanto o modelo pensa. Ela demora e depois sai inteira, fatiada só
        para não estourar de uma vez na tela. Quem chama precisa avisar que a
        consulta está em andamento — sem isso, a tela parece travada por até
        dois minutos.
        """
        span = start_llm_span("maritaca", model_id, prompt)
        try:
            response = await self.complete(
                model_id,
                prompt,
                timeout=timeout,
                system_prompt=system_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                history=history,
            )
            chunk_size = 20
            text = response.text
            for i in range(0, len(text), chunk_size):
                yield StreamToken(delta=text[i:i + chunk_size])
                await asyncio.sleep(0.015)
            token = StreamToken(
                delta="",
                done=True,
                tokens_in=response.tokens_in,
                tokens_out=response.tokens_out,
                tool_usage=response.tool_usage,
                truncado=response.truncado,
                motivo_parada=response.motivo_parada,
            )
            if span:
                _set_llm_output(span, response.text, response.tokens_in, response.tokens_out)
                span.end()
                span = None
            yield token
        except Exception as exc:
            if span:
                span.record_exception(exc)
                span.end()
            raise


# ── Registry por tipo ────────────────────────────────────────

PROVIDER_TYPE_REGISTRY: dict[str, BaseProvider] = {
    "anthropic": AnthropicProvider(),
    "openai": OpenAIProvider(),
    "google": GeminiProvider(),
    "perplexity": PerplexityProvider(),
    "maritaca": MaritacaProvider(),
}


class DlpEnforcingProvider(BaseProvider):
    """Envolve um provider real e sanitiza `prompt` (DLP) antes de repassar.

    Os serviços que montam prompts (Agregador, Orquestrador) já chamam
    `sanitize_prompt` manualmente antes de persistir o texto no banco — este
    wrapper é a rede de segurança que garante que, mesmo que um chamador futuro
    esqueça esse passo, nenhum texto não sanitizado saia para um provider
    externo. Sanitizar um texto já sanitizado é idempotente (no-op).
    """

    def __init__(self, inner: BaseProvider):
        self._inner = inner

    async def _sanitize_history(self, history: list[dict] | None) -> list[dict] | None:
        """
        Sanitiza cada mensagem do histórico.

        Sem isto, a rede de segurança teria um buraco do tamanho da conversa:
        o prompt atual sairia limpo, mas o mesmo dado de paciente escrito três
        mensagens atrás viajaria intacto para o provedor a cada nova pergunta.

        Turno do modelo passa só pelas regex (`use_ner=False`), a mesma regra da
        gravação da resposta: o modelo só recebeu texto que já passou pelo NER,
        e o NER sobre a saída clínica só come nome de fármaco e epônimo. Era
        também o maior custo antes do primeiro token (~260 ms numa conversa
        longa, ~2 s com PDF; item condicionado do plano-correcoes-2). As regex
        ficam porque resposta gravada antes do DLP de escrita (D1, 2026-09-15)
        chega aqui sem sanitização nenhuma.
        """
        if not history:
            return history
        return [
            {
                **m,
                "content": (
                    await sanitize_prompt_async(
                        m.get("content", ""), use_ner=m.get("role") != "assistant"
                    )
                ).sanitized_text,
            }
            for m in history
        ]

    async def complete(self, model_id: str, prompt: str, timeout: int | None = None, system_prompt: str | None = None, temperature: float = 1.0, web_search: bool = False, image_content: dict | None = None, max_tokens: int = 4096, history: list[dict] | None = None, esforco: str | None = None) -> ProviderResponse:
        safe_prompt = (await sanitize_prompt_async(prompt)).sanitized_text
        safe_history = await self._sanitize_history(history)
        return await self._inner.complete(model_id, safe_prompt, **self._timeout(timeout), system_prompt=system_prompt, temperature=temperature, web_search=web_search, image_content=image_content, max_tokens=max_tokens, history=safe_history, esforco=esforco)

    @staticmethod
    def _timeout(timeout: int | None) -> dict:
        """Repassa `timeout` só quando quem chamou realmente pediu um.

        POR QUE ISTO EXISTE
        O wrapper declarava `timeout: int = 30` e repassava esse valor SEMPRE.
        Como todo provider é embrulhado por ele, o default de 30s virava o
        timeout efetivo de todos — anulando os que cada provider define para
        si: 120s no Maritaca (o fluxo agêntico do Data Ocean leva mais que
        isso), 45s no Perplexity (busca na web).

        O sintoma era um `httpx.ReadTimeout` — que tem `str()` VAZIO — logado
        como "Stream falhou em sabia-4-thinking: ." e seguido de um fallback,
        sem nenhuma indicação de que a causa era timeout. O Data Ocean nunca
        completava.

        Omitir a chave faz o Python usar o default declarado no provider, que
        é onde a decisão pertence: quem sabe quanto uma chamada demora é quem
        conhece a API.
        """
        return {} if timeout is None else {"timeout": timeout}

    async def stream(self, model_id: str, prompt: str, timeout: int | None = None, system_prompt: str | None = None, temperature: float = 1.0, web_search: bool = False, image_content: dict | None = None, max_tokens: int = 4096, history: list[dict] | None = None, esforco: str | None = None) -> AsyncIterator[StreamToken]:
        safe_prompt = (await sanitize_prompt_async(prompt)).sanitized_text
        safe_history = await self._sanitize_history(history)
        async for token in self._inner.stream(model_id, safe_prompt, **self._timeout(timeout), system_prompt=system_prompt, temperature=temperature, web_search=web_search, image_content=image_content, max_tokens=max_tokens, history=safe_history, esforco=esforco):
            yield token


def get_provider_by_type(provider_type: str) -> BaseProvider:
    """Retorna o provider correspondente ao tipo, envolvido pela rede de segurança DLP."""
    provider = PROVIDER_TYPE_REGISTRY.get(provider_type)
    if not provider:
        raise ValueError(f"Provider type não suportado: {provider_type}")
    return DlpEnforcingProvider(provider)
