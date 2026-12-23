"""
Sonnet 5.5 nos modos clínicos, e o que acontece quando ele recusa.

O Sonnet 5.5 recusa em mais categorias que o Sonnet 5 (`general_harms`, por
exemplo, que pega pergunta benigna às vezes). A recusa vem como HTTP 200 com
`stop_reason: "refusal"`: sem tratamento, o médico via uma bolha vazia. O
fallback do servidor só repete recusas de `cyber` e `frontier_llm`, que não são
as de uma pergunta clínica, então a repetição é nossa: recusa antes de qualquer
texto vai para o Sonnet 5 (`FALLBACK_DE_RECUSA`). Se ainda assim não houver
resposta, ou se a recusa vier no meio do texto, o médico recebe o aviso.
"""

from sqlalchemy import select

from app.models.models import InteractionResponse
from app.services import orquestrador_stream_service
from app.services.integracoes import ai_providers
from app.services.integracoes.ai_providers import StreamToken
from app.services.orquestrador_modes import (
    AVISO_RECUSA,
    FALLBACK_DE_RECUSA,
    MODE_MODEL_MAP,
    MODELOS_COM_ESFORCO,
    OrquestradorMode,
)
from tests.test_orquestrador_stream import _coleta, sem_dependencias_externas, servico  # noqa: F401

SONNET_55 = "claude-sonnet-5-5"
SONNET_5 = "claude-sonnet-5"


class ProviderQueRecusa:
    """Recusa nos modelos de `recusa`; responde nos demais."""

    def __init__(self, recusa: set[str], texto_antes_da_recusa: str = ""):
        self.recusa = recusa
        self.texto_antes_da_recusa = texto_antes_da_recusa
        self.modelos: list[str] = []

    async def complete(self, model_id, prompt, **kwargs):
        raise NotImplementedError

    async def stream(self, model_id, prompt, **kwargs):
        self.modelos.append(model_id)
        if model_id in self.recusa:
            if self.texto_antes_da_recusa:
                yield StreamToken(delta=self.texto_antes_da_recusa)
            yield StreamToken(delta="", done=True, tokens_in=10, tokens_out=0, motivo_parada="refusal")
            return
        yield StreamToken(delta="Conduta: amoxicilina 500 mg de 8/8 h.")
        yield StreamToken(delta="", done=True, tokens_in=10, tokens_out=20, motivo_parada="end_turn")


def _texto(eventos) -> str:
    return "".join(d["text"] for e, d in eventos if e == "token")


async def _resposta(db) -> InteractionResponse:
    return (await db.execute(select(InteractionResponse))).scalars().one()


async def _instalar(model_pricing_factory, monkeypatch, provider):
    await model_pricing_factory(model_id=SONNET_55, provider_type="anthropic")
    await model_pricing_factory(model_id=SONNET_5, provider_type="anthropic")
    monkeypatch.setitem(ai_providers.PROVIDER_TYPE_REGISTRY, "anthropic", provider)


def test_modos_clinicos_usam_o_sonnet_5_5_com_esforco():
    assert MODE_MODEL_MAP[OrquestradorMode.CLINICAL_REASONING] == SONNET_55
    assert MODE_MODEL_MAP[OrquestradorMode.EXAM_REVIEW] == SONNET_55
    assert SONNET_55.startswith(MODELOS_COM_ESFORCO)
    assert FALLBACK_DE_RECUSA[SONNET_55] == SONNET_5


async def test_recusa_sem_texto_repete_no_sonnet_5(servico, db, model_pricing_factory, monkeypatch):  # noqa: F811
    provider = ProviderQueRecusa(recusa={SONNET_55})
    await _instalar(model_pricing_factory, monkeypatch, provider)

    eventos = await _coleta(servico, prompt="Paciente com sinusite, conduta?", mode="CLINICAL_REASONING")

    assert provider.modelos == [SONNET_55, SONNET_5]
    assert _texto(eventos) == "Conduta: amoxicilina 500 mg de 8/8 h."
    ir = await _resposta(db)
    assert ir.model_used == SONNET_5
    assert AVISO_RECUSA not in ir.response_text


async def test_recusa_nos_dois_modelos_avisa_o_medico(servico, db, model_pricing_factory, monkeypatch):  # noqa: F811
    provider = ProviderQueRecusa(recusa={SONNET_55, SONNET_5})
    await _instalar(model_pricing_factory, monkeypatch, provider)

    eventos = await _coleta(servico, prompt="Paciente com sinusite, conduta?", mode="CLINICAL_REASONING")

    assert _texto(eventos).strip() == AVISO_RECUSA.strip()
    assert (await _resposta(db)).response_text.strip() == AVISO_RECUSA.strip()


async def test_recusa_no_meio_do_texto_nao_repete_e_avisa(servico, db, model_pricing_factory, monkeypatch):  # noqa: F811
    """O texto já foi para a tela: repetir em outro modelo duplicaria a resposta."""
    provider = ProviderQueRecusa(recusa={SONNET_55}, texto_antes_da_recusa="Começo da resposta. ")
    await _instalar(model_pricing_factory, monkeypatch, provider)

    eventos = await _coleta(servico, prompt="Paciente com sinusite, conduta?", mode="CLINICAL_REASONING")

    assert provider.modelos == [SONNET_55]
    assert _texto(eventos) == "Começo da resposta. " + AVISO_RECUSA


def _cache_ativo(monkeypatch) -> list:
    gravadas: list = []

    async def get_cached_response(*args, **kwargs):
        return None, "dose de amoxicilina na sinusite", [0.1, 0.2]

    async def store_response(*args, **kwargs):
        gravadas.append(args)

    # O cache semântico está desligado por flag (`semantic_cache_enabled`).
    monkeypatch.setattr(orquestrador_stream_service, "pode_usar_cache", lambda modo, mensagens: True)
    monkeypatch.setattr(orquestrador_stream_service, "get_cached_response", get_cached_response)
    monkeypatch.setattr(orquestrador_stream_service, "store_response", store_response)
    return gravadas


async def test_resposta_normal_entra_no_cache(servico, db, model_pricing_factory, monkeypatch):  # noqa: F811
    """Controle do teste abaixo: com o cache ativo, a resposta boa é gravada."""
    gravadas = _cache_ativo(monkeypatch)
    await _instalar(model_pricing_factory, monkeypatch, ProviderQueRecusa(recusa=set()))

    await _coleta(servico, prompt="Qual a dose de amoxicilina na sinusite?", mode="CLINICAL_REASONING")

    assert len(gravadas) == 1


async def test_resposta_recusada_nao_entra_no_cache(servico, db, model_pricing_factory, monkeypatch):  # noqa: F811
    gravadas = _cache_ativo(monkeypatch)
    await _instalar(model_pricing_factory, monkeypatch, ProviderQueRecusa(recusa={SONNET_55, SONNET_5}))

    await _coleta(servico, prompt="Qual a dose de amoxicilina na sinusite?", mode="CLINICAL_REASONING")

    assert gravadas == []
