"""
C21 (plano-correcoes-2): resposta cortada pelo limite de tokens é detectada.

Nenhum provider lia o motivo de parada. O modo "rápido" corta em 700 tokens, e
uma tabela de doses podia terminar no meio de uma linha sem nada na tela dizer
que faltava o resto. Cada API diz isso de um jeito:

| Provider | Onde | Valor de corte |
|---|---|---|
| Anthropic | `stop_reason` (no stream, `message_delta.delta`) | `max_tokens` |
| OpenAI chat, Perplexity, Maritaca | `choices[0].finish_reason` | `length` |
| OpenAI Responses (busca web) | `status` + `incomplete_details.reason` | `incomplete` / `max_output_tokens` |
| Gemini | `candidates[0].finishReason` | `MAX_TOKENS` |

O provider só marca `truncado`. Quem mostra a resposta ao médico anexa o aviso.
"""

import json

import httpx
import pytest

from app.services.integracoes.ai_providers import (
    AnthropicProvider,
    GeminiProvider,
    MaritacaProvider,
    OpenAIProvider,
    PerplexityProvider,
)
from tests.test_providers_streaming import ClienteSSE, sse


@pytest.fixture
def instalar_cliente(monkeypatch):
    def _instalar(linhas) -> ClienteSSE:
        cliente = ClienteSSE(linhas)
        monkeypatch.setattr(
            "app.services.integracoes.ai_providers.get_stream_client", lambda: cliente
        )
        return cliente

    return _instalar


def _cliente(resposta: dict):
    def responder(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=resposta)

    return httpx.AsyncClient(transport=httpx.MockTransport(responder))


@pytest.fixture
def responder_com(monkeypatch):
    def _instalar(resposta: dict):
        for modulo in (
            "app.services.integracoes.ai_providers",
            "app.services.integracoes.pharmadb_service",
            "app.services.file_extractor_service",
        ):
            monkeypatch.setattr(f"{modulo}.get_client", lambda: _cliente(resposta))

    return _instalar


def _anthropic(stop_reason):
    return {
        "content": [{"type": "text", "text": "Dose: 5 mg/kg"}],
        "stop_reason": stop_reason,
        "usage": {"input_tokens": 10, "output_tokens": 700},
    }


def _chat(finish_reason):
    return {
        "choices": [{"message": {"content": "Dose: 5 mg/kg"}, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 700},
    }


def _responses(status, motivo=None):
    return {
        "status": status,
        "incomplete_details": {"reason": motivo} if motivo else None,
        "output": [{"type": "message", "content": [{"type": "output_text", "text": "Dose: 5 mg/kg"}]}],
        "usage": {"input_tokens": 10, "output_tokens": 700},
    }


def _gemini(finish):
    return {
        "candidates": [{"content": {"parts": [{"text": "Dose: 5 mg/kg"}]}, "finishReason": finish}],
        "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 700},
    }


# ── complete ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("provider", "modelo", "cortada", "inteira", "kwargs"),
    [
        (AnthropicProvider, "claude-sonnet-5", _anthropic("max_tokens"), _anthropic("end_turn"), {}),
        (OpenAIProvider, "gpt-5.4-mini", _chat("length"), _chat("stop"), {}),
        (
            OpenAIProvider, "gpt-5.4-mini",
            _responses("incomplete", "max_output_tokens"), _responses("completed"),
            {"web_search": True},
        ),
        (GeminiProvider, "gemini-2.5-flash", _gemini("MAX_TOKENS"), _gemini("STOP"), {}),
        (PerplexityProvider, "sonar-pro", _chat("length"), _chat("stop"), {}),
        (MaritacaProvider, "sabia-4", _chat("length"), _chat("stop"), {}),
    ],
    ids=["anthropic", "openai-chat", "openai-responses", "gemini", "perplexity", "maritaca"],
)
async def test_complete_marca_resposta_cortada(responder_com, provider, modelo, cortada, inteira, kwargs):
    responder_com(cortada)
    r = await provider().complete(modelo, "p", system_prompt="s", **kwargs)
    assert r.truncado is True
    assert r.text == "Dose: 5 mg/kg"

    responder_com(inteira)
    assert (await provider().complete(modelo, "p", system_prompt="s", **kwargs)).truncado is False


async def test_openai_responses_incompleta_por_outro_motivo_nao_e_corte_de_tamanho(responder_com):
    """`incomplete` também sai por filtro de conteúdo. O aviso fala de tamanho."""
    responder_com(_responses("incomplete", "content_filter"))
    r = await OpenAIProvider().complete("gpt-5.4-mini", "p", system_prompt="s", web_search=True)
    assert r.truncado is False


async def test_gemini_cortado_antes_do_primeiro_texto_nao_estoura(responder_com):
    """Com o limite gasto no raciocínio, o Gemini devolve o candidato sem `parts`."""
    responder_com({
        "candidates": [{"content": {}, "finishReason": "MAX_TOKENS"}],
        "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 0},
    })
    r = await GeminiProvider().complete("gemini-2.5-flash", "p", system_prompt="s")
    assert r.truncado is True
    assert r.text == ""


# ── stream ───────────────────────────────────────────────────────────────────

async def _final(provider, modelo, **kwargs):
    tokens = [t async for t in provider().stream(modelo, "p", system_prompt="s", **kwargs)]
    finais = [t for t in tokens if t.done]
    assert len(finais) == 1
    return finais[0]


@pytest.mark.parametrize("motivo", ["max_tokens", "end_turn"])
async def test_stream_anthropic(instalar_cliente, motivo):
    instalar_cliente([
        sse({"type": "message_start", "message": {"usage": {"input_tokens": 10}}}),
        sse({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Dose"}}),
        sse({"type": "message_delta", "delta": {"stop_reason": motivo}, "usage": {"output_tokens": 700}}),
    ])
    final = await _final(AnthropicProvider, "claude-sonnet-5")
    assert final.truncado is (motivo == "max_tokens")


@pytest.mark.parametrize("motivo", ["length", "stop"])
async def test_stream_openai_chat(instalar_cliente, motivo):
    instalar_cliente([
        sse({"choices": [{"delta": {"content": "Dose"}, "finish_reason": None}]}),
        sse({"choices": [{"delta": {}, "finish_reason": motivo}]}),
        sse({"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 700}}),
        "data: [DONE]",
    ])
    final = await _final(OpenAIProvider, "gpt-5.4-mini")
    assert final.truncado is (motivo == "length")
    assert final.tokens_out == 700


async def test_stream_openai_responses_incompleta(instalar_cliente):
    """O evento de fim de uma resposta cortada é `response.incomplete`, e não
    `response.completed`: o código só lia o segundo e perdia até a contagem."""
    instalar_cliente([
        sse({"type": "response.output_text.delta", "delta": "Dose"}),
        sse({
            "type": "response.incomplete",
            "response": {
                "status": "incomplete",
                "incomplete_details": {"reason": "max_output_tokens"},
                "usage": {"input_tokens": 10, "output_tokens": 700},
                "output": [],
            },
        }),
    ])
    final = await _final(OpenAIProvider, "gpt-5.4-mini", web_search=True)
    assert final.truncado is True
    assert final.tokens_out == 700


@pytest.mark.parametrize("motivo", ["MAX_TOKENS", "STOP"])
async def test_stream_gemini(instalar_cliente, motivo):
    instalar_cliente([
        sse({"candidates": [{"content": {"parts": [{"text": "Dose"}]}}]}),
        sse({
            "candidates": [{"content": {"parts": [{"text": " 5"}]}, "finishReason": motivo}],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 700},
        }),
    ])
    final = await _final(GeminiProvider, "gemini-2.5-flash")
    assert final.truncado is (motivo == "MAX_TOKENS")


@pytest.mark.parametrize("motivo", ["length", "stop"])
async def test_stream_perplexity(instalar_cliente, motivo):
    instalar_cliente([
        sse({"choices": [{"delta": {"content": "Dose"}, "finish_reason": None}]}),
        sse({
            "choices": [{"delta": {}, "finish_reason": motivo}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 700},
        }),
        "data: [DONE]",
    ])
    final = await _final(PerplexityProvider, "sonar-pro")
    assert final.truncado is (motivo == "length")


async def test_stream_maritaca_herda_do_complete(responder_com):
    """O stream da Maritaca é simulado sobre o `complete`."""
    responder_com(_chat("length"))
    final = await _final(MaritacaProvider, "sabia-4")
    assert final.truncado is True


def test_aviso_e_o_mesmo_em_todo_lugar():
    from app.services import resposta_truncada

    texto = resposta_truncada.com_aviso("Dose: 5", True, modelo="m", onde="teste")
    assert texto.startswith("Dose: 5")
    assert texto.endswith(resposta_truncada.AVISO)
    assert resposta_truncada.com_aviso("Dose: 5", False, modelo="m", onde="teste") == "Dose: 5"
    assert json.dumps(resposta_truncada.AVISO)  # vai em SSE e em JSONB


# ── chamadas que não passam pelos providers ──────────────────────────────────

async def test_limpeza_de_bula_cortada_devolve_o_texto_bruto(responder_com):
    """Bula pela metade é pior que bula sem formatação: a seção que falta pode
    ser a de contraindicações."""
    from app.services.integracoes import pharmadb_service

    responder_com(_anthropic("max_tokens") | {"content": [{"type": "text", "text": "Indicações: ..."}]})
    secoes = {"Indicações": "Hipertensão.", "Contraindicações": "Gestação."}

    texto = await pharmadb_service._limpar_secoes_bula("Losartana", secoes)

    assert "### Contraindicações\nGestação." in texto


async def test_limpeza_de_bula_inteira_usa_o_texto_do_modelo(responder_com):
    from app.services.integracoes import pharmadb_service

    responder_com(_anthropic("end_turn") | {"content": [{"type": "text", "text": "Bula limpa"}]})
    assert await pharmadb_service._limpar_secoes_bula("Losartana", {"A": "b"}) == "Bula limpa"


async def test_descricao_de_imagem_cortada_avisa(responder_com):
    from app.services import file_extractor_service

    responder_com(_anthropic("max_tokens") | {"content": [{"type": "text", "text": "Hb 12,1; Ht"}]})

    r = await file_extractor_service.extract_image(b"\x89PNG", "image/png")

    assert r["description"].startswith("Hb 12,1; Ht")
    assert r["description"].endswith(file_extractor_service.AVISO_DESCRICAO_CORTADA)


# ── motivo de parada cru (C35, item 5) ───────────────────────────────────────
#
# `truncado` responde "cortou por tamanho?". A avaliação precisa também de
# "recusou?" e "filtro de conteúdo?", que o `truncado` trata como fim normal.

@pytest.mark.parametrize(
    ("provider", "modelo", "resposta", "kwargs", "esperado"),
    [
        (AnthropicProvider, "claude-sonnet-5", _anthropic("refusal"), {}, "refusal"),
        (OpenAIProvider, "gpt-5.4-mini", _chat("content_filter"), {}, "content_filter"),
        (OpenAIProvider, "gpt-5.4-mini", _responses("incomplete", "content_filter"),
         {"web_search": True}, "content_filter"),
        (OpenAIProvider, "gpt-5.4-mini", _responses("completed"), {"web_search": True}, "completed"),
        (GeminiProvider, "gemini-2.5-flash", _gemini("SAFETY"), {}, "SAFETY"),
        (PerplexityProvider, "sonar-pro", _chat("stop"), {}, "stop"),
        (MaritacaProvider, "sabia-4", _chat("length"), {}, "length"),
    ],
    ids=["anthropic", "openai-chat", "openai-responses-filtro", "openai-responses-ok",
         "gemini", "perplexity", "maritaca"],
)
async def test_complete_guarda_o_motivo_de_parada(responder_com, provider, modelo, resposta, kwargs, esperado):
    responder_com(resposta)
    r = await provider().complete(modelo, "p", system_prompt="s", **kwargs)
    assert r.motivo_parada == esperado


async def test_stream_anthropic_guarda_a_recusa(instalar_cliente):
    instalar_cliente([
        sse({"type": "message_start", "message": {"usage": {"input_tokens": 10}}}),
        sse({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Não"}}),
        sse({"type": "message_delta", "delta": {"stop_reason": "refusal"}, "usage": {"output_tokens": 3}}),
    ])
    final = await _final(AnthropicProvider, "claude-sonnet-5")
    assert (final.truncado, final.motivo_parada) == (False, "refusal")


@pytest.mark.parametrize(("provider", "modelo"), [(OpenAIProvider, "gpt-5.4-mini"), (PerplexityProvider, "sonar-pro")])
async def test_stream_chat_guarda_o_motivo(instalar_cliente, provider, modelo):
    instalar_cliente([
        sse({"choices": [{"delta": {"content": "Dose"}, "finish_reason": None}]}),
        sse({
            "choices": [{"delta": {}, "finish_reason": "content_filter"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 7},
        }),
        "data: [DONE]",
    ])
    final = await _final(provider, modelo)
    assert final.motivo_parada == "content_filter"


async def test_stream_responses_e_gemini_e_maritaca_guardam_o_motivo(instalar_cliente, responder_com):
    instalar_cliente([
        sse({"type": "response.output_text.delta", "delta": "Dose"}),
        sse({"type": "response.completed", "response": {"status": "completed", "usage": {}, "output": []}}),
    ])
    assert (await _final(OpenAIProvider, "gpt-5.4-mini", web_search=True)).motivo_parada == "completed"

    instalar_cliente([
        sse({"candidates": [{"content": {"parts": [{"text": "x"}]}, "finishReason": "SAFETY"}],
             "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1}}),
    ])
    assert (await _final(GeminiProvider, "gemini-2.5-flash")).motivo_parada == "SAFETY"

    responder_com(_chat("stop"))
    assert (await _final(MaritacaProvider, "sabia-4")).motivo_parada == "stop"
