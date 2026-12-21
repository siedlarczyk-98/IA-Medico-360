"""
C5 (plano-correcoes-2): o boot acusa configuração que, em produção, quebra algo
em silêncio — URL de front em localhost, Redis local, Sentry desligado.

Passo 1: só alarma. Virar erro de boot espera a conferência do painel do
Railway, senão um deploy cai por variável faltando.
"""

from pathlib import Path

import pytest

from app.core.config import Settings, configuracao_perigosa

RAIZ = Path(__file__).resolve().parents[1]

_PRODUCAO_OK = dict(
    app_env="production",
    database_url="postgresql+asyncpg://u:p@db.exemplo/medico360",
    jwt_secret_key="x" * 40,
    sendgrid_api_key="SG.x",
    curseduca_validation_enabled=True,
    curseduca_api_base="https://exemplo",
    curseduca_api_key="k",
    dea_enabled=False,
    frontend_url="https://chat.exemplo",
    calculadoras_url="https://calc.exemplo",
    noticias_url="https://radar.exemplo",
    redis_url="redis://redis.exemplo:6379/0",
    landing_pages_origins=["https://lp.exemplo"],
    sentry_dsn="https://chave@sentry.exemplo/1",
    railway_public_domain="api.exemplo",
)


def _settings(**mudancas) -> Settings:
    return Settings(_env_file=None, **{**_PRODUCAO_OK, **mudancas})


def test_env_example_carrega():
    """O `.env.example` é o ponto de partida de quem sobe o projeto: tem de carregar."""
    s = Settings(_env_file=RAIZ / ".env.example")
    assert s.app_env == "development"


def test_env_example_nao_traz_variavel_que_nao_existe():
    import re

    campos = {nome.upper() for nome in Settings.model_fields}
    sobrando = [
        m.group(1)
        for linha in (RAIZ / ".env.example").read_text(encoding="utf-8").splitlines()
        if (m := re.match(r"^([A-Z_][A-Z0-9_]*)=", linha)) and m.group(1) not in campos
    ]
    assert sobrando == []


def test_producao_bem_configurada_nao_alarma():
    assert configuracao_perigosa(_settings()) == []


@pytest.mark.parametrize(
    ("campo", "valor", "nome"),
    [
        ("noticias_url", "http://localhost:5176", "NOTICIAS_URL"),
        ("frontend_url", "http://localhost:5173", "FRONTEND_URL"),
        ("calculadoras_url", "http://127.0.0.1:5174", "CALCULADORAS_URL"),
        ("redis_url", "redis://localhost:6379/0", "REDIS_URL"),
        ("landing_pages_origins", ["http://localhost:5175"], "LANDING_PAGES_ORIGINS"),
        ("sentry_dsn", "", "SENTRY_DSN"),
        ("railway_public_domain", "", "API_URL"),
    ],
)
def test_producao_com_configuracao_perigosa_alarma(campo, valor, nome):
    problemas = configuracao_perigosa(_settings(**{campo: valor}))
    assert len(problemas) == 1
    assert problemas[0].startswith(nome)


def test_dea_em_localhost_so_conta_com_o_modulo_ligado():
    assert configuracao_perigosa(_settings(dea_url="http://localhost:5179")) == []
    ligado = _settings(dea_enabled=True, dea_ip_hash_salt="sal", dea_url="http://localhost:5179")
    assert [p for p in configuracao_perigosa(ligado) if p.startswith("DEA_URL")]


def test_fora_de_producao_localhost_e_o_normal():
    assert configuracao_perigosa(_settings(app_env="development", noticias_url="http://localhost:5176")) == []


async def test_boot_em_producao_com_noticias_em_localhost_alarma(monkeypatch):
    """O alarme sai de verdade no lifespan, e não só na função."""
    import asyncio

    from app import main
    from app.services import expurgo_agendado, membros_waid_service, news_agendado, vigilancia_agendada

    alarmes = []
    monkeypatch.setattr(main, "alarmar", lambda **kw: alarmes.append(kw) or True)
    monkeypatch.setattr(main.ner, "warmup", lambda: True)
    monkeypatch.setattr(main.settings, "app_env", "production")
    monkeypatch.setattr(main.settings, "noticias_url", "http://localhost:5176")
    monkeypatch.setattr(main.settings, "agendadores_ativos", False)
    monkeypatch.setattr(main, "setup_sentry", lambda **_: False)

    async def _espera():
        await asyncio.Event().wait()

    for modulo in (expurgo_agendado, vigilancia_agendada, news_agendado, membros_waid_service):
        monkeypatch.setattr(modulo, "_laco", _espera)

    async with main.app.router.lifespan_context(main.app):
        pass

    assert any(a["tag"] == "configuracao_perigosa" and "NOTICIAS_URL" in a["mensagem"] for a in alarmes)
