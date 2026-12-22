"""
Erros dos frontends, repassados ao Sentry do backend (C45).

Os apps não carregam SDK de telemetria. Quando uma tela quebra (o
`LimiteDeErro` de `shared/erro/`) ou um erro escapa solto, o app manda o
essencial para cá e este endpoint repassa ao Sentry que já existe. Três razões
para o desvio, em vez de um SDK no navegador:

- O scrubbing é o MESMO do backend desde o primeiro evento: a mensagem e a
  pilha passam pelo DLP aqui, antes de sair, e o evento ainda atravessa o
  `scrub_event`. Um SDK no navegador mandaria direto, com o que estivesse na
  tela, e o scrubbing teria de ser refeito em JavaScript.
- Nenhuma DSN nova para configurar em cada serviço do Railway.
- Nada a mais no bundle dos apps.

Público de propósito: a tela de login também quebra. O teto por IP segura o
abuso, e o formato é fechado (`ErroDoApp`).
"""

import logging
from typing import Literal

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, Field, field_validator

from app.core.limiter import limiter
from app.middleware.dlp import sanitize_prompt_async

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/telemetria", tags=["telemetria"])

AppDoErro = Literal[
    "chat", "calculadoras", "noticias", "dea", "lp-financas", "lp-contabilidade", "lp-parceiros"
]
# `render`: uma tela quebrou (o `LimiteDeErro` pegou). `erro_solto` e
# `promessa_rejeitada`: `window.onerror` e `unhandledrejection`.
TipoDoErro = Literal["render", "erro_solto", "promessa_rejeitada"]


class ErroDoApp(BaseModel):
    app: AppDoErro
    tipo: TipoDoErro
    nome: str = Field(default="Error", max_length=100)
    mensagem: str = Field(default="", max_length=2000)
    pilha: str = Field(default="", max_length=8000)
    # Só o caminho: query string e fragmento já carregaram `?email=`.
    rota: str = Field(default="/", max_length=500, pattern=r"^/")
    versao: str | None = Field(default=None, max_length=64)

    @field_validator("rota")
    @classmethod
    def _so_o_caminho(cls, valor: str) -> str:
        return valor.split("?", 1)[0].split("#", 1)[0]


def _enviar_ao_sentry(
    *, app: str, tipo: str, titulo: str, pilha: str, rota: str, versao: str | None
) -> None:
    """No-op quando o Sentry não foi iniciado (sem DSN: dev e CI)."""
    import sentry_sdk

    with sentry_sdk.new_scope() as escopo:
        escopo.set_tag("origem", "frontend")
        escopo.set_tag("app_frontend", app)
        escopo.set_tag("tipo_erro", tipo)
        escopo.set_tag("rota", rota)
        if versao:
            escopo.set_tag("versao_frontend", versao)
        escopo.set_extra("pilha", pilha)
        # Agrupa por app e mensagem: sem isto, o Sentry agruparia tudo pelo
        # ponto do backend que chamou `capture_message`, o mesmo para todos.
        escopo.fingerprint = ["erro-do-app", app, titulo[:200]]
        sentry_sdk.capture_message(titulo, level="error")


@router.post("/erro-do-app", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("20/minute")
async def relatar_erro_do_app(request: Request, erro: ErroDoApp) -> Response:
    titulo = (await sanitize_prompt_async(f"{erro.nome}: {erro.mensagem}")).sanitized_text
    pilha = (await sanitize_prompt_async(erro.pilha)).sanitized_text if erro.pilha else ""

    logger.warning("Erro no app %s (%s) em %s: %s", erro.app, erro.tipo, erro.rota, titulo)
    _enviar_ao_sentry(
        app=erro.app,
        tipo=erro.tipo,
        titulo=titulo,
        pilha=pilha,
        rota=erro.rota,
        versao=erro.versao,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
