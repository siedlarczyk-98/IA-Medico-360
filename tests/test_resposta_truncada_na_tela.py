"""
C21 (plano-correcoes-2): a resposta cortada chega ao médico com o aviso, fica
marcada na `InteractionResponse` e não entra no cache.

Os providers marcam o corte (`tests/test_resposta_truncada.py`). Aqui, o caminho
que mostra a resposta: o stream do Kortex (o `/query` saiu no C32 e o agregador
na Q5).
"""

from sqlalchemy import select

from app.models.models import InteractionResponse
from app.services import resposta_truncada
from app.services.integracoes import ai_providers
from app.services.integracoes.ai_providers import ProviderResponse, StreamToken
from tests.test_orquestrador_stream import _coleta, sem_dependencias_externas, servico  # noqa: F401

AVISO = resposta_truncada.AVISO


class StreamCortado:
    async def complete(self, model_id, prompt, **kwargs):
        return ProviderResponse(text="Dose: 5 mg/kg a cada", tokens_in=10, tokens_out=700, model_id=model_id, truncado=True)

    async def stream(self, model_id, prompt, **kwargs):
        yield StreamToken(delta="Dose: 5 mg/kg ")
        yield StreamToken(delta="a cada")
        yield StreamToken(delta="", done=True, tokens_in=10, tokens_out=700, truncado=True)


class StreamQueFalha:
    async def complete(self, model_id, prompt, **kwargs):
        raise RuntimeError("fora do ar")

    async def stream(self, model_id, prompt, **kwargs):
        raise RuntimeError("fora do ar")
        yield  # pragma: no cover


async def _resposta_gravada(db) -> InteractionResponse:
    return (await db.execute(select(InteractionResponse))).scalars().one()


# ── stream do Kortex ─────────────────────────────────────────────────────────

async def test_stream_emite_o_aviso_e_grava_a_marca(servico, db, model_pricing_factory, monkeypatch):  # noqa: F811
    await model_pricing_factory(model_id="sonar-pro", provider_type="perplexity")
    monkeypatch.setitem(ai_providers.PROVIDER_TYPE_REGISTRY, "perplexity", StreamCortado())

    eventos = await _coleta(servico, prompt="Posologia da amoxicilina?", mode="QUICK_SEARCH")

    texto = "".join(d["text"] for e, d in eventos if e == "token")
    assert texto == "Dose: 5 mg/kg a cada" + AVISO
    ir = await _resposta_gravada(db)
    assert ir.response_text.endswith(AVISO)
    assert ir.extra_metadata["truncada"] is True


async def test_stream_inteiro_nao_leva_aviso(servico, db, model_pricing_factory, monkeypatch):  # noqa: F811
    from tests.test_orquestrador_stream import ProviderStreamFake

    await model_pricing_factory(model_id="sonar-pro", provider_type="perplexity")
    monkeypatch.setitem(ai_providers.PROVIDER_TYPE_REGISTRY, "perplexity", ProviderStreamFake())

    eventos = await _coleta(servico, prompt="Posologia da amoxicilina?", mode="QUICK_SEARCH")

    assert AVISO not in "".join(d["text"] for e, d in eventos if e == "token")
    ir = await _resposta_gravada(db)
    assert not (ir.extra_metadata or {}).get("truncada")


async def test_fallback_do_stream_cortado_tambem_avisa(servico, db, model_pricing_factory, monkeypatch):  # noqa: F811
    await model_pricing_factory(model_id="sonar-pro", provider_type="perplexity")
    await model_pricing_factory(model_id="gemini-2.5-flash", provider_type="google")
    monkeypatch.setitem(ai_providers.PROVIDER_TYPE_REGISTRY, "perplexity", StreamQueFalha())
    monkeypatch.setitem(ai_providers.PROVIDER_TYPE_REGISTRY, "google", StreamCortado())

    eventos = await _coleta(servico, prompt="Posologia da amoxicilina?", mode="QUICK_SEARCH")

    assert "".join(d["text"] for e, d in eventos if e == "token").endswith(AVISO)
    assert (await _resposta_gravada(db)).extra_metadata["truncada"] is True
