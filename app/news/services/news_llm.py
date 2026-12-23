"""
O que o redator e o revisor de notícias usam em comum.

- `chamar_ferramenta`: uma chamada à Anthropic com `tool_choice` forçado, que
  devolve o `input` da ferramenta. Não passa por `ai_providers.complete()`,
  porque aquele caminho só extrai blocos `text` e não devolve `tool_use`. Do
  resto do app aproveita só o transporte: o `http_client` compartilhado e o span
  de telemetria.
- `numeros_sem_suporte`: os números do post que a fonte não tem.
"""

import re
from html import unescape

from app.core.config import get_settings
from app.core.http_client import get_client
from app.core.telemetry import async_llm_span

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"


async def chamar_ferramenta(
    *,
    modelo: str,
    system: str,
    ferramenta: dict,
    prompt: str,
    max_tokens: int,
    timeout: int = 120,
) -> tuple[dict, dict]:
    """Devolve (input da ferramenta, `usage` da resposta).

    Levanta ValueError se a resposta foi cortada no teto ou veio sem a chamada
    da ferramenta. Com `tool_choice` forçado, um corte no teto chega como
    `tool_use` normal com o conteúdo pela metade: sem a guarda de
    `stop_reason`, um post truncado (ou um parecer truncado) passaria por inteiro.
    """
    settings = get_settings()
    payload = {
        "model": modelo,
        "max_tokens": max_tokens,
        "system": system,
        "tools": [ferramenta],
        # `tool_choice` forçado é o que garante saída estruturada. Sem ele o
        # modelo às vezes responde em texto e voltamos ao parsing frágil.
        "tool_choice": {"type": "tool", "name": ferramenta["name"]},
        "messages": [{"role": "user", "content": prompt}],
    }
    headers = {
        "x-api-key": settings.anthropic_api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }

    async with async_llm_span("anthropic", modelo, prompt):
        resp = await get_client().post(ANTHROPIC_URL, headers=headers, json=payload, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()

    if data.get("stop_reason") == "max_tokens":
        raise ValueError(
            f"Resposta de {ferramenta['name']} foi cortada no teto (max_tokens): saída incompleta"
        )
    bloco = next((b for b in data.get("content", []) if b.get("type") == "tool_use"), None)
    if bloco is None:
        raise ValueError(f"Resposta do modelo não incluiu a chamada da ferramenta {ferramenta['name']}")
    return (bloco.get("input") or {}), (data.get("usage") or {})


_TAG = re.compile(r"<[^>]+>")
_NUMERO = re.compile(r"\d+(?:[.,·]\d+)?")


def texto_puro(html: str) -> str:
    """O texto de um trecho HTML, sem tags e com as entidades resolvidas."""
    return unescape(_TAG.sub(" ", html or ""))


def _numeros(texto: str) -> list[str]:
    """Números do texto numa grafia só: "2·13" (Lancet), "2,13" e "2.13" viram
    "2.13"; zero à direita do decimal sai ("98·0" vira "98")."""
    saida = []
    for n in _NUMERO.findall(texto_puro(texto)):
        n = re.sub(r"[,·]", ".", n)
        if "." in n:
            n = n.rstrip("0").rstrip(".")
        saida.append(n)
    return saida


def numeros_sem_suporte(post: str, fonte: str) -> list[str]:
    """Números do post que não aparecem na fonte (abstract + título original).

    Lista não vazia não prova erro: uma diferença absoluta bem calculada
    (20% - 14% = 6 pontos) também cai aqui. Por isso a lista não reprova nada
    sozinha: vai para o revisor, que julga cada número.
    """
    conhecidos = set(_numeros(fonte))
    vistos: dict[str, None] = {}
    for n in _numeros(post):
        if n not in conhecidos:
            vistos.setdefault(n)
    return list(vistos)
