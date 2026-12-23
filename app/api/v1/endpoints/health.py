"""
Health checks.

Dois endpoints com propósitos distintos — a diferença importa para o
orquestrador da plataforma:

  /health       liveness  — o processo está de pé? Nunca toca dependência.
                            Falhar aqui significa "reinicie o container".
  /health/ready readiness — dá para atender requisição? Verifica Postgres,
                            Redis e se o banco já tem as migrations que este
                            código espera. Falhar aqui significa "pare de
                            mandar tráfego", não "reinicie".

Antes existia só o primeiro, respondendo "healthy" com o banco fora do ar.

A revisão do banco entrou porque código à frente da migration dá 500 em toda
rota autenticada com o health verde. Banco ATRÁS do head da imagem é 503; banco
à frente passa, porque a regra é migration antes do código (ver
docs/ARQUITETURA_TECNICA.md §12.3) e o código antigo convive com ela no deploy.
"""

import asyncio
import functools
import logging
from pathlib import Path

from fastapi import APIRouter, Response, status
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from app.core.config import get_settings
from app.core.database import async_session_factory

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Health"])

# Curto de propósito: o health check não pode ficar pendurado atrás da mesma
# indisponibilidade que deveria estar reportando.
_TIMEOUT_SEGUNDOS = 3.0


_RAIZ_DO_PROJETO = Path(__file__).resolve().parents[4]


class SchemaDesatualizado(Exception):
    """O banco está numa revisão anterior ao head das migrations da imagem."""


@router.get("/health")
async def liveness():
    """O processo responde. Não consulta dependência — ver docstring do módulo.

    `commit` diz qual versão está no ar (o Railway injeta o SHA no ambiente).
    """
    return {
        "status": "healthy",
        "service": "medico360",
        "commit": get_settings().railway_git_commit_sha or None,
    }


@functools.cache
def _revisoes_da_imagem() -> tuple[str, frozenset[str]]:
    """Head das migrations embarcadas nesta imagem e todas as revisões conhecidas."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(_RAIZ_DO_PROJETO / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ_DO_PROJETO / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    return script.get_current_head(), frozenset(r.revision for r in script.walk_revisions())


async def _versao_do_banco() -> str | None:
    """`None` quando a tabela do Alembic não existe: nenhuma migration rodou."""
    async with async_session_factory() as sessao:
        try:
            return (await sessao.execute(text("SELECT version_num FROM alembic_version"))).scalar()
        except ProgrammingError:
            return None


def estado_do_schema(versao_do_banco: str | None, head: str, conhecidas: frozenset[str]) -> str:
    """em_dia | a_frente | desatualizado.

    Revisão que a imagem não conhece é migration mais nova que o código: passa.
    Revisão conhecida e diferente do head é banco atrasado: não passa.
    """
    if versao_do_banco == head:
        return "em_dia"
    if versao_do_banco is not None and versao_do_banco not in conhecidas:
        return "a_frente"
    return "desatualizado"


async def _checa_schema() -> None:
    try:
        head, conhecidas = _revisoes_da_imagem()
    except Exception as e:  # noqa: BLE001
        # Sem os arquivos de migration não dá para comparar; travar o readiness
        # por isso tiraria o serviço do ar por um problema de empacotamento.
        logger.warning("Não consegui ler o head das migrations: %s", e)
        return
    estado = estado_do_schema(await _versao_do_banco(), head, conhecidas)
    if estado == "desatualizado":
        raise SchemaDesatualizado(estado)


async def _checa_postgres() -> None:
    async with async_session_factory() as sessao:
        await sessao.execute(text("SELECT 1"))


async def _checa_redis() -> None:
    from app.services.cache_service import _get_redis

    await _get_redis().ping()


async def _resultado(nome: str, verificacao) -> tuple[str, bool, str | None]:
    try:
        await asyncio.wait_for(verificacao(), timeout=_TIMEOUT_SEGUNDOS)
        return nome, True, None
    except TimeoutError:
        return nome, False, "timeout"
    except SchemaDesatualizado:
        logger.error("Banco atrás das migrations desta imagem: rode `alembic upgrade head`")
        return nome, False, "desatualizado"
    except Exception as e:
        # A mensagem vai para o log, não para a resposta: string de conexão e
        # topologia interna não podem vazar num endpoint público.
        logger.warning("Health check de %s falhou: %s", nome, e)
        return nome, False, type(e).__name__


@router.get("/health/ready")
async def readiness(response: Response):
    """503 se qualquer dependência essencial estiver indisponível."""
    checagens = await asyncio.gather(
        _resultado("postgres", _checa_postgres),
        _resultado("redis", _checa_redis),
        _resultado("schema", _checa_schema),
    )

    dependencias = {nome: {"ok": ok, "erro": erro} for nome, ok, erro in checagens}
    tudo_ok = all(ok for _, ok, _ in checagens)

    if not tudo_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": "ready" if tudo_ok else "degraded",
        "dependencies": dependencias,
    }
