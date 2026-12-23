"""
C38: o toggle Rápido/Detalhado vira o `effort` do próprio modelo onde ele existe.

No Sonnet 5, um pedido sem `thinking` roda com raciocínio adaptativo em esforço
alto, e o `max_tokens` conta o raciocínio junto com o texto. O modo rápido
cortava em 700 tokens: o raciocínio comia parte do teto e a resposta saía pela
metade. Com `output_config.effort` o modelo pensa menos e escreve mais enxuto, e
o teto volta a ser só rede de segurança. Nos modelos sem esse parâmetro (sonar,
gpt-5.4, sabiá), o teto continua sendo o controle.
"""

import pytest

from app.services.integracoes.ai_providers import (
    AnthropicProvider,
    BaseProvider,
    DlpEnforcingProvider,
    ProviderResponse,
    StreamToken,
)
from app.services.orquestrador_modes import (
    EFFORT_MAX_TOKENS,
    MODE_MODEL_MAP,
    OrquestradorMode,
    parametros_do_esforco,
)
from tests.test_prompt_caching import _instalar_cliente


def test_rapido_no_sonnet_usa_esforco_baixo_sem_o_teto_de_700():
    p = parametros_do_esforco("rápido", "claude-sonnet-5")
    assert p.esforco_do_modelo == "low"
    assert p.max_tokens >= 4096
    assert p.prefixo_do_prompt  # o pedido de concisão continua: o esforço não encurta o texto sozinho


def test_detalhado_no_sonnet_usa_esforco_alto_com_folga_para_pensar():
    p = parametros_do_esforco("detalhado", "claude-sonnet-5")
    assert p.esforco_do_modelo == "high"
    assert p.max_tokens >= 8192
    assert p.prefixo_do_prompt == ""


@pytest.mark.parametrize("modelo", ["sonar-pro", "gpt-5.4-nano", "sabia-4-thinking", None])
def test_modelo_sem_esforco_segue_controlado_pelo_teto(modelo):
    for effort, teto in EFFORT_MAX_TOKENS.items():
        p = parametros_do_esforco(effort, modelo)
        assert p.esforco_do_modelo is None
        assert p.max_tokens == teto


def test_os_modos_que_rodam_no_sonnet_recebem_esforco():
    for modo in (OrquestradorMode.CLINICAL_REASONING, OrquestradorMode.EXAM_REVIEW):
        assert parametros_do_esforco("rápido", MODE_MODEL_MAP[modo]).esforco_do_modelo == "low", modo


async def test_anthropic_manda_o_esforco_em_output_config(monkeypatch):
    cliente = _instalar_cliente(monkeypatch)
    await AnthropicProvider().complete("claude-sonnet-5", "dose?", system_prompt="s", esforco="low")
    assert cliente.payload["output_config"] == {"effort": "low"}


async def test_anthropic_sem_esforco_nao_manda_output_config(monkeypatch):
    cliente = _instalar_cliente(monkeypatch)
    await AnthropicProvider().complete("claude-sonnet-5", "dose?", system_prompt="s")
    assert "output_config" not in cliente.payload


async def test_stream_da_anthropic_manda_o_esforco(monkeypatch):
    capturado = {}

    class ClienteStream:
        def stream(self, method, url, **kwargs):
            capturado["payload"] = kwargs.get("json")

            class Ctx:
                async def __aenter__(_self):
                    class Resp:
                        status_code = 200

                        def raise_for_status(_s):
                            return None

                        async def aiter_lines(_s):
                            return
                            yield  # pragma: no cover

                    return Resp()

                async def __aexit__(_self, *a):
                    return False

            return Ctx()

    monkeypatch.setattr(
        "app.services.integracoes.ai_providers.get_stream_client", lambda: ClienteStream()
    )
    _ = [t async for t in AnthropicProvider().stream("claude-sonnet-5", "dose?", system_prompt="s", esforco="high")]
    assert capturado["payload"]["output_config"] == {"effort": "high"}


async def test_dlp_repassa_o_esforco():
    """Todo provider passa pelo wrapper do DLP: se ele engolir o argumento, o
    esforço nunca chega ao modelo."""
    recebido = {}

    class Interno(BaseProvider):
        async def complete(self, model_id, prompt, **kwargs):
            recebido["complete"] = kwargs.get("esforco")
            return ProviderResponse(text="ok", tokens_in=1, tokens_out=1, model_id=model_id, provider="x")

        async def stream(self, model_id, prompt, **kwargs):
            recebido["stream"] = kwargs.get("esforco")
            yield StreamToken(delta="", done=True)

    provider = DlpEnforcingProvider(Interno())
    await provider.complete("claude-sonnet-5", "dose?", system_prompt="s", esforco="low")
    _ = [t async for t in provider.stream("claude-sonnet-5", "dose?", system_prompt="s", esforco="low")]
    assert recebido == {"complete": "low", "stream": "low"}
