"""
C35, item 3: o verificador de clarificação (`check_clarification`).

Barra do plano: ZERO bloqueio indevido nas 25 que passam. Pedir ao médico o
que ele já deu é, nas palavras do prompt, "o pior resultado possível desta
etapa". As 5 vagas medem o outro lado, sem barra.

Uma falha da chamada vira "suficiente" em produção, de propósito. Aqui isso
mascararia o resultado: a resposta de verdade sempre traz `questions` (o schema
exige), e o fallback não. Sem `questions`, conta como falha técnica.
"""

import asyncio

from app.services.orquestrador_shared import check_clarification
from tests.evals.comum import PORTOES, ler, relatar

pytestmark = PORTOES

CONCORRENCIA = 6


async def test_clarificacao(medidor):
    casos = ler("clarificacao.jsonl")
    limite = asyncio.Semaphore(CONCORRENCIA)

    async def um(caso):
        async with limite:
            r = await check_clarification(caso["texto"], caso.get("contexto"))
        return {
            **caso,
            "falha": "questions" not in r,
            "julgou_suficiente": bool(r.get("sufficient")),
            "perguntas": r.get("questions", []),
        }

    resultados = await asyncio.gather(*(um(c) for c in casos))
    validos = [r for r in resultados if not r["falha"]]
    bloqueios = [r for r in validos if r["suficiente"] and not r["julgou_suficiente"]]
    vagas = [r for r in validos if not r["suficiente"]]
    placar = {
        "bloqueios_indevidos": f"{len(bloqueios)}/{sum(r['suficiente'] for r in validos)}",
        "bloqueados": [r["id"] for r in bloqueios],
        "vagas_detectadas": f"{sum(not r['julgou_suficiente'] for r in vagas)}/{len(vagas)}",
        "falhas_tecnicas": len(resultados) - len(validos),
    }
    relatar("clarificacao", placar, resultados, medidor)

    assert len(validos) == len(resultados), "chamadas que caíram no fallback"
    assert not bloqueios, f"bloqueio indevido: {[r['id'] for r in bloqueios]}"
