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


# ── Q6: login de embed por e-mail ─────────────────────────────────────────────


def test_q6_nenhuma_chave_religa_o_login_por_email():
    """Q6 (Ruben, 2026-12-22): o caminho por e-mail saiu, e a escada junto.

    `embed_email_fallback_enabled` religava o caminho; `curseduca_validation_enabled`
    só servia a ele (a matrícula por e-mail era o portão). O caminho por token
    não depende de nenhuma das duas.
    """
    from app.core.config import Settings

    assert "embed_email_fallback_enabled" not in Settings.model_fields
    assert "curseduca_validation_enabled" not in Settings.model_fields


def test_q6_funcoes_do_caminho_por_email_sairam():
    from app.api.v1.endpoints import auth
    from app.services import auth_service
    from app.services.integracoes import curseduca_service

    assert not hasattr(auth, "_entrar_por_email")
    assert not hasattr(auth_service, "get_or_create_embed_user")
    assert not hasattr(curseduca_service, "verify_active_member")


def test_q6_corpo_do_embed_so_aceita_token():
    """`{email}` não é mais um corpo válido, nem junto com o token."""
    from pydantic import ValidationError

    from app.api.v1.endpoints.auth import EmbedTokenRequest

    assert EmbedTokenRequest(token="t").token == "t"
    for corpo in ({"email": "a@b.com"}, {"token": "t", "email": "a@b.com"}, {}, {"token": ""}):
        try:
            EmbedTokenRequest(**corpo)
        except ValidationError:
            continue
        raise AssertionError(f"corpo aceito: {corpo}")
