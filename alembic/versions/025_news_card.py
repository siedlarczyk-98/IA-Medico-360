"""Coluna `card` em `news.articles`: os campos do card do Radar 360.

O redesenho do Radar 360 (stories do dia) mostra cada notícia como um card com
desenho (anel, redução relativa, dois grupos, melhora e piora ou só a frase),
título curto, achado curto e os tópicos Resultado, Em quem e Ressalva. Esses
campos saem do redator, passam pelo revisor e ficam guardados aqui. JSONB e
anulável: artigo sem card continua aparecendo, com o título no lugar.

ORDEM DE SUBIDA: rodar em produção ANTES do merge. O `/health/ready` (C4)
responde 503 enquanto o banco não está no head, e o deploy não sobe.

Revision ID: 025_news_card
Revises: 024_news_datas_not_null
Create Date: 2026-12-23 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "025_news_card"
down_revision: str | None = "024_news_datas_not_null"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "news"


def upgrade() -> None:
    op.add_column(
        "articles",
        sa.Column("card", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_column("articles", "card", schema=SCHEMA)
