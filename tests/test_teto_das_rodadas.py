"""
C3 (plano-correcoes-2): nenhuma rodada de agendador fica pendurada para sempre.

Um envio do SendGrid que nunca volta travava o laço de notícias: o processo
seguia líder, respondendo ao health, e nenhum outro assumia. Cada laço agora
abandona a rodada que passa do teto e segue para o ciclo seguinte.
"""

import asyncio
import logging
from datetime import UTC, datetime

import pytest

from app.news.services import news_agendado
from app.services import email_service, expurgo_agendado, membros_waid_service, vigilancia_agendada


@pytest.mark.parametrize(
    "modulo", [expurgo_agendado, vigilancia_agendada, membros_waid_service], ids=lambda m: m.__name__
)
async def test_rodada_pendurada_e_abandonada_e_o_laco_segue(modulo, monkeypatch, caplog):
    chamadas = []

    async def _rodada_que_nunca_volta():
        chamadas.append(1)
        await asyncio.Event().wait()

    monkeypatch.setattr(modulo, "_uma_rodada", _rodada_que_nunca_volta)
    monkeypatch.setattr(modulo, "ATRASO_INICIAL_SEGUNDOS", 0)
    monkeypatch.setattr(modulo, "TETO_RODADA_SEGUNDOS", 0.05)
    monkeypatch.setattr(modulo, "INTERVALO_HORAS", 0.00001)
    if hasattr(modulo, "INTERVALO_APOS_FALHA_HORAS"):
        monkeypatch.setattr(modulo, "INTERVALO_APOS_FALHA_HORAS", 0.00001)

    with caplog.at_level(logging.ERROR):
        tarefa = modulo.iniciar()
        await asyncio.sleep(0.4)
        await modulo.parar(tarefa)

    assert len(chamadas) >= 2, "o laço ficou preso na rodada pendurada"
    assert any("abandonada" in r.getMessage() for r in caplog.records)


async def test_noticias_rodada_pendurada_e_abandonada_sem_avancar_a_hora(monkeypatch, caplog):
    async def _rodada_que_nunca_volta(_hora):
        await asyncio.Event().wait()

    monkeypatch.setattr(news_agendado, "_uma_rodada", _rodada_que_nunca_volta)
    monkeypatch.setattr(news_agendado, "TETO_RODADA_SEGUNDOS", 0.05)
    agora = datetime(2026, 12, 21, 11, 2, tzinfo=UTC)

    with caplog.at_level(logging.ERROR):
        ultima = await asyncio.wait_for(news_agendado.processar_pendentes(None, agora), 2)

    # A hora não conta como servida: é tentada de novo no próximo ciclo.
    assert ultima is None
    assert any("abandonada" in r.getMessage() for r in caplog.records)


async def test_envio_do_sendgrid_leva_timeout(monkeypatch):
    """O `SendGridAPIClient` não aceita timeout no construtor; o cliente HTTP
    por baixo, sim. Confere que ele chega à requisição."""
    import python_http_client.client as http

    timeouts = []

    def _abrir(self, opener, request, timeout=None):
        timeouts.append(timeout or self.timeout)

        class _Resposta:
            def getcode(self):
                return 202

            def read(self):
                return b""

            def info(self):
                return {}

        return _Resposta()

    monkeypatch.setattr(http.Client, "_make_request", _abrir)

    class _Cfg:
        sendgrid_api_key = "SG.teste"
        sendgrid_from_email = "nao-responda@example.com"

    monkeypatch.setattr(email_service, "get_settings", lambda: _Cfg())

    await email_service._enviar("pessoa@example.com", "Assunto", "texto", "<p>html</p>")

    assert timeouts == [email_service.TIMEOUT_SENDGRID_SEGUNDOS]
