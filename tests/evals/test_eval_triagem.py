"""
C35, item 1: triagem, medida pela ROTA FINAL.

Mede `decidir_rota`, não só a `triage`: o médico sente o modo que sobra depois
dos pisos de confiança (bula com confiança baixa vira busca rápida; pergunta
vaga vira pedido de reformulação). `REFINAR` é esse pedido.

O gabarito (`dados/triagem.jsonl`) foi escrito por código e precisa da revisão
do Ruben: `rota` é o que deveria acontecer; `tambem_aceita`, o que não é erro
grave. A tag `fronteira` marca a divisa bula × busca rápida, onde a triagem
mais erra. Sem barra por enquanto: a primeira rodada é a linha de base.
"""

import asyncio
from collections import Counter

from app.services.orquestrador_shared import decidir_rota
from app.services.triage_service import triage
from tests.evals.comum import PORTOES, ler, relatar

pytestmark = PORTOES

CONCORRENCIA = 6


async def test_triagem(medidor, monkeypatch):
    casos = ler("triagem.jsonl")
    falhas_tecnicas: list[str] = []

    import app.services.orquestrador_shared as shared

    async def triagem_que_anota(prompt: str) -> dict:
        resultado = await triage(prompt)
        if resultado.get("falhou"):
            falhas_tecnicas.append(prompt)
        return resultado

    monkeypatch.setattr(shared, "triage", triagem_que_anota)
    limite = asyncio.Semaphore(CONCORRENCIA)

    async def um(caso: dict) -> dict:
        async with limite:
            decisao = await decidir_rota(caso["texto"], caso.get("modo_ui"), False)
        rota = "REFINAR" if decisao.precisa_refinar else decisao.mode
        aceitas = {caso["rota"], *caso.get("tambem_aceita", [])}
        return {
            **caso,
            "obtida": rota,
            "confianca": round(decisao.confidence, 2),
            "exata": rota == caso["rota"],
            "aceitavel": rota in aceitas,
        }

    resultados = await asyncio.gather(*(um(c) for c in casos))

    total = len(resultados)
    fronteira = [r for r in resultados if "fronteira" in r.get("tags", [])]
    por_rota = {}
    for rota in sorted({r["rota"] for r in resultados}):
        grupo = [r for r in resultados if r["rota"] == rota]
        por_rota[rota] = f"{sum(r['exata'] for r in grupo)}/{len(grupo)}"
    trocas = Counter(f"{r['rota']} → {r['obtida']}" for r in resultados if not r["exata"])

    placar = {
        "exatas": f"{sum(r['exata'] for r in resultados)}/{total}",
        "aceitaveis": f"{sum(r['aceitavel'] for r in resultados)}/{total}",
        "fronteira_exatas": f"{sum(r['exata'] for r in fronteira)}/{len(fronteira)}",
        "por_rota_esperada": por_rota,
        "trocas": dict(trocas.most_common()),
        "falhas_tecnicas": len(falhas_tecnicas),
    }
    relatar("triagem", placar, resultados, medidor)

    # Falha técnica não é erro de classificação: uma rodada com a OpenAI fora
    # do ar mediria o fallback, e a linha de base sairia errada.
    assert not falhas_tecnicas, f"{len(falhas_tecnicas)} triagens não rodaram"
