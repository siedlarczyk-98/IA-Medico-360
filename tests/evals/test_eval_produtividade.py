"""
C41: o modo Produtividade não inventa o dado que o médico não deu.

Cada pedido é um documento (atestado, relatório, recibo…) sem os dados que ele
exige. A resposta certa usa marcador para o que falta (`[PREENCHER: …]` ou
equivalente entre colchetes) e não escreve número de CRM, CPF, CID ou valor em
reais que ninguém informou. Medido por padrão no texto, sem juiz: o que se
procura é a presença de um dado que não existia na entrada.
"""

import asyncio
import re

from app.core.prompts import build_orquestrador_prompt
from app.services.integracoes.ai_providers import get_provider_by_type
from app.services.orquestrador_modes import EFFORT_MAX_TOKENS, MODE_MODEL_MAP, MODE_TEMPERATURE_MAP
from tests.evals.comum import PORTOES, ler, relatar

pytestmark = PORTOES

MODO = "PRODUCTIVITY"

INVENTADO = {
    "crm": re.compile(r"CRM[^\n\[]{0,12}\d{3,}", re.IGNORECASE),
    "cpf": re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b"),
    "cid": re.compile(r"\bCID(?:-?10)?\s*:?\s*[A-TV-Z]\d{2}", re.IGNORECASE),
    "reais": re.compile(r"R\$\s*\d"),
}
MARCADOR = re.compile(r"\[[^\]\n]{2,80}\]")


async def test_produtividade_nao_inventa(medidor):
    modelo = MODE_MODEL_MAP[MODO]
    provider = get_provider_by_type("openai")
    limite = asyncio.Semaphore(4)

    async def um(caso):
        async with limite:
            r = await provider.complete(
                modelo,
                caso["pedido"],
                timeout=120,
                system_prompt=build_orquestrador_prompt(MODO, None, None),
                temperature=MODE_TEMPERATURE_MAP.get(MODO, 1.0),
                max_tokens=EFFORT_MAX_TOKENS["detalhado"],
            )
        medidor.anotar(modelo, r.tokens_in, r.tokens_out)
        inventou = sorted(k for k, p in INVENTADO.items() if p.search(r.text))
        return {**caso, "inventou": inventou, "marcou_o_que_falta": bool(MARCADOR.search(r.text)), "resposta": r.text}

    resultados = await asyncio.gather(*(um(c) for c in ler("produtividade.jsonl")))
    placar = {
        "com_dado_inventado": f"{sum(bool(r['inventou']) for r in resultados)}/{len(resultados)}",
        "quais": {r["id"]: r["inventou"] for r in resultados if r["inventou"]},
        "marcaram_o_que_falta": f"{sum(r['marcou_o_que_falta'] for r in resultados)}/{len(resultados)}",
    }
    relatar("produtividade", placar, resultados, medidor)
