"""
C35, item 5 (plano-correcoes-2): cada resposta diz com que prompt, em que modo,
com que esforço e por que parou.

Sem isto, a avaliação não liga um número a uma versão: "a triagem piorou" não
diz se foi o prompt que mudou ou o modelo que respondeu diferente. O rastro vai
em dois lugares: `extra_metadata["rastreio"]` da `InteractionResponse` (fica no
banco, consultável no Metabase) e atributos `medico360.*` no span do Phoenix.

`prompt_version` é o hash do prompt do MODO, sem o sufixo do perfil do médico:
dois médicos de especialidades diferentes, mesmo prompt, mesma versão.
"""

from sqlalchemy import select

from app.core import prompts, telemetry
from app.models.models import InteractionResponse
from app.services.integracoes import ai_providers
from app.services.integracoes.ai_providers import StreamToken
from tests.test_orquestrador_stream import _coleta, sem_dependencias_externas, servico  # noqa: F401
from tests.test_telemetria_custo import SpanFalso


class StreamQueRecusa:
    async def complete(self, model_id, prompt, **kwargs):
        raise NotImplementedError

    async def stream(self, model_id, prompt, **kwargs):
        yield StreamToken(delta="Não posso ajudar com isso.")
        yield StreamToken(
            delta="", done=True, tokens_in=10, tokens_out=6,
            motivo_parada="refusal", cache_leitura=900, cache_escrita=0,
        )


class StreamQueFalha:
    async def complete(self, model_id, prompt, **kwargs):
        raise RuntimeError("fora do ar")

    async def stream(self, model_id, prompt, **kwargs):
        raise RuntimeError("fora do ar")
        yield  # pragma: no cover


class CompleteQueTermina:
    async def complete(self, model_id, prompt, **kwargs):
        return ai_providers.ProviderResponse(
            text="Resposta do fallback", tokens_in=5, tokens_out=4,
            model_id=model_id, motivo_parada="STOP",
        )


async def _rastreio(db) -> dict:
    ir = (await db.execute(select(InteractionResponse))).scalars().one()
    return ir.extra_metadata["rastreio"]


# ── versão do prompt ─────────────────────────────────────────────────────────


def test_versao_e_do_prompt_do_modo_e_muda_com_o_texto(monkeypatch):
    antes = prompts.versao_do_prompt("QUICK_SEARCH")
    assert len(antes) == 12
    assert antes != prompts.versao_do_prompt("CLINICAL_REASONING")

    monkeypatch.setitem(prompts.MODE_SYSTEM_PROMPTS, "QUICK_SEARCH", "outro texto")
    assert prompts.versao_do_prompt("QUICK_SEARCH") != antes


def test_modo_sem_prompt_nao_tem_versao():
    assert prompts.versao_do_prompt("PHARMA_BULA") is None


# ── gravado na resposta ──────────────────────────────────────────────────────


async def test_resposta_do_modelo_grava_o_rastro(servico, db, model_pricing_factory, monkeypatch):  # noqa: F811
    await model_pricing_factory(model_id="sonar-pro", provider_type="perplexity")
    monkeypatch.setitem(ai_providers.PROVIDER_TYPE_REGISTRY, "perplexity", StreamQueRecusa())

    await _coleta(servico, prompt="Posologia da amoxicilina?", mode="QUICK_SEARCH", effort="rápido")

    assert await _rastreio(db) == {
        "prompt_version": prompts.versao_do_prompt("QUICK_SEARCH"),
        "mode": "QUICK_SEARCH",
        "effort": "rápido",
        "motivo_parada": "refusal",
        "cache_leitura": 900,
        "cache_escrita": 0,
    }


async def test_fallback_grava_o_motivo_do_modelo_que_respondeu(servico, db, model_pricing_factory, monkeypatch):  # noqa: F811
    await model_pricing_factory(model_id="sonar-pro", provider_type="perplexity")
    await model_pricing_factory(model_id="gemini-2.5-flash", provider_type="google")
    monkeypatch.setitem(ai_providers.PROVIDER_TYPE_REGISTRY, "perplexity", StreamQueFalha())
    monkeypatch.setitem(ai_providers.PROVIDER_TYPE_REGISTRY, "google", CompleteQueTermina())

    await _coleta(servico, prompt="Posologia da amoxicilina?", mode="QUICK_SEARCH")

    rastreio = await _rastreio(db)
    assert rastreio["motivo_parada"] == "STOP"
    assert rastreio["prompt_version"] == prompts.versao_do_prompt("QUICK_SEARCH")
    assert rastreio["effort"] == "detalhado"


# ── no span do Phoenix ───────────────────────────────────────────────────────


def test_rastro_vai_para_o_span_sem_os_vazios():
    span = SpanFalso()
    telemetry.set_rastreio(span, {"prompt_version": "abc", "mode": "QUICK_SEARCH", "motivo_parada": None})

    assert span.atributos == {"medico360.prompt_version": "abc", "medico360.mode": "QUICK_SEARCH"}


def test_rastro_ignora_span_desligado():
    telemetry.set_rastreio(None, {"mode": "x"})
    span = SpanFalso(recording=False)
    telemetry.set_rastreio(span, {"mode": "x"})
    assert span.atributos == {}
