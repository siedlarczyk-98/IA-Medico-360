"""
Link de "parar de receber" do digest, que funciona sem login.

O token é um HMAC do id do usuário com o segredo do servidor. Não expira: um
descadastro precisa funcionar no e-mail antigo que a pessoa achou na caixa de
entrada meses depois. Quem tem o link só consegue desligar o digest daquela
pessoa, e o link só chega a quem recebe o e-mail dela.

Trocar o `JWT_SECRET_KEY` invalida os links dos e-mails já enviados. O próximo
digest leva um link novo.
"""

import hashlib
import hmac
import uuid
from urllib.parse import urlencode

from app.core.config import get_settings

# Separa este HMAC dos outros feitos com a mesma chave (o do código de acesso,
# por exemplo): um resumo calculado para um propósito não serve para outro.
_PROPOSITO = "digest-sair"

CAMINHO = "/api/v1/news/digest/sair"


def token(user_id: uuid.UUID | str) -> str:
    chave = get_settings().jwt_secret_key.encode()
    mensagem = f"{_PROPOSITO}:{user_id}".encode()
    return hmac.new(chave, mensagem, hashlib.sha256).hexdigest()


def confere(user_id: str, recebido: str) -> bool:
    try:
        normalizado = uuid.UUID(user_id)
    except ValueError:
        return False
    return hmac.compare_digest(token(normalizado), recebido)


def link(user_id: uuid.UUID | str) -> str:
    query = urlencode({"u": str(user_id), "t": token(user_id)})
    return f"{get_settings().api_publica}{CAMINHO}?{query}"
