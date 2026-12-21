"""
C13 (plano-correcoes-2): a busca do Radar360 no PubMed não perde artigos.

Medido em 2026-12-21: `[ISSN]` virava `[All Fields]`, `sort="pub+date"` era
ignorado, o teto de 40 cortava janelas de 70 (Lancet) e 84 (JAMA) registros, e
`[PDAT]` trazia a edição impressa de artigos que tinham entrado online dois
meses antes. A busca agora é por `[Journal]`, só com abstract, por `[EDAT]`.
"""

import logging

from app.services.integracoes import news_pubmed


class _Resposta:
    def __init__(self, dados):
        self._dados = dados

    def raise_for_status(self):
        return None

    def json(self):
        return self._dados


class _ClienteFalso:
    def __init__(self, count: int):
        self.pedidos: list[tuple[str, dict]] = []
        self._count = count

    async def get(self, url, params=None, timeout=None):
        self.pedidos.append((url, params))
        return _Resposta({"esearchresult": {"count": str(self._count), "idlist": []}})


async def _buscar(monkeypatch, count: int = 3) -> _ClienteFalso:
    cliente = _ClienteFalso(count)
    monkeypatch.setattr(news_pubmed, "get_client", lambda: cliente)

    async def _sem_fila():
        return None

    monkeypatch.setattr(news_pubmed, "vez_no_pubmed", _sem_fila)
    await news_pubmed.buscar_artigos_por_issn("1474-547X")
    return cliente


async def test_busca_por_journal_com_abstract_na_janela_de_entrada(monkeypatch):
    cliente = await _buscar(monkeypatch)

    url, params = cliente.pedidos[0]
    assert url.endswith("/esearch.fcgi")
    termo = params["term"]
    assert termo.startswith('"1474-547X"[Journal] AND hasabstract AND (')
    assert termo.count("[EDAT]") == 2
    assert "[ISSN]" not in termo and "[PDAT]" not in termo
    assert params["retmax"] == "200"
    # A NCBI não aceita "pub+date": o parâmetro era ignorado em silêncio.
    assert "sort" not in params


async def test_janela_maior_que_o_teto_avisa_no_log(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        await _buscar(monkeypatch, count=250)

    assert any("250 artigos na janela" in r.getMessage() for r in caplog.records)


async def test_janela_dentro_do_teto_nao_avisa(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        await _buscar(monkeypatch, count=12)

    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
