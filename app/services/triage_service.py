
import logging
import re
import unicodedata

from app.services import cache_service
from app.services.integracoes.openai_json import chamar_json
from app.services.orquestrador_modes import (
    PHARMA_CHECK_MIN_CONFIDENCE,
    PHARMA_MODES,
    VALID_MODES,
)

logger = logging.getLogger(__name__)

# Saudações e mensagens sem conteúdo clínico — detectadas localmente (sem
# chamar o modelo de triagem) para evitar que "Oi"/"Olá" virem uma busca
# médica em QUICK_SEARCH quando o médico já está com um modo fixado na UI.
_GREETING_PHRASES = {
    "oi", "ola", "opa", "eae", "e ai", "eai", "salve",
    "bom dia", "boa tarde", "boa noite",
    "tudo bem", "tudo bom", "tudo certo", "como vai",
    "teste", "testando", "test",
    "obrigado", "obrigada", "valeu", "vlw", "blz", "beleza",
    "tchau", "ate mais", "ate logo",
}


def _normalize_for_greeting_check(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    normalized = normalized.lower().strip()
    normalized = re.sub(r"[!?.,;]+$", "", normalized).strip()
    return normalized


def is_off_topic_greeting(prompt: str) -> bool:
    """Heurística local (sem custo de API) para saudações/mensagens triviais.

    Só considera mensagens curtas — evita falso-positivo em perguntas
    clínicas legítimas que por acaso comecem com uma saudação.
    """
    if len(prompt) > 40:
        return False
    normalized = _normalize_for_greeting_check(prompt)
    return normalized in _GREETING_PHRASES

# C37: um gabarito só. O prompt anterior punha "contraindicações" e "doses" na
# busca rápida E na bula, com um exemplo para cada lado, e o modelo sorteava. A
# regra agora é a do gabarito revisado (`tests/evals/dados/triagem.jsonl`): o
# medicamento em si é bula; o medicamento aplicado a uma situação é busca
# rápida. Os exemplos não repetem casos do conjunto de avaliação.
TRIAGE_PROMPT = """Você é o sistema de triagem da plataforma Médico 360. Classifique a mensagem do médico em EXATAMENTE uma categoria e diga o quanto tem certeza.

Categorias:
- QUICK_SEARCH: pergunta direta, de resposta curta, que aplica o conhecimento a uma situação: dose para uma indicação, ajuste de dose (renal, hepático, peso, idade), se um fármaco pode ser usado num cenário, tempo de tratamento, critério diagnóstico, protocolo, CID.
- CLINICAL_REASONING: um paciente ou quadro concreto pedindo raciocínio ou manejo: caso clínico, diagnóstico diferencial, quadro atípico, vários achados juntos, ou um exame alterado num paciente descrito com a pergunta de como manejar, corrigir, interpretar ou investigar.
- PHARMA_CHECK: interação entre DOIS OU MAIS medicamentos nomeados na mesma pergunta. Nunca para um fármaco só.
- PHARMA_BULA: o que a bula diz de UM medicamento nomeado, sem uma situação clínica em volta: a bula em si, indicações, para que serve, contraindicações, posologia, reações adversas, superdosagem.
- PHARMA_RECEITA: tipo de receita, retenção, Portaria 344 ou dispensação de UM medicamento nomeado.
- PHARMA_GENERICO: genérico, similar intercambiável ou preço de UM medicamento nomeado.
- PRODUCTIVITY: tarefas não clínicas: e-mail, resumo de prontuário, documento, gestão, finanças, carreira.
- OFF_TOPIC: só saudação, agradecimento, despedida ou teste, sem pedido nenhum.

Divisa entre bula e busca rápida: se a pergunta é sobre o medicamento em si, é PHARMA_BULA; se ela põe o medicamento numa indicação, num paciente ou numa condição (infecção, função renal, peso, gestação), é QUICK_SEARCH.

Divisa entre busca rápida e raciocínio clínico: se há um paciente com um achado alterado e a pergunta é o que fazer com ele, é CLINICAL_REASONING, mesmo em uma frase só.

Confiança:
- "alta": a categoria é clara.
- "media": dá para classificar, mas outra categoria também caberia.
- "baixa": a mensagem pede ajuda sem dizer com o quê. Uma mensagem assim NÃO é OFF_TOPIC: classifique como QUICK_SEARCH com confiança "baixa", para o médico poder completar a pergunta.

Retorne APENAS um JSON com dois campos: "mode" (uma das 8 categorias) e "confianca" ("alta", "media" ou "baixa").

Exemplos:
- "Warfarina interage com AAS?" → {{"mode": "PHARMA_CHECK", "confianca": "alta"}}
- "Posso associar sertralina e tramadol?" → {{"mode": "PHARMA_CHECK", "confianca": "alta"}}
- "Bula do Dorflex" → {{"mode": "PHARMA_BULA", "confianca": "alta"}}
- "Contraindicações do omeprazol" → {{"mode": "PHARMA_BULA", "confianca": "alta"}}
- "Posologia do Rivotril" → {{"mode": "PHARMA_BULA", "confianca": "media"}}
- "Rivotril precisa de receita azul?" → {{"mode": "PHARMA_RECEITA", "confianca": "alta"}}
- "Tem genérico do Tylenol?" → {{"mode": "PHARMA_GENERICO", "confianca": "alta"}}
- "Qual a dose de amoxicilina pra sinusite?" → {{"mode": "QUICK_SEARCH", "confianca": "alta"}}
- "Losartana pode ser usada na gestação?" → {{"mode": "QUICK_SEARCH", "confianca": "media"}}
- "Potássio de 6,8 em paciente renal crônico, o que fazer agora?" → {{"mode": "CLINICAL_REASONING", "confianca": "alta"}}
- "Paciente 60 anos, diabético, com dor torácica e dispneia. ECG com supra de ST em V1-V4" → {{"mode": "CLINICAL_REASONING", "confianca": "alta"}}
- "Me ajuda a montar um cronograma de atividades físicas" → {{"mode": "PRODUCTIVITY", "confianca": "alta"}}
- "Bom dia" → {{"mode": "OFF_TOPIC", "confianca": "alta"}}
- "me dá uma luz aqui" → {{"mode": "QUICK_SEARCH", "confianca": "baixa"}}

Pergunta: {prompt}"""

# Os modos que o prompt acima oferece, na ordem dele. O schema estrito os
# impõe como `enum`: o modelo não consegue devolver outro (C22).
MODOS_DA_TRIAGEM = (
    "QUICK_SEARCH", "CLINICAL_REASONING", "PHARMA_CHECK", "PHARMA_BULA",
    "PHARMA_RECEITA", "PHARMA_GENERICO", "PRODUCTIVITY", "OFF_TOPIC",
)

# O rótulo vira número para os pisos de `decidir_rota`, que não mudam:
# baixa fica abaixo de CONFIANCA_MINIMA_TRIAGEM (pede reformulação), média
# entre os pisos (responde, sem acionar a farmácia), alta acima de
# PHARMA_CHECK_MIN_CONFIDENCE. `tests/test_triagem_confianca.py` amarra isso.
CONFIANCA_DO_ROTULO = {"alta": 0.95, "media": 0.8, "baixa": 0.5}

SCHEMA_TRIAGEM = {
    "type": "object",
    "properties": {
        "mode": {"type": "string", "enum": list(MODOS_DA_TRIAGEM)},
        "confianca": {"type": "string", "enum": list(CONFIANCA_DO_ROTULO)},
    },
    "required": ["mode", "confianca"],
    "additionalProperties": False,
}

# Reexportados de `orquestrador_modes`, que é onde os modos passaram a ser
# definidos. Mantidos como nome deste módulo porque é daqui que o resto do
# código já os importava — mover os imports junto seria churn sem ganho.
__all__ = [
    "PHARMA_CHECK_MIN_CONFIDENCE",
    "PHARMA_MODES",
    "VALID_MODES",
    "is_off_topic_greeting",
    "triage",
]


async def triage(prompt: str) -> dict:
    """
    Classifica a pergunta do médico via GPT-5.4 Nano.
    Retorna dict com 'mode' e 'confidence' (o rótulo do modelo já convertido).
    Determinístico (temp=0) → cacheado no Redis por 2h. Fallback: QUICK_SEARCH.
    """
    cache_key = cache_service.make_key("triage", prompt)
    cached = await cache_service.get_json(cache_key)
    if cached is not None:
        return cached

    try:
        # JSON estrito sob o disjuntor das auxiliares (`chamar_json`): com a
        # OpenAI degradada a chamada falha na hora em vez de esperar o timeout,
        # e o `except` abaixo entrega o fallback marcado.
        result = await chamar_json(
            nome="triagem",
            modelo="gpt-5.4-nano",
            prompt=TRIAGE_PROMPT.format(prompt=prompt),
            schema=SCHEMA_TRIAGEM,
            max_tokens=200,
            timeout=10,
        )
        mode = result["mode"].strip().upper()
        confidence = CONFIANCA_DO_ROTULO[result["confianca"]]

        if mode not in VALID_MODES:
            mode = "QUICK_SEARCH"
            confidence = 0.5

        out = {"mode": mode, "confidence": confidence}
        await cache_service.set_json(cache_key, out, cache_service.TTL_TRIAGE)
        return out

    except Exception as e:
        logger.warning(f"Triage falhou, usando fallback QUICK_SEARCH: {e}")
        # `falhou` separa "a triagem não rodou" de "a pergunta é vaga": as duas
        # chegavam como confiança 0, e o médico recebia "reformule a pergunta"
        # por uma queda da OpenAI. Ver `orquestrador_shared.decidir_rota`.
        return {
            "mode": "QUICK_SEARCH",
            "confidence": 0.0,
            "falhou": True,
        }