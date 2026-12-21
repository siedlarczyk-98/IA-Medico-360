"""
Chamada auxiliar à OpenAI que devolve JSON garantido pelo schema (C22 do
plano-correcoes-2).

As chamadas auxiliares (triagem, extração de medicamentos, especialidade,
citações, tagger) pediam "só JSON" no texto do prompt e faziam parse à mão:
tirar cerca de markdown, `json.loads`, e qualquer falha virava resultado vazio.
Vazio é indistinguível de "não havia nada": no PHARMA_CHECK, uma queda da
OpenAI virava "preciso de pelo menos 2 medicamentos".

Aqui:
  - `response_format` json_schema estrito: a API garante a forma, sem cerca;
    conferido em 2026-12-21 que gpt-5.4-mini e nano aceitam;
  - o disjuntor das auxiliares, como as chamadas que já existiam;
  - falha (rede, HTTP, recusa, corte por tamanho, JSON inválido) LEVANTA
    `FalhaJSON`. Quem chama decide o que dizer ao médico, mas não pode mais
    confundir falha com resposta vazia.

O custo de toda chamada vai para `custos_ia` (C28), pela origem `nome`, mesmo
quando a resposta não serve (recusa, corte): a OpenAI cobra igual. Não entra
no medidor semanal do médico, porque estas chamadas não recebem o usuário.
"""

import json
import logging

from app.core import circuit_breaker
from app.core.config import get_settings
from app.core.http_client import get_client
from app.services import custo_ia

logger = logging.getLogger(__name__)

URL = "https://api.openai.com/v1/chat/completions"


class FalhaJSON(Exception):
    """A chamada ou a leitura falhou. Não é "o modelo achou pouco"."""


async def chamar_json(
    *,
    nome: str,
    modelo: str,
    prompt: str,
    schema: dict,
    max_tokens: int,
    timeout: float,
    temperatura: float = 0,
    sistema: str | None = None,
) -> dict:
    """Devolve o objeto que o modelo gerou, já validado pela API contra `schema`.

    `schema` é um JSON Schema de objeto no modo estrito da OpenAI: toda
    propriedade em `required` e `additionalProperties: false`.

    Não aplica DLP: os chamadores passam o prompt já sanitizado na entrada do
    orquestrador, e o NER sobre nome comercial de fármaco estragaria a extração.
    Quem monta texto novo com dado de paciente sanitiza antes (ver
    `orquestrador_shared.check_clarification`).
    """
    settings = get_settings()
    mensagens = [{"role": "user", "content": prompt}]
    if sistema:
        mensagens.insert(0, {"role": "system", "content": sistema})

    async def _chamar():
        return await get_client().post(
            URL,
            headers={
                "Authorization": f"Bearer {settings.openai_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": modelo,
                "messages": mensagens,
                "max_completion_tokens": max_tokens,
                "temperature": temperatura,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": nome, "strict": True, "schema": schema},
                },
            },
            timeout=timeout,
        )

    try:
        resp = await circuit_breaker.openai_auxiliares.chama(_chamar)
        resp.raise_for_status()
        data = resp.json()
        uso = data.get("usage") or {}
        await custo_ia.registrar_avulso(
            origem=nome, modelo=modelo,
            tokens_in=uso.get("prompt_tokens"), tokens_out=uso.get("completion_tokens"),
        )
        escolha = data["choices"][0]
        if escolha.get("finish_reason") == "length":
            raise FalhaJSON(f"{nome}: resposta cortada em {max_tokens} tokens")
        mensagem = escolha["message"]
        if mensagem.get("refusal"):
            raise FalhaJSON(f"{nome}: o modelo recusou ({mensagem['refusal'][:120]})")
        resultado = json.loads(mensagem["content"])
    except FalhaJSON:
        raise
    except Exception as e:
        raise FalhaJSON(f"{nome}: {type(e).__name__}: {e or '(sem mensagem)'}") from e

    if not isinstance(resultado, dict):
        raise FalhaJSON(f"{nome}: esperava objeto, veio {type(resultado).__name__}")
    logger.debug(
        "chamar_json %s: %s tokens de entrada, %s de saída",
        nome, uso.get("prompt_tokens"), uso.get("completion_tokens"),
    )
    return resultado
