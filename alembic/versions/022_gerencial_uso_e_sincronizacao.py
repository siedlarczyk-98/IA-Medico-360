"""`gerencial.uso` (um evento por linha) e `gerencial.sincronizacao` (idade da cópia da Waid).

C27 do docs/plano-correcoes-2.md, com as decisões do Ruben de 2026-12-21:

Q1  Perguntas e custo em DUAS séries: só de quem conta e de todos. Por isso
    `uso` traz todo mundo, equipe inclusive, com as marcas `conta` e `equipe`;
    o card filtra. As outras views continuam sem a equipe.

Q2  "Usou a IA" e "ativo" são medidas diferentes:
      - usou a IA: mandou qualquer mensagem (saudação e fora do tema inclusive);
      - ativo: fez pergunta de verdade ou usou calculadora (`vale_para_ativo`).
    `tipo` separa os eventos:
      pergunta            -> pergunta clínica respondida (ou que falhou: ele perguntou)
      fora_do_tema        -> modo OFF_TOPIC: saudação, "teste", assunto não clínico
      esclarecimento      -> a IA pediu detalhes antes de responder. Quando o
                             médico responde, a pergunta completa vira OUTRA linha
                             (`pergunta`) e esta passa a `resolved`; somar as duas
                             contaria a mesma dúvida duas vezes
      calculadora         -> calculadora do app ou PREVENT
      noticia_favoritada  -> favoritou notícia do Radar
    `usou_ia` em `acesso` e `usuarios_lista` NÃO muda: qualquer uso continua contando.

Q3  Quem perdeu o acesso fica no histórico: `uso` não filtra por `tem_acesso`.
    A pessoa continua contando nos períodos em que usou. (`acesso` e
    `usuarios_lista` seguem sendo o retrato de HOJE: quem tem acesso agora.)

E o canal nulo deixa de cair em "LP do Médico 360": vira "Não identificado" nas
três views de pessoas e em `uso`. O membro só entra na cópia com um dos três
grupos, então o nulo é linha antiga ou defeito, e não deve inflar a LP.

`uso` lê as tabelas do app, não `gerencial.usuarios`: assim o DROP + CREATE das
views de pessoas (019, 020 e esta) não esbarra em dependência.

ORDEM DE SUBIDA: rodar esta migration em produção ANTES do merge. Ela só cria e
recria views e funciona com o código que já está no ar; ao contrário, a imagem
nova com o banco em 021 deixa o `/health/ready` em 503 (C4).

Revision ID: 022_gerencial_uso_e_sincronizacao
Revises: 021_interno_atividade
Create Date: 2026-12-21 00:00:00.000000
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

from alembic import op

# revision identifiers
revision: str = "022_gerencial_uso_e_sincronizacao"
down_revision: str | None = "021_interno_atividade"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_spec = importlib.util.spec_from_file_location(
    "migration_020", Path(__file__).with_name("020_emails_fora_do_painel.py")
)
_m020 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_m020)
_m019 = _m020._m019
_m016 = _m019._m016
_REF = _m016._REF_USUARIO
_DIA = _m016._DIA
ROLE = _m016.ROLE

VIEW_USO = "uso"
VIEW_SINCRONIZACAO = "sincronizacao"

# Igual a `membros_waid_service.ACAO_SINCRONIZACAO`; migration não importa
# código da aplicação, que muda depois dela.
ACAO_SINCRONIZACAO = "membros_waid.sincronizacao"

# ── canal: nulo deixa de ser "LP do Médico 360" ─────────────────────────────

_ELSE_LP = "ELSE 'LP do Médico 360'"
_ELSE_NAO_IDENTIFICADO = """WHEN 'lp_medico360'  THEN 'LP do Médico 360'
            ELSE 'Não identificado'"""
_CANAL = _m019._CANAL.replace(_ELSE_LP, _ELSE_NAO_IDENTIFICADO)


def _canal_nulo_nao_identificado(corpo: str) -> str:
    assert corpo.count(_m019._CANAL) == 1, "o rótulo do canal da 019 mudou"
    return corpo.replace(_m019._CANAL, _CANAL)


_VIEWS_DE_PESSOAS = {nome: _canal_nulo_nao_identificado(c) for nome, c in _m020.VIEWS.items()}

# ── uso: um evento por linha ────────────────────────────────────────────────

# Equipe: os mesmos três crivos das outras views (role, domínio do e-mail,
# lista de e-mails pessoais da 020), invertidos.
_EQUIPE = f"""(
            COALESCE(p.role, '') IN ('admin', 'test')
            OR NOT ({_m019._nao_e_teste("p.email_conta")})
            OR NOT ({_m019._nao_e_teste("p.email_waid")})
            OR EXISTS (
                SELECT 1 FROM {_m020.TABELA} x
                WHERE x.email = lower(p.email_waid) OR x.email = lower(p.email_conta)
            )
        )"""

_USO = f"""
    WITH pessoa AS (
        -- Uma linha por conta, com o membro da Waid ligado a ela, tenha ele
        -- acesso hoje ou não (Q3). Mesma ligação da 019: id da Waid ou e-mail.
        SELECT u.id AS user_id, u.role, u.email AS email_conta,
               m.waid_uuid, m.email AS email_waid, m.canal_entrada
        FROM users u
        LEFT JOIN LATERAL (
            SELECT * FROM membros_waid m
            WHERE {_m019._LIGA_MEMBRO_A_CONTA}
            ORDER BY (m.waid_uuid = u.waid_uuid) DESC NULLS LAST, m.tem_acesso DESC
            LIMIT 1
        ) m ON true
    ),
    evento AS (
        SELECT i.user_id, i.created_at AS criado_em,
               CASE
                   WHEN i.mode = 'OFF_TOPIC' THEN 'fora_do_tema'
                   WHEN i.status IN ('pending_clarification', 'resolved') THEN 'esclarecimento'
                   ELSE 'pergunta'
               END AS tipo,
               i.token_cost_usd AS custo_usd
        FROM interactions i

        UNION ALL
        SELECT e.user_id, e.created_at, 'calculadora', NULL
        FROM calculators.calculator_executions e

        UNION ALL
        SELECT l.user_id, l.created_at, 'calculadora', NULL
        FROM audit_logs l
        WHERE l.action = '{_m019.ACAO_PREVENT}' AND l.user_id IS NOT NULL

        UNION ALL
        SELECT f.user_id, f.created_at, 'noticia_favoritada', NULL
        FROM news.favorites f
    )
    SELECT
        {_REF.format(col="e.user_id")}                   AS usuario_ref,
        CASE WHEN p.waid_uuid IS NOT NULL THEN left(md5(p.waid_uuid), 16) END AS pessoa_ref,
        e.criado_em                                      AS criado_em,
        {_DIA.format(col="e.criado_em")}                 AS dia,
        e.tipo                                           AS tipo,
        (e.tipo IN ('pergunta', 'calculadora'))          AS vale_para_ativo,
        e.custo_usd                                      AS custo_usd,
        {_EQUIPE}                                        AS equipe,
        (p.waid_uuid IS NOT NULL AND NOT {_EQUIPE})      AS conta,
        CASE WHEN p.waid_uuid IS NOT NULL THEN {_CANAL.replace("m.canal_entrada", "p.canal_entrada")} END
                                                         AS canal_entrada
    FROM evento e
    JOIN pessoa p ON p.user_id = e.user_id
"""

# ── sincronizacao: a idade da cópia da Waid ────────────────────────────────

# Sempre uma linha: sem rodada registrada, as colunas vêm nulas e o card mostra
# isso, em vez de sumir.
_SINCRONIZACAO = f"""
    SELECT
        l.created_at                                     AS sincronizado_em,
        {_DIA.format(col="l.created_at")}                AS dia,
        round((extract(epoch FROM (now() - l.created_at)) / 3600)::numeric, 1)
                                                         AS horas_desde,
        (l.metadata ->> 'com_acesso')::int               AS com_acesso,
        (l.metadata ->> 'perderam_acesso')::int          AS perderam_acesso
    FROM (SELECT 1) uma
    LEFT JOIN LATERAL (
        SELECT a.created_at, a.metadata FROM audit_logs a
        WHERE a.action = '{ACAO_SINCRONIZACAO}'
        ORDER BY a.created_at DESC
        LIMIT 1
    ) l ON true
"""

VIEWS_NOVAS: dict[str, str] = {VIEW_USO: _USO, VIEW_SINCRONIZACAO: _SINCRONIZACAO}
VIEWS: dict[str, str] = {**_VIEWS_DE_PESSOAS, **VIEWS_NOVAS}


def comandos_upgrade() -> list[str]:
    """Separado de `upgrade()` para o teste rodar o MESMO SQL no banco de teste."""
    return _m019._recriar(VIEWS)


def comandos_downgrade() -> list[str]:
    return [
        *(f"DROP VIEW IF EXISTS gerencial.{nome}" for nome in VIEWS_NOVAS),
        *_m019._recriar(_m020.VIEWS),
    ]


def upgrade() -> None:
    for sql in comandos_upgrade():
        op.execute(sql)


def downgrade() -> None:
    for sql in comandos_downgrade():
        op.execute(sql)
