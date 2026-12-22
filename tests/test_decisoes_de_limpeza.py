"""O que as decisões Q5, Q6 e Q9 do plano-correcoes-2 tiraram do repositório.

Cada teste trava uma remoção: se o código voltar (um merge antigo, um copiar e
colar), o teste diz qual decisão ele contraria.
"""

from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def test_q9_migrations_antigas_ficam_so_no_git():
    """Q9 (Ruben, 2026-12-22): `alembic/versions_legacy/` saiu do repositório.

    As 22 migrations de antes do baseline nunca rodam (o Alembic só lê
    `alembic/versions/`) e continuam no histórico do git, no commit que criou o
    `000_baseline`.
    """
    assert not (RAIZ / "alembic" / "versions_legacy").exists()
