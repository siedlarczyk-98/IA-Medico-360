"""
O Phoenix exporta spans em LOTE, fora do event loop.

`register()` sem `batch=True` instala o SimpleSpanProcessor, que exporta cada
span de forma síncrona dentro do `on_end`, com cliente HTTP bloqueante. A API
roda num único event loop: cada resposta congelava todas as outras por um round
trip, e um Phoenix lento congelava tudo. Confirmado ativo em produção em
2026-09-21 (`PHOENIX_API_KEY` definida).

Os testes de argumento espionam a chamada: o que importa ali é o que a aplicação
passa. O último usa o `register()` de verdade, porque o que ele guarda é a
compatibilidade entre as versões instaladas — montar o provider não sai para a
rede enquanto nenhum span é criado.
"""

import sys
import types

import pytest
from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.core import telemetry


class _ProviderFalso:
    def get_tracer(self, _nome):
        return object()


def _instala_register_espiao(monkeypatch) -> list[dict]:
    chamadas: list[dict] = []

    def register(**kwargs):
        chamadas.append(kwargs)
        return _ProviderFalso()

    modulo = types.ModuleType("phoenix.otel")
    modulo.register = register
    monkeypatch.setitem(sys.modules, "phoenix.otel", modulo)
    return chamadas


def test_register_e_chamado_com_batch(monkeypatch):
    chamadas = _instala_register_espiao(monkeypatch)
    monkeypatch.setattr(telemetry, "_tracer", None)

    telemetry.setup_phoenix("chave-de-teste", "projeto-teste", "https://phoenix.invalid")

    assert len(chamadas) == 1
    assert chamadas[0].get("batch") is True, (
        "register() precisa receber batch=True — sem isso cada span é exportado "
        "de forma síncrona no event loop e congela as demais respostas."
    )


def test_register_recebe_endereco_protocolo_e_chave_explicitos(monkeypatch):
    """Sem protocolo explícito, o `register()` manda um domínio qualquer para
    gRPC na porta 4317 — só o `app.phoenix.arize.com` tem tratamento especial.
    Na instância própria do Railway essa porta não existe, e os spans sumiriam
    sem erro na inicialização."""
    chamadas = _instala_register_espiao(monkeypatch)
    monkeypatch.setattr(telemetry, "_tracer", None)

    telemetry.setup_phoenix(" chave-de-teste ", "projeto-teste", "https://phoenix.invalid/")

    assert chamadas[0]["endpoint"] == "https://phoenix.invalid/v1/traces"
    assert chamadas[0]["protocol"] == "http/protobuf"
    assert chamadas[0]["api_key"] == "chave-de-teste"
    assert chamadas[0]["project_name"] == "projeto-teste"


@pytest.mark.parametrize(
    ("informado", "esperado"),
    [
        ("https://phoenix.exemplo.com", "https://phoenix.exemplo.com/v1/traces"),
        ("https://phoenix.exemplo.com/", "https://phoenix.exemplo.com/v1/traces"),
        ("  https://phoenix.exemplo.com  ", "https://phoenix.exemplo.com/v1/traces"),
        ("https://phoenix.exemplo.com/v1/traces", "https://phoenix.exemplo.com/v1/traces"),
        # Phoenix Cloud: o sufixo vem depois do espaço, como o próprio pacote faz.
        ("https://app.phoenix.arize.com/s/espaco", "https://app.phoenix.arize.com/s/espaco/v1/traces"),
    ],
)
def test_traces_endpoint(informado, esperado):
    assert telemetry.traces_endpoint(informado) == esperado


def test_chave_sem_endereco_alarma_em_vez_de_adivinhar(monkeypatch):
    chamadas = _instala_register_espiao(monkeypatch)
    monkeypatch.setattr(telemetry, "_tracer", None)

    alarmes: list[dict] = []
    from app.core import alarme

    monkeypatch.setattr(alarme, "alarmar", lambda **kw: alarmes.append(kw) or True)

    telemetry.setup_phoenix("chave-de-teste", "projeto-teste", "  ")

    assert chamadas == []
    assert telemetry.get_tracer() is None
    assert [a["tag"] for a in alarmes] == ["phoenix_desligado"]
    assert "PHOENIX_ENDPOINT" in alarmes[0]["contexto"]["erro"]


# ── Mascaramento (OPENINFERENCE_HIDE_*) ───────────────────────────────────────

def _instala_register_com_spans_em_memoria(monkeypatch) -> InMemorySpanExporter:
    """`register()` falso que devolve um provider OTel de verdade, gravando em
    memória: o que se mede é o atributo que chega ao exportador, depois de
    passar pelo tracer que `setup_phoenix` monta."""
    exportador = InMemorySpanExporter()
    provider = SDKTracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exportador))

    modulo = types.ModuleType("phoenix.otel")
    modulo.register = lambda **_kwargs: provider
    monkeypatch.setitem(sys.modules, "phoenix.otel", modulo)
    monkeypatch.setattr(telemetry, "_tracer", None)
    return exportador


async def _uma_chamada_de_llm() -> None:
    async with telemetry.async_llm_span("anthropic", "modelo-teste", "pergunta clínica") as span:
        telemetry._set_llm_output(span, "resposta clínica", 10, 20)


async def test_hide_inputs_mascara_a_entrada_dos_spans_manuais(monkeypatch):
    """As variáveis OPENINFERENCE_HIDE_* só valem dentro do OITracer. Os spans
    daqui são escritos à mão, sem auto-instrumentor: sem o OITracer montado em
    `setup_phoenix`, ligar a variável no painel não esconderia nada."""
    exportador = _instala_register_com_spans_em_memoria(monkeypatch)
    monkeypatch.setenv("OPENINFERENCE_HIDE_INPUTS", "true")
    monkeypatch.delenv("OPENINFERENCE_HIDE_OUTPUTS", raising=False)

    telemetry.setup_phoenix("chave-de-teste", "projeto-teste", "https://phoenix.invalid")
    await _uma_chamada_de_llm()

    (span,) = exportador.get_finished_spans()
    assert span.attributes["input.value"] == "__REDACTED__"
    assert span.attributes["output.value"] == "resposta clínica"
    # O que não é conteúdo continua lá: sem isso o trace perde a utilidade.
    assert span.attributes["openinference.span.kind"] == "LLM"
    assert span.attributes["llm.model_name"] == "modelo-teste"
    assert span.attributes["llm.token_count.total"] == 30


async def test_sem_as_variaveis_nada_e_mascarado(monkeypatch):
    exportador = _instala_register_com_spans_em_memoria(monkeypatch)
    monkeypatch.delenv("OPENINFERENCE_HIDE_INPUTS", raising=False)
    monkeypatch.delenv("OPENINFERENCE_HIDE_OUTPUTS", raising=False)

    telemetry.setup_phoenix("chave-de-teste", "projeto-teste", "https://phoenix.invalid")
    await _uma_chamada_de_llm()

    (span,) = exportador.get_finished_spans()
    assert span.attributes["input.value"] == "pergunta clínica"
    assert span.attributes["output.value"] == "resposta clínica"


async def test_span_pai_e_custo_continuam_funcionando_com_o_oitracer(monkeypatch):
    """`set_llm_cost` acha o span pelo contexto (`trace.get_current_span`).
    Com o OITracer, o que está no contexto é o invólucro dele — o teste garante
    que o custo ainda chega ao span exportado."""
    exportador = _instala_register_com_spans_em_memoria(monkeypatch)

    telemetry.setup_phoenix("chave-de-teste", "projeto-teste", "https://phoenix.invalid")
    async with telemetry.interaction_span("CLINICO"):
        telemetry.set_llm_cost(telemetry.get_current_span(), cost_usd=0.0123)

    (span,) = exportador.get_finished_spans()
    assert span.attributes["openinference.span.kind"] == "CHAIN"
    assert span.attributes["llm.cost.total"] == pytest.approx(0.0123)


def test_sem_chave_nao_registra_nada(monkeypatch):
    chamadas = _instala_register_espiao(monkeypatch)
    monkeypatch.setattr(telemetry, "_tracer", None)

    telemetry.setup_phoenix("", "projeto-teste", "https://phoenix.invalid")

    assert chamadas == []
    assert telemetry.get_tracer() is None


def test_falha_no_register_alarma_e_nao_derruba_o_boot(monkeypatch):
    """Em 25/09/2026 o Phoenix foi achado desligado em produção: o `register()`
    levantava AttributeError (OpenTelemetry 1.45 incompatível), o erro virava uma
    linha de aviso no meio do boot, e a API subia sem telemetria sem ninguém saber."""
    _instala_register_espiao(monkeypatch)

    def register_quebrado(**_kwargs):
        raise AttributeError("'HTTPSpanExporter' object has no attribute '_headers'")

    sys.modules["phoenix.otel"].register = register_quebrado
    monkeypatch.setattr(telemetry, "_tracer", None)

    alarmes: list[dict] = []
    from app.core import alarme

    monkeypatch.setattr(alarme, "alarmar", lambda **kw: alarmes.append(kw) or True)

    telemetry.setup_phoenix("chave-de-teste", "projeto-teste", "https://phoenix.invalid")

    assert telemetry.get_tracer() is None
    assert [a["tag"] for a in alarmes] == ["phoenix_desligado"]
    assert "_headers" in alarmes[0]["contexto"]["erro"]


def test_o_register_real_funciona_com_as_versoes_instaladas(monkeypatch, capsys):
    """Sem espião: o `register()` do phoenix-otel contra o OpenTelemetry que o
    `requirements.txt` instala. É este teste que pega, no CI e antes do deploy,
    uma versão do OpenTelemetry que o phoenix-otel não suporta — foi o que
    desligou o Phoenix em produção em 25/09/2026.

    Não sai para a rede: montar o exportador não conecta, e nenhum span é criado.

    Duas condições, medidas: sem elas o teste passa com a versão quebrada.
    - SEM `verbose=False`: o atributo que sumiu na 1.45 só é lido quando o
      `register()` imprime o banner de configuração — o padrão, e é como
      `setup_phoenix` chama.
    - Exportador HTTP: é nele que mora o atributo. `setup_phoenix` força o HTTP
      com endereço e protocolo explícitos, e o teste chama do mesmo jeito.

    O banner também é a prova que a etapa 4 do plano pede no log de produção:
    "Transport: HTTP + protobuf". Se uma versão nova do pacote mudar a escolha
    do transporte, este teste falha antes do deploy.
    """
    from phoenix.otel import register

    monkeypatch.delenv("PHOENIX_COLLECTOR_ENDPOINT", raising=False)

    provider = register(
        endpoint=telemetry.traces_endpoint("https://phoenix.invalid"),
        protocol="http/protobuf",
        api_key="chave-de-teste",
        project_name="projeto-teste",
        batch=True,
        set_global_tracer_provider=False,
    )
    try:
        assert provider.get_tracer("teste") is not None
    finally:
        provider.shutdown()

    banner = capsys.readouterr().out
    assert "Transport: HTTP + protobuf" in banner
    assert "https://phoenix.invalid/v1/traces" in banner
