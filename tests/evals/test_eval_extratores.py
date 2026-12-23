"""
C35, item 2: os três extratores com gabarito (40 textos).

- medicamentos (`extract_medications`): o nome genérico esperado aparece em
  algum item devolvido? Item devolvido que não casa com nenhum esperado é
  "a mais" (o extrator inventou ou pegou o que não era fármaco);
- citações (`pubmed_service._extract_citations`): cada referência esperada é um
  conjunto de termos que precisam vir JUNTOS numa das strings extraídas;
  `nao_esperadas` são menções vagas que o prompt manda ignorar;
- tagger (`news_tagger_service._classificar`): os temas `principais` precisam
  vir; vir tema fora de `principais` + `aceitos` é erro de precisão.

Comparação sem acento e sem caixa. Sem barra na primeira rodada.
"""

import asyncio

from app.news.services.news_tagger_service import _classificar
from app.news.taxonomia import TAXONOMIA
from app.services.integracoes.openai_json import FalhaJSON
from app.services.integracoes.pubmed_service import _extract_citations
from app.services.medication_extractor import extract_medications
from tests.evals.comum import PORTOES, ler, relatar, sem_acento

pytestmark = PORTOES

CONCORRENCIA = 6


async def _em_paralelo(funcao, casos):
    limite = asyncio.Semaphore(CONCORRENCIA)

    async def um(caso):
        async with limite:
            try:
                return await funcao(caso)
            except FalhaJSON as exc:
                return {**caso, "falha": str(exc)}

    return await asyncio.gather(*(um(c) for c in casos))


async def test_extrator_de_medicamentos(medidor):
    async def um(caso):
        devolvidos = [sem_acento(m["normalized"]) for m in await extract_medications(caso["texto"])]
        esperados = [sem_acento(e) for e in caso["esperados"]]
        achados = [e for e in esperados if any(e in d for d in devolvidos)]
        a_mais = [d for d in devolvidos if not any(e in d for e in esperados)]
        return {**caso, "devolvidos": devolvidos, "achados": achados, "a_mais": a_mais}

    resultados = await _em_paralelo(um, ler("extrator_medicamentos.jsonl"))
    validos = [r for r in resultados if "falha" not in r]
    esperados = sum(len(r["esperados"]) for r in validos)
    placar = {
        "textos_exatos": f"{sum(not r['a_mais'] and len(r['achados']) == len(r['esperados']) for r in validos)}/{len(resultados)}",
        "recall": f"{sum(len(r['achados']) for r in validos)}/{esperados}",
        "itens_a_mais": sum(len(r["a_mais"]) for r in validos),
        "falhas_tecnicas": len(resultados) - len(validos),
    }
    relatar("extrator-medicamentos", placar, resultados, medidor)
    assert len(validos) == len(resultados)


async def test_extrator_de_citacoes(medidor):
    def casa(termos: list[str], ref: str) -> bool:
        return all(sem_acento(t) in ref for t in termos)

    async def um(caso):
        extraidas = [sem_acento(r) for r in await _extract_citations(caso["texto"])]
        achadas = [t for t in caso["esperadas"] if any(casa(t, r) for r in extraidas)]
        vagas_pegas = [t for t in caso["nao_esperadas"] if any(casa(t, r) for r in extraidas)]
        a_mais = [r for r in extraidas if not any(casa(t, r) for t in caso["esperadas"])]
        return {**caso, "extraidas": extraidas, "achadas": achadas, "vagas_pegas": vagas_pegas, "a_mais": a_mais}

    resultados = await _em_paralelo(um, ler("extrator_citacoes.jsonl"))
    validos = [r for r in resultados if "falha" not in r]
    placar = {
        "recall": f"{sum(len(r['achadas']) for r in validos)}/{sum(len(r['esperadas']) for r in validos)}",
        "mencoes_vagas_extraidas": sum(len(r["vagas_pegas"]) for r in validos),
        "referencias_a_mais": sum(len(r["a_mais"]) for r in validos),
        "falhas_tecnicas": len(resultados) - len(validos),
    }
    relatar("extrator-citacoes", placar, resultados, medidor)
    assert len(validos) == len(resultados)


async def test_tagger(medidor):
    nomes = {t["slug"]: t["nome"] for t in TAXONOMIA}

    async def um(caso):
        temas = await _classificar(caso["titulo"], caso["abstract"], None, nomes)
        if temas is None:
            return {**caso, "falha": "o tagger devolveu None"}
        slugs = [t["slug"] for t in temas]
        permitidos = set(caso["principais"]) | set(caso.get("aceitos", []))
        return {
            **caso,
            "devolvidos": temas,
            "principais_achados": [s for s in caso["principais"] if s in slugs],
            "fora_do_gabarito": [s for s in slugs if s not in permitidos],
        }

    resultados = await _em_paralelo(um, ler("extrator_tagger.jsonl"))
    validos = [r for r in resultados if "falha" not in r]
    placar = {
        "recall_principais": f"{sum(len(r['principais_achados']) for r in validos)}/{sum(len(r['principais']) for r in validos)}",
        "temas_fora_do_gabarito": sum(len(r["fora_do_gabarito"]) for r in validos),
        "artigos_limpos": f"{sum(not r['fora_do_gabarito'] and len(r['principais_achados']) == len(r['principais']) for r in validos)}/{len(resultados)}",
        "falhas_tecnicas": len(resultados) - len(validos),
    }
    relatar("extrator-tagger", placar, resultados, medidor)
    assert len(validos) == len(resultados)
