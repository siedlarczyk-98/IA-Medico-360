"""
Atendimento dos modos de farmácia (PHARMA_CHECK, PHARMA_BULA, PHARMA_RECEITA,
PHARMA_GENERICO): consulta a base PharmaDB e, quando ela falha ou não acha o
medicamento, cai para um modelo com o aviso de que a resposta não veio da base.

Morava em `orquestrador_service`, junto da rota `/orquestrador/query`, e o stream
o importava de dentro de uma função para não criar ciclo. A rota foi aposentada
(C32 de `docs/plano-correcoes-2.md`); o atendimento de farmácia ficou aqui, sem
mudança de comportamento, e é o stream quem o chama.

Não streama: a resposta vem da base inteira de uma vez, ou de um `complete` do
modelo de fallback.
"""

import inspect
import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.prompts import build_orquestrador_prompt
from app.models.models import ModelPricing, PharmaAlert
from app.services import resposta_truncada
from app.services.integracoes.ai_providers import get_provider_by_type
from app.services.orquestrador_modes import (
    FALLBACK_MODELS,
    MODE_MODEL_MAP,
    MODE_TEMPERATURE_MAP,
)

logger = logging.getLogger(__name__)



# Configuração por modo PharmaDB: (método de busca, método de formatação, rótulo).
# Os três fluxos compartilham a mesma lógica — só mudam essas três peças.
PHARMA_MODE_CONFIG = {
    "PHARMA_BULA": ("buscar_bula", "formatar_bula", "bula"),
    "PHARMA_RECEITA": ("buscar_receita", "formatar_receita", "receituário"),
    "PHARMA_GENERICO": ("buscar_genericos", "formatar_genericos", "genéricos"),
}

# A extração dos nomes falhou (OpenAI fora, resposta cortada): a base não foi
# consultada. Mesmo molde dos avisos de base indisponível.
AVISO_EXTRACAO_FALHOU = (
    "⚠️ *Não consegui identificar os medicamentos para consultar a base PharmaDB agora.* "
    "Segue análise com base no conhecimento do modelo:\n\n"
)


class AtendimentoFarmacia:
    """Responde um modo de farmácia. Devolve `text`, `model_id` (`"pharmadb"`
    quando veio da base) e `is_fallback`."""

    def __init__(self, db: AsyncSession, user_id: UUID | None = None,
                 user_specialty: str | None = None, user_med_status: str | None = None):
        self.db = db
        self.user_id = user_id
        self.user_specialty = user_specialty
        self.user_med_status = user_med_status

    async def responder(self, mode: str, prompt: str, interaction_id) -> dict:
        if mode == "PHARMA_CHECK":
            return await self._handle_pharma_check(prompt, interaction_id)
        if mode in PHARMA_MODE_CONFIG:
            return await self._handle_pharma(prompt, mode)
        raise ValueError(f"modo de farmácia sem handler: {mode}")

    # ── Modelo (fallback quando a base não responde) ──────────

    async def _handle_ai_agent(self, mode: str, prompt: str, image_content: dict | None = None, history: list[dict] | None = None) -> dict:
        model_id = MODE_MODEL_MAP[mode]
        system_prompt = build_orquestrador_prompt(mode, self.user_specialty, self.user_med_status)

        result = await self.db.execute(
            select(ModelPricing).where(
                ModelPricing.model_id == model_id,
                ModelPricing.status.is_(True),
            )
        )
        model_info = result.scalar_one_or_none()

        if not model_info:
            return {"text": f"Modelo {model_id} não disponível.", "error": "model_not_found"}

        provider = get_provider_by_type(model_info.provider_type)
        temperature = MODE_TEMPERATURE_MAP.get(mode, 1.0)

        try:
            response = await provider.complete(
                model_id, prompt, system_prompt=system_prompt, temperature=temperature, image_content=image_content, history=history
            )
            return {
                "text": resposta_truncada.com_aviso(
                    response.text, response.truncado, modelo=model_id, onde=f"farmacia:{mode}"
                ),
                "truncada": response.truncado,
                "model_id": model_id,
                "tokens_in": response.tokens_in,
                "tokens_out": response.tokens_out,
                "cache_leitura": response.cache_leitura,
                "cache_escrita": response.cache_escrita,
                "is_fallback": False,
                # Consumo de ferramentas integradas (Data Ocean). Vai para
                # `extra_metadata` — ver `build_response_metadata`.
                "tool_usage": response.tool_usage,
            }
        except Exception as e:
            # Tipo da exceção junto da mensagem: um `httpx.ReadTimeout` tem
            # `str()` vazio, e o log saía sem dizer que a causa era timeout.
            logger.warning(
                "Falha no %s: %s: %s. Tentando fallback...",
                model_id, type(e).__name__, e or "(sem mensagem)",
            )
            return await self._try_fallback(
                mode, prompt, system_prompt, str(e), history=history, image_content=image_content
            )

    # ── Fallback ─────────────────────────────────────────────

    async def _try_fallback(
        self,
        mode: str,
        prompt: str,
        system_prompt: str,
        original_error: str,
        history: list[dict] | None = None,
        image_content: dict | list | None = None,
    ) -> dict:
        """Tenta a cadeia de fallback do modo.

        `image_content` é repassado: sem isso, uma leitura de exame que caísse
        no fallback perdia a imagem no caminho e o modelo secundário respondia
        sobre um exame que nunca recebeu — com o médico vendo o anexo na tela e
        nenhum aviso de que ele não chegou.
        """
        for fallback_model in FALLBACK_MODELS.get(mode, []):
            result = await self.db.execute(
                select(ModelPricing).where(
                    ModelPricing.model_id == fallback_model,
                    ModelPricing.status.is_(True),
                )
            )
            model_info = result.scalar_one_or_none()
            if not model_info:
                continue

            try:
                provider = get_provider_by_type(model_info.provider_type)
                response = await provider.complete(
                    fallback_model,
                    prompt,
                    system_prompt=system_prompt,
                    history=history,
                    image_content=image_content,
                )
                return {
                    "text": resposta_truncada.com_aviso(
                        response.text, response.truncado, modelo=fallback_model, onde=f"fallback:{mode}"
                    ),
                    "truncada": response.truncado,
                    "model_id": fallback_model,
                    "tokens_in": response.tokens_in,
                    "tokens_out": response.tokens_out,
                    "cache_leitura": response.cache_leitura,
                    "cache_escrita": response.cache_escrita,
                    "is_fallback": True,
                }
            except Exception as e:
                logger.warning(
                    "Fallback %s também falhou: %s: %s",
                    fallback_model, type(e).__name__, e or "(sem mensagem)",
                )
                continue

        return {
            "text": "Desculpe, não foi possível processar sua consulta no momento. Tente novamente em instantes.",
            "error": original_error,
            "is_fallback": True,
        }

    # ── PHARMA_CHECK ─────────────────────────────────────────

    async def _handle_pharma_check(self, prompt: str, interaction_id) -> dict:
        from app.services.integracoes.openai_json import FalhaJSON
        from app.services.integracoes.pharmadb_service import get_pharmadb_service
        from app.services.medication_extractor import extract_medications

        pharmadb = get_pharmadb_service()

        try:
            meds = await extract_medications(prompt)
        except FalhaJSON as e:
            # Falha não é "menos de 2": a pergunta pode citar dois fármacos.
            logger.warning("Extração de medicamentos falhou no PHARMA_CHECK: %s", e)
            return await self._fallback_com_aviso(
                "CLINICAL_REASONING", prompt, AVISO_EXTRACAO_FALHOU,
            )
        # Usa normalized (genérico) para busca de PA
        nomes = [m.get("normalized") or m.get("raw", "") for m in meds if m.get("normalized") or m.get("raw")]

        if len(nomes) < 2:
            return {
                "text": "⚠️ Preciso de pelo menos 2 medicamentos para checar interações. Reformule sua pergunta incluindo os medicamentos que deseja verificar.",
                "model_id": "pharmadb",
                "is_fallback": False,
            }

        try:
            resultado = await pharmadb.checar_interacoes(nomes)
        except Exception as e:
            logger.warning(f"PharmaDB indisponível, caindo para CLINICAL_REASONING: {e}")
            aviso = (
                "⚠️ *A checagem automática de interações está temporariamente indisponível.* "
                "Segue análise clínica com base no conhecimento do modelo:\n\n"
            )
            fallback = await self._handle_ai_agent("CLINICAL_REASONING", prompt)
            fallback["text"] = aviso + fallback.get("text", "")
            fallback["is_fallback"] = True
            return fallback

        for alerta in resultado.get("interacoes", []):
            self.db.add(PharmaAlert(
                interaction_id=interaction_id,
                alert_level=alerta["semaforo_level"],
                alert_color=alerta["semaforo_color"],
                description=f"{alerta['pa_a']} ↔ {alerta['pa_b']}: {alerta['efeito_clinico']}",
                source_api="pharmadb",
            ))

        texto = pharmadb.formatar_interacoes(resultado)

        return {
            "text": texto,
            "model_id": "pharmadb",
            "is_fallback": False,
        }

    async def _extrair_nome_medicamento(self, prompt: str) -> tuple[str | None, str | None]:
        """Retorna (raw, normalized) do primeiro medicamento extraído do prompt."""
        from app.services.medication_extractor import extract_medications
        meds = await extract_medications(prompt)
        if not meds:
            return None, None
        return meds[0].get("raw") or "", meds[0].get("normalized") or ""

    async def _buscar_com_fallback(self, buscar_fn, raw: str, normalized: str):
        """Tenta buscar pelo raw; se não achar, tenta pelo normalized."""
        resultado = await buscar_fn(raw)
        if resultado is None and normalized and normalized.lower() != raw.lower():
            resultado = await buscar_fn(normalized)
        return resultado

    # ── PHARMA_BULA / RECEITA / GENERICO ──────────────────────

    async def _handle_pharma(self, prompt: str, mode: str) -> dict:
        """
        Fluxo único para os modos PharmaDB baseados em medicamento
        (bula/receita/genérico). As diferenças por modo vêm de PHARMA_MODE_CONFIG.
        """
        from app.services.integracoes.pharmadb_service import get_pharmadb_service

        pharmadb = get_pharmadb_service()
        buscar_attr, formatar_attr, label = PHARMA_MODE_CONFIG[mode]

        from app.services.integracoes.openai_json import FalhaJSON

        try:
            raw, normalized = await self._extrair_nome_medicamento(prompt)
        except FalhaJSON as e:
            # Falha não é "não identifiquei o nome": a pergunta pode citá-lo.
            logger.warning("Extração de medicamento falhou em %s: %s", mode, e)
            return await self._fallback_com_aviso("QUICK_SEARCH", prompt, AVISO_EXTRACAO_FALHOU)
        if not raw and not normalized:
            return {
                "text": "⚠️ Não identifiquei o nome do medicamento na sua pergunta. Por favor, informe o nome do produto.",
                "model_id": "pharmadb",
                "is_fallback": False,
            }

        # O `getattr` fica FORA do `try`: resolver o nome do método é erro de
        # programação (um nome trocado em `PHARMA_MODE_CONFIG`), não falha de
        # infraestrutura. Dentro do `try`, o `AttributeError` caía no `except` e
        # virava "PharmaDB indisponível" — a base no ar, o médico recebendo o
        # aviso de indisponibilidade, e nada no log apontando para a causa real.
        buscar = getattr(pharmadb, buscar_attr)
        #
        # `mensagem_nao_encontrado` fica DENTRO: ela consulta produto e histórico
        # para enriquecer o texto, e a base pode cair entre uma chamada e outra.
        # Só se afirma "não encontrado" quando todas as consultas responderam.
        try:
            resultado = await self._buscar_com_fallback(buscar, raw, normalized)
            msg_nao_encontrado = None
            if not resultado:
                msg_nao_encontrado = await pharmadb.mensagem_nao_encontrado(raw or normalized, label)
        except Exception as e:
            logger.warning("PharmaDB %s indisponível: %s: %s", label, type(e).__name__, e)
            return await self._pharma_fallback(prompt)

        if not resultado:
            return {"text": msg_nao_encontrado, "model_id": "pharmadb", "is_fallback": False}

        # formatar_bula é async; formatar_receita/genericos são síncronos.
        formatado = getattr(pharmadb, formatar_attr)(resultado)
        if inspect.isawaitable(formatado):
            formatado = await formatado

        return {"text": formatado, "model_id": "pharmadb", "is_fallback": False}

    async def _pharma_fallback(self, prompt: str) -> dict:
        aviso = (
            "⚠️ *A base PharmaDB está temporariamente indisponível.* "
            "Segue análise com base no conhecimento do modelo:\n\n"
        )
        return await self._fallback_com_aviso("QUICK_SEARCH", prompt, aviso)

    async def _fallback_com_aviso(self, modo: str, prompt: str, aviso: str) -> dict:
        fallback = await self._handle_ai_agent(modo, prompt)
        fallback["text"] = aviso + fallback.get("text", "")
        fallback["is_fallback"] = True
        return fallback

    # Clarificação e resolução de conversa vivem em `orquestrador_shared`:
    # eram idênticas às do serviço de streaming, com `self.db` como única
    # diferença.
