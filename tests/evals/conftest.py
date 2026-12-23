"""Fixtures das avaliações do C35. O `medidor` vive em `comum.py`."""

import pytest_asyncio

from app.core import http_client
from tests.evals.comum import medidor  # noqa: F401  (fixture)


@pytest_asyncio.fixture(autouse=True)
async def cliente_http_por_teste():
    """Fecha o cliente HTTP global no fim de cada avaliação.

    Ele é de módulo e nasce no event loop do primeiro teste; o pytest-asyncio dá
    um loop novo a cada teste, e o segundo herdava conexões de um loop fechado
    ("Event loop is closed"). Os testes comuns não sentem porque não saem para
    a rede. Fechar no mesmo loop em que o cliente rodou é o que o `shutdown` da
    app já faz no desligamento.
    """
    yield
    await http_client.shutdown()
