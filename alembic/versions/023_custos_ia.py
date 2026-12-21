"""Tabela `custos_ia` (todo gasto com modelo) e view `gerencial.custo_ia`.

C28 do docs/plano-correcoes-2.md. Pela Q4, o custo do painel é TODO o gasto com
IA, como na fatura. Até aqui só a resposta final tinha custo
(`interactions.token_cost_usd`); a triagem, o esclarecimento, as extrações, o
tagger, o redator, o cache semântico e os tokens de cache da Anthropic não
apareciam em lugar nenhum. A partir desta versão, cada chamada grava uma linha
em `custos_ia` (ver `app/services/custo_ia.py`).

`gerencial.custo_ia` junta as duas fontes sem contar nada duas vezes: antes da
primeira linha de `custos_ia`, vale o custo da resposta gravado na interação
(`historico = true`, só a resposta); daí em diante, só `custos_ia`, que já
inclui a resposta.

ORDEM DE SUBIDA: rodar esta migration em produção ANTES do merge. A tabela
nova não atrapalha o código que está no ar; o contrário deixa o
`/health/ready` em 503 (C4) e o deploy não sobe.

Revision ID: 023_custos_ia
Revises: 022_gerencial_uso_sincronizacao
Create Date: 2026-12-21 00:00:00.000000
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers
revision: str = "023_custos_ia"
down_revision: str | None = "022_gerencial_uso_sincronizacao"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_spec = importlib.util.spec_from_file_location(
    "migration_022", Path(__file__).with_name("022_gerencial_uso_sincronizacao.py")
)
_m022 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_m022)
_m019 = _m022._m019
_REF = _m022._REF
_DIA = _m022._DIA
ROLE = _m022.ROLE

TABELA = "custos_ia"
VIEW_CUSTO_IA = "custo_ia"

_CUSTO_IA = f"""
    WITH inicio AS (
        SELECT min(c.criado_em) AS em FROM {TABELA} c
    ),
    gasto AS (
        SELECT c.criado_em, c.origem, c.modelo, c.custo_usd, c.user_id,
               false AS historico
        FROM {TABELA} c

        UNION ALL
        -- Antes de existir o registro, só a resposta final tinha custo.
        SELECT i.created_at, 'resposta', NULL, i.token_cost_usd, i.user_id,
               true
        FROM interactions i
        CROSS JOIN inicio
        WHERE i.token_cost_usd > 0
          AND (inicio.em IS NULL OR i.created_at < inicio.em)
    )
    SELECT
        {_REF.format(col="g.user_id")}                   AS usuario_ref,
        g.criado_em                                      AS criado_em,
        {_DIA.format(col="g.criado_em")}                 AS dia,
        g.origem                                         AS origem,
        g.modelo                                         AS modelo,
        g.custo_usd                                      AS custo_usd,
        g.historico                                      AS historico
    FROM gasto g
"""

VIEWS: dict[str, str] = {VIEW_CUSTO_IA: _CUSTO_IA}


def comandos_upgrade() -> list[str]:
    """Só as views: o teste cria a tabela pelo model, e roda o MESMO SQL daqui."""
    return _m019._recriar(VIEWS)


def comandos_downgrade() -> list[str]:
    return [f"DROP VIEW IF EXISTS gerencial.{nome}" for nome in VIEWS]


def upgrade() -> None:
    op.create_table(
        TABELA,
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("origem", sa.String(60), nullable=False),
        sa.Column("modelo", sa.String(100), nullable=False),
        sa.Column("tokens_in", sa.Integer()),
        sa.Column("tokens_out", sa.Integer()),
        sa.Column("cache_leitura", sa.Integer()),
        sa.Column("cache_escrita", sa.Integer()),
        sa.Column("custo_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column(
            "user_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_custos_ia_criado_em", TABELA, ["criado_em"])
    for sql in comandos_upgrade():
        op.execute(sql)


def downgrade() -> None:
    for sql in comandos_downgrade():
        op.execute(sql)
    op.drop_index("ix_custos_ia_criado_em", table_name=TABELA)
    op.drop_table(TABELA)
