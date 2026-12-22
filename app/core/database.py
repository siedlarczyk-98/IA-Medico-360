"""
Médico 360 — Conexão async com PostgreSQL via SQLAlchemy 2.0.
"""

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

settings = get_settings()

engine = create_async_engine(
    settings.database_url,
    echo=settings.app_debug and not settings.is_production,
    # Teto de 40 conexões por processo, mas só 10 ficam abertas paradas (eram 30).
    # Cada conexão ociosa é um processo do Postgres segurando memória, e o
    # movimento normal não passa de poucas simultâneas: o stream solta a conexão
    # antes de chamar o modelo. O pico ainda chega às 40 pelo overflow (C48).
    pool_size=10,
    max_overflow=30,
    # Renova a conexão a cada 30 min, antes de um proxy no caminho derrubá-la por
    # inatividade e o `pre_ping` ter de descobrir isso no meio de uma requisição.
    pool_recycle=1800,
    pool_pre_ping=True,
    # Pool esgotado tem de falhar RÁPIDO. O padrão é esperar 30 s por uma conexão:
    # com o banco saturado, toda requisição autenticada ficava meio minuto
    # pendurada antes de devolver 500, e a fila de espera mantinha o pool
    # saturado mesmo depois de a causa passar. 5 s devolve o erro enquanto o
    # usuário ainda está olhando, e deixa o pool se recuperar.
    pool_timeout=5,
    connect_args={
        "server_settings": {
            # Rede de segurança, não ajuste fino: nenhuma transação deveria ficar
            # parada — o stream solta a conexão antes de chamar o modelo (ver
            # `orquestrador_stream_service`). Se um caminho novo voltar a prender
            # conexão ociosa, o Postgres a derruba em 3 min em vez de deixá-la
            # segurando bloqueio indefinidamente. Folgado porque o `/query` esperava o
            # modelo dentro da transação; a rota saiu no C32 e dá para apertar depois
            # de medir (`docs/pendencias.md`).
            "idle_in_transaction_session_timeout": "180000",
        },
    },
)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    # Evita o lazy-load pós-commit (MissingGreenlet em async). Em troca, use
    # `await db.refresh(obj)` quando o valor pós-commit importar.
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncSession:
    """Dependency injection para rotas FastAPI."""
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
