"""
`/api/v1/news/digest/sair`: parar de receber o digest pelo link do e-mail.

Sem login: o token assinado na query é a autorização (ver
`app/news/services/news_descadastro.py`).

A GUARDA DE ORIGEM DO `/api/v1` VALE AQUI TAMBÉM
A página de confirmação é servida por esta própria rota, então o POST do botão
chega com o `Origin` da API. Por isso `origens_confiaveis()` inclui a
`api_publica`. O POST do Gmail e da Apple chega sem `Origin` e passa.

GET NÃO DESLIGA
Antivírus de e-mail corporativo abre os links da mensagem antes do médico. Um
GET que desligasse descadastraria quem nunca pediu. O GET mostra o botão; o
POST desliga. O botão "cancelar inscrição" do Gmail e da Apple (RFC 8058) faz o
POST direto, a partir dos cabeçalhos `List-Unsubscribe` do digest.
"""

import logging
import uuid
from html import escape

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.models.models import UserPreference
from app.news.services import news_descadastro
from app.services import email_templates

logger = logging.getLogger(__name__)

router = APIRouter(prefix=news_descadastro.CAMINHO.removeprefix("/api/v1"), tags=["news"])


def _pagina(titulo: str, corpo: str, status_code: int = 200) -> HTMLResponse:
    t = email_templates
    html = f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{escape(titulo)} · Médico 360</title></head>
<body style="margin:0;background:{t.FUNDO};font-family:{t.FONTE};color:{t.TINTA};">
<main style="max-width:480px;margin:64px auto;padding:32px 28px;background:#ffffff;border-radius:16px;">
<h1 style="margin:0 0 16px;font-size:22px;color:{t.PETROLEO};">{escape(titulo)}</h1>
{corpo}
</main></body></html>"""
    return HTMLResponse(html, status_code=status_code)


def _paragrafo(texto: str) -> str:
    return f'<p style="font-size:15px;line-height:1.6;margin:0 0 16px;">{texto}</p>'


def _volta_no_radar() -> str:
    s = get_settings()
    destino = email_templates.no_radar(
        s.noticias_url.rstrip("/"), s.waid_embed_url.rstrip("/"), "/preferencias"
    )
    return _paragrafo(
        f'Mudou de ideia? Ative de novo no <a href="{escape(destino)}" '
        f'style="color:{email_templates.PETROLEO};">Radar 360</a>.'
    )


def _link_invalido() -> HTMLResponse:
    return _pagina(
        "Link inválido",
        _paragrafo(
            "Este link não está completo. Use o link do e-mail mais recente, "
            "ou desligue os destaques por e-mail no Radar 360."
        ),
        status_code=400,
    )


async def _preferencia(db: AsyncSession, user_id: str) -> UserPreference | None:
    return await db.scalar(
        select(UserPreference).where(UserPreference.user_id == uuid.UUID(user_id))
    )


def _recebe(prefs: UserPreference | None) -> bool:
    return bool(prefs and (prefs.notification_prefs or {}).get("news", {}).get("email"))


@router.get("", response_class=HTMLResponse)
async def confirmar(
    u: str = Query(default=""),
    t: str = Query(default=""),
    db: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    if not news_descadastro.confere(u, t):
        return _link_invalido()

    if not _recebe(await _preferencia(db, u)):
        return _pagina(
            "Tudo certo",
            _paragrafo("Você já não recebe os destaques do Radar 360 por e-mail.")
            + _volta_no_radar(),
        )

    # `action` vazio repete a URL atual, com a query e o token.
    botao = (
        '<form method="post" action="">'
        f'<button type="submit" style="background:{email_templates.PETROLEO};color:#ffffff;'
        'border:0;border-radius:24px;padding:12px 24px;font-size:15px;font-weight:600;'
        'cursor:pointer;">Parar de receber</button></form>'
    )
    return _pagina(
        "Parar de receber os destaques?",
        _paragrafo(
            "Você deixa de receber os destaques do Radar 360 por e-mail. Seus temas "
            "e favoritos continuam lá."
        )
        + botao,
    )


@router.post("", response_class=HTMLResponse)
async def sair(
    u: str = Query(default=""),
    t: str = Query(default=""),
    db: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    if not news_descadastro.confere(u, t):
        return _link_invalido()

    prefs = await _preferencia(db, u)
    if _recebe(prefs):
        atuais = dict(prefs.notification_prefs)
        # Só o `email`: a agenda fica, para quem religar voltar à que escolheu.
        atuais["news"] = {**atuais["news"], "email": False}
        prefs.notification_prefs = atuais
        await db.commit()
        logger.info("Digest desligado pelo link do e-mail: user_id=%s", u)

    return _pagina(
        "Pronto",
        _paragrafo("Você não vai mais receber os destaques do Radar 360 por e-mail.")
        + _volta_no_radar(),
    )
