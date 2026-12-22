"""Alembic env.py — async migrations para Médico 360."""

import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from app.core.config import get_settings
from app.core.database import Base

# Importar todos os models para que Alembic os detecte.
# Precisa ser o PACOTE, não `app.models.models`: as tabelas de calculadora vivem
# em `app.models.calculators` (schema `calculators`) e ficavam invisíveis ao
# autogenerate, que geraria migrations incompletas sem avisar.
from app.models import *  # noqa: F401, F403

config = context.config
settings = get_settings()

# Substituir a URL do alembic.ini pela variável de ambiente
config.set_main_option("sqlalchemy.url", settings.database_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# Schemas que os models declaram (None = o padrão, `public`). Com
# `include_schemas`, o autogenerate e o `alembic check` passam a ver
# news/landing_pages/calculators/dea/... — antes tudo isso aparecia como
# "tabela nova" a cada check. Schema que nenhum model declara (o `gerencial`,
# só de views para o Metabase) fica de fora: não é o ORM que o descreve.
_SCHEMAS_DOS_MODELS = {tabela.schema for tabela in target_metadata.tables.values()}


def _incluir_nome(nome, tipo, _pais) -> bool:
    if tipo == "schema":
        return nome in _SCHEMAS_DOS_MODELS
    return True


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection):
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_schemas=True,
        include_name=_incluir_nome,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
