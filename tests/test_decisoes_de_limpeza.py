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


# ── Q5: backend do agregador ──────────────────────────────────────────────────
#
# A tela do agregador saiu antes (C31 e `App.agregador-oculto.test.tsx`); o
# backend ficou à espera da Q5. Conversas antigas com `feature="AGREGADOR"`
# continuam no banco e continuam legíveis em `GET /conversations/{id}`: o que
# saiu é a forma de criar novas.


async def test_q5_rotas_do_agregador_nao_existem(as_user):
    assert (await as_user.get("/api/v1/agregador/models")).status_code == 404
    resp = await as_user.post("/api/v1/agregador/stream", json={"prompt": "x", "models": ["m"]})
    assert resp.status_code == 404


def test_q5_openapi_nao_anuncia_o_agregador():
    from app.main import app

    assert not [p for p in app.openapi()["paths"] if "/agregador" in p]


def test_q5_modulos_do_agregador_sairam():
    import importlib.util

    from app.core import prompts

    for modulo in ("app.api.v1.endpoints.agregador", "app.services.agregador_service",
                   "app.schemas.agregador"):
        assert importlib.util.find_spec(modulo) is None, modulo
    assert not hasattr(prompts, "SYSTEM_PROMPT_AGREGADOR")
    assert not hasattr(prompts, "build_agregador_prompt")


async def test_q5_provider_exige_prompt_de_sistema():
    """Sem o agregador, o prompt dele não pode ser o padrão escondido do provider.

    Todo chamador (orquestrador e farmácia) já manda o prompt do modo; um
    chamador novo que esqueça precisa quebrar no teste, e não responder ao
    médico com o prompt de outro produto.
    """
    import pytest

    from app.services.integracoes.ai_providers import AnthropicProvider

    for vazio in (None, ""):
        with pytest.raises(ValueError, match="prompt de sistema"):
            await AnthropicProvider().complete("claude-sonnet-5", "oi", system_prompt=vazio)
