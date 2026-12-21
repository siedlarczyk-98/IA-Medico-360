
import json
import logging
import re
import unicodedata

from app.core import circuit_breaker
from app.core.config import get_settings
from app.core.http_client import get_client
from app.services import cache_service
from app.services.orquestrador_modes import (
    PHARMA_CHECK_MIN_CONFIDENCE,
    PHARMA_MODES,
    VALID_MODES,
)

logger = logging.getLogger(__name__)

settings = get_settings()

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

TRIAGE_PROMPT = """Você é o sistema de triagem da plataforma Médico 360. Classifique a pergunta do médico em EXATAMENTE uma categoria.

Categorias:
- QUICK_SEARCH: dúvida direta e objetiva — CID, conduta rápida, doses, protocolos simples, efeitos adversos ou contraindicações gerais de um único medicamento
- CLINICAL_REASONING: caso clínico, diagnóstico diferencial, quadro atípico, discussão complexa, múltiplos sintomas, análise de exames
- PHARMA_CHECK: EXCLUSIVAMENTE checagem de interação medicamentosa direta entre DOIS OU MAIS medicamentos explicitamente nomeados. A pergunta deve citar dois ou mais nomes de medicamentos sendo COMPARADOS ou COMBINADOS. NÃO use para dúvida sobre um único fármaco.
- PHARMA_BULA: pedido de bula, indicações, contraindicações, posologia ou reações adversas de UM medicamento específico nomeado. Exemplos: "bula do Dorflex", "indicações do paracetamol", "o que é contraindicado no Rivotril".
- PHARMA_RECEITA: dúvida sobre receituário, tipo de receita, retenção, Portaria 344 ou dispensação de UM medicamento nomeado. Exemplos: "Rivotril precisa de receita?", "qual receita para codeína", "posso vender clonazepam sem retenção?".
- PHARMA_GENERICO: busca de genérico, similar intercambiável ou comparação de preço de UM medicamento nomeado. Exemplos: "tem genérico do Tylenol?", "similar mais barato para Crestor", "intercambiável do Rivotril".
- PRODUCTIVITY: tarefas não clínicas — gerar email, resumir prontuário, redigir laudo, gestão, finanças, carreira
- OFF_TOPIC: saudações, agradecimentos, testes ou mensagens sem nenhum conteúdo clínico/administrativo identificável — não é uma pergunta de verdade. Exemplos: "oi", "olá", "bom dia", "teste", "tudo bem?", "obrigado".

Retorne APENAS um JSON com dois campos:
- "mode": a categoria escolhida (uma das 8 acima)
- "confidence": número de 0 a 1 indicando sua confiança na classificação

Exemplos — PHARMA_CHECK:
- "Posso dar losartana com espironolactona?" → {{"mode": "PHARMA_CHECK", "confidence": 0.97}}
- "Tem interação entre metformina e glibenclamida?" → {{"mode": "PHARMA_CHECK", "confidence": 0.96}}
- "Warfarina interage com AAS?" → {{"mode": "PHARMA_CHECK", "confidence": 0.96}}

Exemplos — PHARMA_BULA:
- "Bula do Dorflex" → {{"mode": "PHARMA_BULA", "confidence": 0.97}}
- "Quais as indicações do paracetamol?" → {{"mode": "PHARMA_BULA", "confidence": 0.95}}
- "Posologia do Rivotril" → {{"mode": "PHARMA_BULA", "confidence": 0.95}}
- "Contraindicações do omeprazol" → {{"mode": "PHARMA_BULA", "confidence": 0.94}}

Exemplos — PHARMA_RECEITA:
- "Rivotril precisa de receita azul?" → {{"mode": "PHARMA_RECEITA", "confidence": 0.97}}
- "Qual receita para dispensar codeína?" → {{"mode": "PHARMA_RECEITA", "confidence": 0.96}}
- "Clonazepam tem retenção de receita?" → {{"mode": "PHARMA_RECEITA", "confidence": 0.95}}

Exemplos — PHARMA_GENERICO:
- "Tem genérico do Tylenol?" → {{"mode": "PHARMA_GENERICO", "confidence": 0.97}}
- "Similar mais barato para o Crestor" → {{"mode": "PHARMA_GENERICO", "confidence": 0.96}}
- "Intercambiável do Rivotril" → {{"mode": "PHARMA_GENERICO", "confidence": 0.95}}

Exemplos — outros:
- "Quais as contraindicações do metoprolol?" → {{"mode": "QUICK_SEARCH", "confidence": 0.94}}
- "Qual a dose de amoxicilina pra sinusite?" → {{"mode": "QUICK_SEARCH", "confidence": 0.95}}
- "Paciente 60 anos, diabético, com dor torácica e dispneia. ECG com supra de ST em V1-V4" → {{"mode": "CLINICAL_REASONING", "confidence": 0.98}}
- "Me ajuda a montar um cronograma de atividades físicas" → {{"mode": "PRODUCTIVITY", "confidence": 0.90}}

Exemplos — OFF_TOPIC:
- "Oi" → {{"mode": "OFF_TOPIC", "confidence": 0.95}}
- "Olá, tudo bem?" → {{"mode": "OFF_TOPIC", "confidence": 0.93}}
- "Bom dia" → {{"mode": "OFF_TOPIC", "confidence": 0.95}}
- "teste" → {{"mode": "OFF_TOPIC", "confidence": 0.9}}
- "obrigado!" → {{"mode": "OFF_TOPIC", "confidence": 0.95}}

Pergunta: {prompt}"""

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
    Retorna dict com 'mode' e 'confidence'.
    Determinístico (temp=0) → cacheado no Redis por 2h. Fallback: QUICK_SEARCH.
    """
    cache_key = cache_service.make_key("triage", prompt)
    cached = await cache_service.get_json(cache_key)
    if cached is not None:
        return cached

    try:
        client = get_client()

        # Sob o disjuntor das auxiliares: se a OpenAI estiver degradada, esta
        # chamada falha na hora em vez de esperar os 10s do timeout, e o
        # `except` abaixo já entrega o fallback QUICK_SEARCH que ela daria de
        # qualquer forma. Ver `circuit_breaker.openai_auxiliares`.
        async def _chamar():
            return await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.openai_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "gpt-5.4-nano",
                    "messages": [
                        {"role": "user", "content": TRIAGE_PROMPT.format(prompt=prompt)},
                    ],
                    # 30 não deixava margem: um JSON com espaço ou cercas de
                    # markdown cortava no meio e virava falha (C18).
                    "max_completion_tokens": 200,
                    "temperature": 0,
                },
                timeout=10,
            )

        resp = await circuit_breaker.openai_auxiliares.chama(_chamar)
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"].strip()
        content = content.replace("```json", "").replace("```", "").strip()

        result = json.loads(content)
        mode = result.get("mode", "").strip().upper()
        confidence = float(result.get("confidence", 0))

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