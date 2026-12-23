"""
Link de compartilhar do Radar para fora do app (`news_compartilhar`).

No app da Waid o Radar roda numa WebView, sem folha de compartilhar; o botão
abre a peça no navegador do celular, sem a sessão do app. O token assinado é a
autorização dessa página, e precisa ficar estreito: só o card daquela notícia,
por pouco tempo, e nunca servir de login.
"""

from datetime import UTC, datetime, timedelta

import jwt as pyjwt
import pytest

from app.core.config import get_settings
from app.models.news import ArticleStatus
from app.news.services import news_compartilhar
from tests.conftest import auth_headers
from tests.test_news_feed import CARDIO, CORE, _publicado, _tema

asyncio = pytest.mark.asyncio
CARD = {"figura": "so_frase", "titulo_curto": "Curto"}


@asyncio
async def test_link_abre_o_card_sem_sessao(client, db, user):
    tema = await _tema(db, "infecto", [(CARDIO, CORE)])
    art = await _publicado(db, "Oseltamivir", [(tema, 0.9)])
    art.card = CARD
    await db.flush()

    pedido = await client.post(f"/api/v1/news/articles/{art.id}/compartilhar", headers=auth_headers(user))
    token = pedido.json()["token"]
    # Sem cabeçalho de autorização: é o navegador do celular, fora do app.
    resp = await client.get(f"/api/v1/news/compartilhar/{token}")

    assert pedido.status_code == 200
    assert resp.status_code == 200
    corpo = resp.json()
    assert corpo["id"] == art.id
    assert corpo["card"] == CARD
    assert corpo["assunto"] == "Infecto"
    # Só o que vai na imagem: o corpo do post não sai por este link.
    assert "rewritten_body" not in corpo


@asyncio
async def test_pedir_link_exige_sessao_e_noticia_publicada(client, db, user):
    tema = await _tema(db, "infecto", [(CARDIO, CORE)])
    art = await _publicado(db, "Retido", [(tema, 0.9)])

    sem_sessao = await client.post(f"/api/v1/news/articles/{art.id}/compartilhar")
    art.status = ArticleStatus.NEEDS_REVIEW.value
    await db.flush()
    retido = await client.post(f"/api/v1/news/articles/{art.id}/compartilhar", headers=auth_headers(user))

    assert sem_sessao.status_code == 401
    assert retido.status_code == 404


@asyncio
async def test_porta_de_saida_redireciona_para_a_pagina(client, db, user):
    tema = await _tema(db, "infecto", [(CARDIO, CORE)])
    art = await _publicado(db, "Saída", [(tema, 0.9)])
    token = news_compartilhar.emitir(art.id)

    resp = await client.get(f"/api/v1/news/compartilhar/{token}/abrir", follow_redirects=False)
    invalido = await client.get("/api/v1/news/compartilhar/lixo/abrir", follow_redirects=False)

    assert resp.status_code == 302
    assert resp.headers["location"].endswith(f"/compartilhar/{token}")
    assert resp.headers["location"].startswith(get_settings().noticias_url.rstrip("/"))
    assert invalido.status_code == 404


@asyncio
async def test_link_vencido_diz_que_venceu(client, db, user):
    tema = await _tema(db, "infecto", [(CARDIO, CORE)])
    art = await _publicado(db, "Vencido", [(tema, 0.9)])
    s = get_settings()
    vencido = pyjwt.encode(
        {"aid": art.id, "aud": news_compartilhar.AUDIENCIA, "exp": datetime.now(UTC) - timedelta(minutes=1)},
        s.jwt_secret_key, algorithm=s.jwt_algorithm,
    )

    resp = await client.get(f"/api/v1/news/compartilhar/{vencido}")

    assert resp.status_code == 410


@asyncio
async def test_token_de_sessao_nao_abre_o_link(client, db, user):
    tema = await _tema(db, "infecto", [(CARDIO, CORE)])
    await _publicado(db, "Sessão", [(tema, 0.9)])
    sessao = auth_headers(user)["Authorization"].removeprefix("Bearer ")

    resp = await client.get(f"/api/v1/news/compartilhar/{sessao}")

    assert resp.status_code == 404


@asyncio
async def test_link_de_compartilhar_nao_serve_de_login(client, db, user):
    tema = await _tema(db, "infecto", [(CARDIO, CORE)])
    art = await _publicado(db, "Login", [(tema, 0.9)])
    token = news_compartilhar.emitir(art.id)

    resp = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert resp.status_code == 401
