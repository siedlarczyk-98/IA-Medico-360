"""Datas do schema `news` NOT NULL, como os models já declaram.

C43 do docs/plano-correcoes-2.md. Com o `include_schemas` no `env.py`, o
`alembic check` passou a comparar o schema `news`, e acusou 9 colunas de data
que os models declaram NOT NULL e a migration 004 criou sem a restrição.

Em produção as tabelas do `news` vieram do serviço de notícias antigo, antes do
monorepo, e a 004 só as cria quando não existem: lá a restrição provavelmente
já existe, e `SET NOT NULL` numa coluna que já é NOT NULL não faz nada. O que
esta migration corrige de certo é o banco novo (CI, homologação, recuperação).
Todas as colunas têm `default` na aplicação; um nulo só existiria por INSERT
manual. Se existir, o ALTER falha, a transação volta inteira e nada muda.

ORDEM DE SUBIDA: rodar em produção ANTES do merge. O `/health/ready` (C4)
responde 503 enquanto o banco não está no head, e o deploy não sobe.

Revision ID: 024_news_datas_not_null
Revises: 023_custos_ia
Create Date: 2026-12-22 00:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "024_news_datas_not_null"
down_revision: str | None = "023_custos_ia"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "news"

COLUNAS = (
    ("article_topics", "created_at"),
    ("articles", "created_at"),
    ("articles", "updated_at"),
    ("digest_sends", "enviado_em"),
    ("favorites", "created_at"),
    ("topic_feedback", "created_at"),
    ("topics", "created_at"),
    ("user_keywords", "created_at"),
    ("user_topics", "created_at"),
)


def upgrade() -> None:
    for tabela, coluna in COLUNAS:
        op.execute(f"ALTER TABLE {SCHEMA}.{tabela} ALTER COLUMN {coluna} SET NOT NULL")


def downgrade() -> None:
    # Volta ao estado que a 004 deixa num banco novo. Em produção, se a
    # restrição já vinha do serviço antigo, o downgrade a remove: é o
    # contrato do downgrade, não um estado a que se queira voltar.
    for tabela, coluna in COLUNAS:
        op.execute(f"ALTER TABLE {SCHEMA}.{tabela} ALTER COLUMN {coluna} DROP NOT NULL")
