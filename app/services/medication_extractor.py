"""
Médico 360 — Extrator de medicamentos via IA.
Preserva o texto original (raw) e normaliza para nome genérico.
Diferencia source: 'prompt' vs 'response'.
"""

import logging

from app.services import cache_service
from app.services.integracoes.openai_json import FalhaJSON, chamar_json

logger = logging.getLogger(__name__)

# Extração em UMA única chamada: o texto vem rotulado em duas seções
# (PROMPT e RESPOSTA) e o modelo marca a origem de cada medicamento,
# evitando duas chamadas LLM separadas por interação.
EXTRACTION_PROMPT = """Extraia TODOS os medicamentos, fármacos e substâncias ativas mencionados no texto abaixo.

O texto está dividido em duas seções rotuladas: [PROMPT] (o que o médico escreveu) e [RESPOSTA] (o que a IA respondeu).

Para cada medicamento, retorne:
- "raw": exatamente como aparece no texto (preservar siglas, nomes comerciais, abreviações)
- "normalized": nome genérico por extenso em português, minúsculo
- "source": "prompt" se apareceu na seção [PROMPT], senão "response"

Regras de normalização:
- Siglas devem ser expandidas: "HCTZ" vira "hidroclorotiazida", "AAS" vira "ácido acetilsalicílico", "MTX" vira "metotrexato"
- Nomes comerciais devem virar genérico: "Novalgina" vira "dipirona", "Cozaar" vira "losartana", "Glifage" vira "metformina"
- Sempre minúsculo no normalized
- Sem duplicatas por "normalized": se o mesmo fármaco aparecer no PROMPT e na RESPOSTA, retorne só uma vez com source "prompt"

Coloque os medicamentos na lista "medicamentos". Se não houver nenhum, a lista fica vazia.

{text}"""


SINGLE_EXTRACTION_PROMPT = """Extraia TODOS os medicamentos, fármacos e substâncias ativas mencionados no texto abaixo.

Para cada medicamento, retorne:
- "raw": exatamente como aparece no texto (preservar siglas, nomes comerciais, abreviações)
- "normalized": nome genérico por extenso em português, minúsculo

Regras de normalização:
- Siglas devem ser expandidas: "HCTZ" vira "hidroclorotiazida", "AAS" vira "ácido acetilsalicílico", "MTX" vira "metotrexato"
- Nomes comerciais devem virar genérico: "Novalgina" vira "dipirona", "Cozaar" vira "losartana", "Glifage" vira "metformina"
- Sempre minúsculo no normalized
- Sem duplicatas

Coloque os medicamentos na lista "medicamentos". Se não houver nenhum, a lista fica vazia.

Texto: {text}"""


# Modo estrito da OpenAI: toda propriedade em `required` e nada além delas.
SCHEMA_SINGLE = {
    "type": "object",
    "properties": {
        "medicamentos": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "raw": {"type": "string"},
                    "normalized": {"type": "string"},
                },
                "required": ["raw", "normalized"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["medicamentos"],
    "additionalProperties": False,
}

SCHEMA_INTERACTION = {
    "type": "object",
    "properties": {
        "medicamentos": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "raw": {"type": "string"},
                    "normalized": {"type": "string"},
                    "source": {"type": "string", "enum": ["prompt", "response"]},
                },
                "required": ["raw", "normalized", "source"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["medicamentos"],
    "additionalProperties": False,
}


async def extract_medications(text: str) -> list[dict]:
    """
    Extrai lista de medicamentos (raw + normalized) de um único texto.
    Usado pelo fluxo PHARMA_CHECK, que só precisa dos fármacos do prompt.
    Determinístico (temp=0) → cacheado no Redis por 24h.

    Levanta `FalhaJSON` quando a chamada falha: lista vazia quer dizer "o texto
    não cita medicamento", e quem chama precisa distinguir as duas coisas
    (C22 do plano-correcoes-2). Falha não vai para o cache.
    """
    cache_key = cache_service.make_key("medication:single", text)
    cached = await cache_service.get_json(cache_key)
    if cached is not None:
        return cached

    dados = await chamar_json(
        nome="extracao_medicamentos",
        modelo="gpt-5.4-mini",
        prompt=SINGLE_EXTRACTION_PROMPT.format(text=text),
        schema=SCHEMA_SINGLE,
        max_tokens=400,
        timeout=10,
    )
    result = [
        {
            "raw": m["raw"].strip(),
            "normalized": m["normalized"].strip().lower(),
        }
        for m in dados["medicamentos"]
        if m["raw"].strip()
    ]
    await cache_service.set_json(cache_key, result, cache_service.TTL_MEDICATION)
    return result


async def extract_from_interaction(
    prompt: str,
    responses: list[str],
) -> list[dict]:
    """
    Extrai medicamentos do prompt e das respostas em uma única chamada LLM.
    Retorna lista de dicts com 'medication_raw', 'medication_normalized' e 'source'.
    Determinístico (temp=0) → cacheado no Redis por 24h.
    """
    all_responses = "\n".join(responses)
    text = f"[PROMPT]\n{prompt}\n\n[RESPOSTA]\n{all_responses}"

    cache_key = cache_service.make_key("medication:interaction", text)
    cached = await cache_service.get_json(cache_key)
    if cached is not None:
        return cached

    try:
        dados = await chamar_json(
            nome="extracao_medicamentos_interacao",
            modelo="gpt-5.4-mini",
            prompt=EXTRACTION_PROMPT.format(text=text),
            schema=SCHEMA_INTERACTION,
            max_tokens=400,
            timeout=10,
        )
    except FalhaJSON as e:
        # Metadado do pós-processamento, que roda num `gather` com especialidade
        # e PubMed: levantar derrubaria os três. Falha não vai para o cache.
        logger.warning("Falha ao extrair medicamentos (interaction): %s", e)
        return []

    results = []
    seen_normalized = set()
    for m in dados["medicamentos"]:
        raw = m["raw"].strip()
        if not raw:
            continue
        normalized = m["normalized"].strip().lower()
        if normalized in seen_normalized:
            continue
        seen_normalized.add(normalized)
        source = m["source"].strip().lower()
        if source not in {"prompt", "response"}:
            source = "response"
        results.append({
            "medication_raw": raw,
            "medication_normalized": normalized,
            "source": source,
        })
    await cache_service.set_json(cache_key, results, cache_service.TTL_MEDICATION)
    return results
