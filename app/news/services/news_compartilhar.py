"""
Link de compartilhar do Radar 360 para fora do app.

No app da Waid o Radar roda numa WebView, que não tem a folha de compartilhar
do celular: o botão não chegava ao Instagram, ao WhatsApp nem ao LinkedIn. O
caminho é abrir a peça no navegador interno do app (Safari View Controller /
Chrome Custom Tabs), onde a folha existe. Lá não há sessão, então a página
recebe um token assinado que dá acesso SÓ ao card daquela notícia, por pouco
tempo.

O token não serve de login: não tem `sub` e carrega `aud` próprio — o
`get_current_user` exige o `sub`, e o PyJWT recusa `aud` quando quem decodifica
não declara audiência.
"""

from datetime import timedelta

import jwt as pyjwt
from fastapi import HTTPException, status

from app.core.config import get_settings
from app.models.models import utcnow

AUDIENCIA = "radar-compartilhar"
VALIDADE = timedelta(hours=24)


def emitir(article_id: int) -> str:
    settings = get_settings()
    payload = {"aid": article_id, "aud": AUDIENCIA, "exp": utcnow() + VALIDADE}
    return pyjwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def ler(token: str) -> int:
    """O id do artigo. 410 para link vencido, 404 para qualquer outro problema."""
    settings = get_settings()
    try:
        payload = pyjwt.decode(
            token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm], audience=AUDIENCIA
        )
    except pyjwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_410_GONE, "Este link de compartilhar venceu. Gere outro no Radar.")
    except pyjwt.PyJWTError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link de compartilhar inválido")
    aid = payload.get("aid")
    if not isinstance(aid, int):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link de compartilhar inválido")
    return aid
