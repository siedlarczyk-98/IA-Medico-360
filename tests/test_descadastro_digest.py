"""
Parar de receber o digest com um link do próprio e-mail, sem login.

O Radar só existe dentro da Waid. Mandar o médico entrar na área de membros,
abrir o Radar e achar a preferência para parar de receber um e-mail é o tipo de
caminho que vira marcação de spam. O link do e-mail carrega um token assinado
com o segredo do servidor, e o token é a autorização: não há cookie envolvido.

Duas portas, uma regra:
  - o médico clica no link: o GET só mostra a página com o botão, e é o POST do
    botão que desliga. Antivírus de e-mail corporativo abre os links da
    mensagem antes do médico, e um GET que desligasse descadastraria gente que
    nunca pediu;
  - o botão "cancelar inscrição" do Gmail e da Apple (RFC 8058) faz o POST
    direto, a partir dos cabeçalhos `List-Unsubscribe`.
"""

import uuid
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models.models import UserPreference
from app.news.services import news_descadastro
from app.services import email_service

AGENDA = {"frequencia": "semanal", "dia_semana": 2, "faixa": "noite"}


async def _assinante(db, user, **news):
    db.add(UserPreference(
        user_id=user.id,
        notification_prefs={"news": {"email": True, "agenda": AGENDA, **news}},
        ui_settings={},
    ))
    await db.flush()


async def _news(db, user) -> dict:
    prefs = await db.scalar(
        select(UserPreference)
        .where(UserPreference.user_id == user.id)
        .execution_options(populate_existing=True)
    )
    return (prefs.notification_prefs or {}).get("news", {})


def _caminho(user_id, token=None) -> str:
    """O caminho com a query que o link do e-mail leva."""
    link = news_descadastro.link(user_id)
    partes = urlsplit(link)
    if token is None:
        return f"{partes.path}?{partes.query}"
    return f"{partes.path}?u={user_id}&t={token}"


# ── o token ──────────────────────────────────────────────────────────────────

def test_o_token_vale_so_para_o_seu_usuario():
    um, outro = uuid.uuid4(), uuid.uuid4()
    assert news_descadastro.confere(str(um), news_descadastro.token(um))
    assert not news_descadastro.confere(str(outro), news_descadastro.token(um))
    assert not news_descadastro.confere(str(um), "0" * 64)
    assert not news_descadastro.confere("nao-e-uuid", news_descadastro.token(um))


def test_o_link_aponta_para_a_api_publica(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "api_url", "https://api.exemplo.app/")
    uid = uuid.uuid4()

    link = news_descadastro.link(uid)

    assert link.startswith("https://api.exemplo.app/api/v1/news/digest/sair?")
    q = parse_qs(urlsplit(link).query)
    assert q["u"] == [str(uid)]
    assert news_descadastro.confere(q["u"][0], q["t"][0])


# ── a rota ───────────────────────────────────────────────────────────────────

async def test_abrir_o_link_nao_desliga_nada(client, db, user):
    """O GET é o que o antivírus do e-mail faz sozinho. Só mostra o botão."""
    await _assinante(db, user)

    r = await client.get(_caminho(user.id))

    assert r.status_code == 200
    assert 'method="post"' in r.text
    assert (await _news(db, user))["email"] is True


async def test_o_botao_desliga_e_mantem_a_agenda(client, db, user):
    """Desligar não pode apagar a agenda: quem religar volta para a que escolheu."""
    await _assinante(db, user)

    r = await client.post(_caminho(user.id))

    assert r.status_code == 200
    assert "não vai mais receber" in r.text
    news = await _news(db, user)
    assert news["email"] is False
    assert news["agenda"] == AGENDA


async def test_o_botao_da_propria_pagina_passa_pela_guarda_de_origem(
    client, db, user, monkeypatch
):
    """A página é servida pela API, e o POST do botão chega com o `Origin` da
    própria API. A guarda anti-CSRF do `/api/v1` só aceitava as origens dos
    apps, e o botão daria 403."""
    monkeypatch.setattr(get_settings(), "api_url", "https://api.exemplo.app")
    await _assinante(db, user)

    r = await client.post(_caminho(user.id), headers={"Origin": "https://api.exemplo.app"})

    assert r.status_code == 200
    assert (await _news(db, user))["email"] is False


async def test_um_clique_do_cliente_de_email(client, db, user):
    """RFC 8058: o Gmail manda `List-Unsubscribe=One-Click` no corpo, sem Origin."""
    await _assinante(db, user)

    r = await client.post(
        _caminho(user.id),
        content="List-Unsubscribe=One-Click",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert r.status_code == 200
    assert (await _news(db, user))["email"] is False


@pytest.mark.parametrize("metodo", ["get", "post"])
async def test_token_errado_nao_mexe_em_nada(client, db, user, metodo):
    await _assinante(db, user)

    r = await getattr(client, metodo)(_caminho(user.id, token="0" * 64))

    assert r.status_code == 400
    assert (await _news(db, user))["email"] is True


async def test_quem_ja_saiu_ve_que_ja_saiu(client, db, user):
    await _assinante(db, user, email=False)

    r = await client.get(_caminho(user.id))

    assert r.status_code == 200
    assert "já não recebe" in r.text
    assert 'method="post"' not in r.text


async def test_usuario_sem_preferencia_nao_quebra(client, user):
    """Conta apagada ou que nunca gravou preferência: não há o que desligar."""
    r = await client.post(_caminho(user.id))
    assert r.status_code == 200


# ── o e-mail ─────────────────────────────────────────────────────────────────

def _artigo():
    return SimpleNamespace(
        id=153, rewritten_title="Um destaque", original_title="Um destaque", journal_slug="lancet",
    )


async def test_o_digest_leva_o_link_e_os_cabecalhos(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "sendgrid_api_key", "SG.teste")
    monkeypatch.setattr(s, "api_url", "https://api.exemplo.app")
    enviados = []

    async def _enviar(*args, **kwargs):
        enviados.append((args, kwargs))

    monkeypatch.setattr(email_service, "_enviar", _enviar)
    uid = uuid.uuid4()

    await email_service.send_news_digest("a@b.c", "R", [(_artigo(), None)], user_id=uid)

    (_, _, texto, html), kwargs = enviados[0]
    sair = news_descadastro.link(uid)
    assert f'href="{sair}"' in html.replace("&amp;", "&")
    assert sair in texto
    assert kwargs["cabecalhos"] == {
        "List-Unsubscribe": f"<{sair}>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }
