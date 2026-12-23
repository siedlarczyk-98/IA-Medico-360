"""
C9 (plano-correcoes-2): o digest não repete artigo.

A janela do diário é de 2 dias, de propósito (cobre uma rodada perdida), e o
`article_ids` de cada envio era gravado mas nunca lido: o artigo de terça saía
na quarta e na quinta.
"""

from datetime import timedelta

import pytest

from app.news.services import news_digest_service
from tests.test_news_digest_periodicidade import MANHA, _medico_pronto, _publicado_em, enviados  # noqa: F401
from tests.test_news_feed import CARDIO, CORE, _escolhe, _tema

pytestmark = pytest.mark.asyncio

AMANHA = MANHA + timedelta(days=1)


async def _cenario(db, user_factory):
    tema = await _tema(db, "cardio", [(CARDIO, CORE)])
    medico = await _medico_pronto(db, user_factory, "radar@example.com")
    await _escolhe(db, medico, [tema])
    return tema


async def test_dois_digests_seguidos_nao_compartilham_artigo(db, user_factory, enviados):  # noqa: F811
    tema = await _cenario(db, user_factory)
    antigo = await _publicado_em(db, "Escore de risco em IC", tema, MANHA - timedelta(hours=2))

    await news_digest_service.enviar_digests(db, agora=MANHA)
    novo = await _publicado_em(db, "Ensaio de SGLT2 em IC", tema, AMANHA - timedelta(hours=2))
    await news_digest_service.enviar_digests(db, agora=AMANHA)

    assert len(enviados) == 2
    primeiro = {a.id for a, _ in enviados[0][1]}
    segundo = {a.id for a, _ in enviados[1][1]}
    assert primeiro == {antigo.id}
    assert segundo == {novo.id}, "o artigo de ontem saiu de novo"


async def test_sem_artigo_novo_o_segundo_dia_fica_em_silencio(db, user_factory, enviados):  # noqa: F811
    tema = await _cenario(db, user_factory)
    await _publicado_em(db, "Escore de risco em IC", tema, MANHA - timedelta(hours=2))

    await news_digest_service.enviar_digests(db, agora=MANHA)
    resumo = await news_digest_service.enviar_digests(db, agora=AMANHA)

    assert len(enviados) == 1
    assert resumo["sem_conteudo"] == 1


async def test_envio_que_falha_nao_queima_os_artigos(db, user_factory, monkeypatch, enviados):  # noqa: F811
    tema = await _cenario(db, user_factory)
    artigo = await _publicado_em(db, "Escore de risco em IC", tema, MANHA - timedelta(hours=2))

    original = news_digest_service.email_service.send_news_digest

    async def _falha(*_, **__):
        raise TimeoutError("SendGrid não respondeu")

    monkeypatch.setattr(news_digest_service.email_service, "send_news_digest", _falha)
    resumo = await news_digest_service.enviar_digests(db, agora=MANHA)
    assert resumo["falhas"] == 1

    monkeypatch.setattr(news_digest_service.email_service, "send_news_digest", original)
    await news_digest_service.enviar_digests(db, agora=AMANHA)

    assert [{a.id for a, _ in artigos} for _, artigos in enviados] == [{artigo.id}]
