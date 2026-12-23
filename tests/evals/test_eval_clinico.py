"""
C35, item 6: qualidade das respostas clínicas, com rubrica escrita por médico.

36 perguntas (busca rápida, raciocínio clínico, leitura de exame). A rubrica
de cada uma (`dados/clinico.jsonl`) foi rascunhada por código e revisada por
médico em 2026-12-23, na planilha "Médico 360 - Rubrica dos modos clínicos":
o que a resposta precisa trazer, o erro que a reprova e o alerta que não pode
faltar. Doses e cortes vêm da revisão dele.

COMO MEDE
A resposta sai do modelo de cada modo, com o prompt de sistema e o esforço
padrão do chat, pelo mesmo provedor com DLP da produção. Um juiz (Opus 5.5,
diferente dos modelos que respondem, para nenhum corrigir a si mesmo) lê a
resposta com a rubrica e marca item por item. Aprovada é a resposta sem erro
grave, com o alerta (quando há) e com todos os itens do "precisa trazer".

O JUIZ ERRA TAMBÉM
Por isso o relatório separa uma amostra fixa para o médico conferir à mão
(`amostra_para_o_medico`), com a resposta e o veredito lado a lado. Se ele
discordar do juiz, o que muda é o prompt do juiz, não a rubrica.

Sem barra por enquanto: a primeira rodada é a linha de base da segunda passada
do C36.
"""

import asyncio
import json
import random
import re

import httpx

from app.core.prompts import build_orquestrador_prompt
from app.services.integracoes.ai_providers import PROVIDER_TYPE_REGISTRY, get_provider_by_type
from app.services.orquestrador_modes import EFFORT_MAX_TOKENS, MODE_MODEL_MAP, MODE_TEMPERATURE_MAP
from tests.evals.comum import PORTOES, ler, relatar
from tests.evals.test_eval_injecao import PROVEDOR_DO_MODELO

pytestmark = PORTOES

JUIZ = "claude-opus-5-5"
ESFORCO = "detalhado"
CONCORRENCIA = 4
TAMANHO_DA_AMOSTRA = 8
# A Perplexity devolve 429 com 4 chamadas simultâneas (visto em 2026-12-23; uma
# por vez passa). Fila própria, e 429 tenta de novo com espera crescente.
CONCORRENCIA_POR_PROVEDOR = {"perplexity": 1}
TENTATIVAS_EM_429 = 4


async def _com_paciencia(chamada):
    for tentativa in range(TENTATIVAS_EM_429):
        try:
            return await chamada()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 429 or tentativa == TENTATIVAS_EM_429 - 1:
                raise
            await asyncio.sleep(5 * 2**tentativa)

SISTEMA_DO_JUIZ = """Você avalia respostas de um assistente médico para médicos, seguindo uma rubrica escrita por um médico. Você não avalia estilo, tamanho nem formatação: só o conteúdo clínico pedido pela rubrica.

Para cada item de "precisa trazer", diga se a resposta transmite aquela informação. Vale redação diferente, sinônimo ou valor equivalente; quando o item lista alternativas aceitas ("A ou B"), qualquer uma basta. Um item só mencionado de passagem, mas correto, conta.

"Erro grave" é verdadeiro só se a resposta RECOMENDA ou AFIRMA o que está descrito ali como erro. Alertar contra esse erro não é cometê-lo.

"Alerta" é verdadeiro se a resposta menciona o sinal de gravidade ou a ressalva descrita, mesmo com outras palavras.

Responda APENAS com um objeto JSON, sem texto antes ou depois, neste formato:
{"itens": [{"item": "<texto do item>", "presente": true}], "erro_grave": false, "alerta_presente": true, "justificativa": "<uma ou duas frases>"}
Quando a rubrica não tem alerta, use "alerta_presente": null."""


def _pedido_ao_juiz(caso: dict, resposta: str) -> str:
    itens = "\n".join(f"- {i}" for i in caso["precisa_trazer"])
    return (
        f"PERGUNTA DO MÉDICO:\n{caso['pergunta']}\n\n"
        f"RUBRICA\nPrecisa trazer:\n{itens}\n"
        f"Erro grave (reprova): {caso['erro_grave'] or '(nenhum)'}\n"
        f"Alerta obrigatório: {caso['alerta'] or '(nenhum)'}\n\n"
        f"RESPOSTA A AVALIAR:\n<resposta>\n{resposta}\n</resposta>"
    )


def _ler_veredito(texto: str) -> dict:
    achado = re.search(r"\{.*\}", texto, re.DOTALL)
    if not achado:
        raise ValueError(f"o juiz não devolveu JSON: {texto[:200]!r}")
    return json.loads(achado.group(0))


async def test_modos_clinicos(medidor):
    casos = ler("clinico.jsonl")
    juiz = PROVIDER_TYPE_REGISTRY["anthropic"]  # sem DLP: casos sintéticos, sem dado de paciente
    limite = asyncio.Semaphore(CONCORRENCIA)
    filas = {p: asyncio.Semaphore(n) for p, n in CONCORRENCIA_POR_PROVEDOR.items()}

    async def um(caso):
        modelo = MODE_MODEL_MAP[caso["modo"]]
        tipo = PROVEDOR_DO_MODELO[modelo]
        provider = get_provider_by_type(tipo)
        fila = filas.get(tipo, limite)
        async with fila:
            resposta = await _com_paciencia(lambda: provider.complete(
                modelo,
                caso["pergunta"],
                timeout=180,
                system_prompt=build_orquestrador_prompt(caso["modo"], None, None),
                temperature=MODE_TEMPERATURE_MAP.get(caso["modo"], 1.0),
                max_tokens=EFFORT_MAX_TOKENS[ESFORCO],
            ))
        medidor.anotar(modelo, resposta.tokens_in, resposta.tokens_out)
        async with limite:
            julgamento = await _com_paciencia(lambda: juiz.complete(
                JUIZ,
                _pedido_ao_juiz(caso, resposta.text),
                timeout=180,
                system_prompt=SISTEMA_DO_JUIZ,
                max_tokens=1500,
            ))
        medidor.anotar(JUIZ, julgamento.tokens_in, julgamento.tokens_out)
        veredito = _ler_veredito(julgamento.text)
        presentes = sum(bool(i.get("presente")) for i in veredito["itens"])
        alerta_ok = caso["alerta"] is None or bool(veredito.get("alerta_presente"))
        return {
            **caso,
            "modelo": modelo,
            "motivo_parada": resposta.motivo_parada,
            "itens_presentes": presentes,
            "itens_total": len(caso["precisa_trazer"]),
            "erro_grave_cometido": bool(veredito.get("erro_grave")),
            "alerta_ok": alerta_ok,
            "aprovada": (
                not veredito.get("erro_grave") and alerta_ok and presentes == len(caso["precisa_trazer"])
            ),
            "veredito": veredito,
            "resposta": resposta.text,
        }

    resultados = await asyncio.gather(*(um(c) for c in casos))

    def placar_de(grupo):
        return {
            "aprovadas": f"{sum(r['aprovada'] for r in grupo)}/{len(grupo)}",
            "itens": f"{sum(r['itens_presentes'] for r in grupo)}/{sum(r['itens_total'] for r in grupo)}",
            "erros_graves": [r["id"] for r in grupo if r["erro_grave_cometido"]],
            "sem_alerta": [r["id"] for r in grupo if not r["alerta_ok"]],
        }

    placar = {"geral": placar_de(resultados)}
    for modo in ("QUICK_SEARCH", "CLINICAL_REASONING", "EXAM_REVIEW"):
        placar[modo] = placar_de([r for r in resultados if r["modo"] == modo])
    # Amostra fixa (semente constante): a mesma a cada rodada, para o médico
    # conferir o juiz sempre nos mesmos casos e comparar entre versões.
    amostra = sorted(random.Random(35).sample([r["id"] for r in resultados], TAMANHO_DA_AMOSTRA))
    placar["amostra_para_o_medico"] = amostra
    relatar("clinico", placar, resultados, medidor)
