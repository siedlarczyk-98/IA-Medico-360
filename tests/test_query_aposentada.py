"""
`POST /orquestrador/query` foi APOSENTADA (C32 de `docs/plano-correcoes-2.md`).

Ficou em observação desde 2026-09-21 com um aviso no log a cada chamada. A busca
de 2026-12-22 nos ~28 dias que o Railway guarda deu zero chamadas, e o único
chamador conhecido (o ramo `unsupported_mode` do chat) saiu junto. O stream
atende todos os modos, os de farmácia inclusive (`orquestrador_pharma`).

Estes testes impedem que a rota volte por engano: dois caminhos do orquestrador
em paralelo já causaram quatro bugs de divergência.
"""

from app.main import app


async def test_a_rota_nao_existe_mais(as_user):
    resp = await as_user.post("/api/v1/orquestrador/query", json={"prompt": "bom dia"})
    assert resp.status_code == 404


def test_o_openapi_nao_anuncia_a_rota():
    assert "/api/v1/orquestrador/query" not in app.openapi()["paths"]


def test_o_servico_antigo_saiu():
    import importlib.util

    assert importlib.util.find_spec("app.services.orquestrador_service") is None
