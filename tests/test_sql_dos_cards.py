"""
C29 (plano-correcoes-2): o SQL versionado dos cards roda contra as views de hoje.

`docs/dashboard-gerencial.sql` guarda um bloco `-- name:` por pergunta do
Metabase. Sem isto, uma migration que renomeia ou tira uma coluna das views
quebra o card em silêncio: o teste das views passa, o painel mostra erro.

Cada bloco roda no banco de teste, com as views montadas pelas mesmas
migrations (fixture `gerencial`) e com dados, e roda COMO o role do Metabase:
o card que ler uma tabela do app, e não uma view, falha aqui também.

A outra metade do C29 é `scripts/conferir_cards_metabase.py`: compara este
arquivo com o SQL salvo nos cards de produção.

Os cards da aba "Números RCA" leem o BigQuery da Waid, não o Postgres: ficam em
`docs/dashboard-gerencial-rca.sql`, que o script confere e este teste não roda.
"""

import pytest

from scripts.conferir_cards_metabase import (
    ARQUIVO,
    ARQUIVO_RCA,
    blocos,
    cards,
    conferir,
    diferenca,
    sql_do_card,
    texto_dos_arquivos,
)
from tests.test_gerencial_views import dados, gerencial, ligar, migration  # noqa: F401

TEXTO = ARQUIVO.read_text(encoding="utf-8")
BLOCOS = blocos(TEXTO)
RCA = ARQUIVO_RCA.read_text(encoding="utf-8")


def test_o_arquivo_tem_os_cards():
    assert len(BLOCOS) >= 20
    assert all(BLOCOS.values()), [n for n, sql in BLOCOS.items() if not sql]


def test_separa_os_blocos_sem_levar_o_comentario_do_seguinte():
    texto = "-- name: a\n-- card: 7\nSELECT 1;\n\n-- titulo do proximo\n-- name: b\nSELECT 2 -- fim\n"
    assert blocos(texto) == {"a": "SELECT 1", "b": "SELECT 2 -- fim"}
    assert cards(texto) == {"a": 7}


def test_cada_card_aparece_uma_vez_so():
    ids = list(cards(TEXTO).values())
    assert len(ids) == len(set(ids))
    # kpi_contas não está no painel; o resto tem o seu card.
    assert set(BLOCOS) - set(cards(TEXTO)) == {"kpi_contas"}


def test_a_aba_rca_tem_os_cards_e_nenhum_email():
    assert blocos(RCA) and set(blocos(RCA)) == set(cards(RCA))
    # Os e-mails pessoais da equipe vivem só no card-base 15841, nunca no repositório.
    assert "@" not in RCA


def test_o_script_confere_os_dois_arquivos():
    texto = texto_dos_arquivos()
    ids = list(cards(texto).values())
    assert len(ids) == len(set(ids))
    assert set(blocos(texto)) == set(BLOCOS) | set(blocos(RCA))


# SQL salvo no card 13861 até 2026-12-21, com os comentários que o card costuma ter.
_CARD_13861 = """-- "Usou" = pergunta ao assistente, calculadora (PREVENT inclusive) ou notícia favoritada.
-- Só conta quem conta como usuário (gerencial.usuarios: grupo [Cursos Active], [CFM] ou [ONBOARDING]).
WITH a AS (
    SELECT usuario_ref, dia FROM gerencial.perguntas
    UNION ALL SELECT usuario_ref, dia FROM gerencial.calculadoras
    UNION ALL SELECT usuario_ref, dia FROM gerencial.noticias_favoritos
)
SELECT CASE WHEN dia > current_date - 7 THEN current_date - 6 ELSE current_date - 13 END AS inicio_periodo,
       count(DISTINCT usuario_ref) AS usuarios_ativos
FROM a
WHERE dia > current_date - 14
  AND usuario_ref IN (SELECT usuario_ref FROM gerencial.usuarios)
GROUP BY 1 ORDER BY 1"""


# O mesmo SQL como o arquivo o guardava: sem comentários, outra quebra de linha.
_ARQUIVO_13861 = " ".join(
    linha for linha in _CARD_13861.splitlines() if not linha.lstrip().startswith("--")
)


def test_comentario_e_espaco_nao_sao_deriva():
    assert diferenca(_ARQUIVO_13861, _CARD_13861) == ""


def test_mudanca_de_verdade_aparece_no_diff():
    editado = _CARD_13861.replace("current_date - 14", "current_date - 30")
    diff = diferenca(_ARQUIVO_13861, editado)
    assert any(linha.startswith("+") and "current_date - 30" in linha for linha in diff.splitlines())


@pytest.mark.parametrize("card", [
    {"dataset_query": {"type": "native", "native": {"query": "SELECT 1"}}},
    {"dataset_query": {"stages": [{"lib/type": "mbql.stage/native", "native": "SELECT 1"}]}},
])
def test_le_o_sql_nos_dois_formatos_da_api(card):
    assert sql_do_card(card) == "SELECT 1"


def test_relatorio_aponta_deriva_arquivado_e_card_fora_do_arquivo():
    texto = "-- name: a\n-- card: 1\nSELECT 1;\n-- name: b\n-- card: 2\nSELECT 2;\n-- name: c\nSELECT 3;\n"
    no_metabase = {
        1: {"name": "A", "dataset_query": {"native": {"query": "-- igual\nSELECT 1"}}},
        2: {"name": "B", "archived": True},
    }
    relatorio, em_dia = conferir(texto, no_metabase.__getitem__, {1, 2, 99})

    assert em_dia is False
    assert relatorio[0].startswith("ok") and "card 1" in relatorio[0]
    assert relatorio[1].startswith("ARQUIVADO")
    assert any(r.startswith("sem card") and " c" in r for r in relatorio)
    assert any("card 99" in r and r.startswith("FORA") for r in relatorio)


def test_tudo_igual_esta_em_dia():
    texto = "-- name: a\n-- card: 1\nSELECT 1;\n"
    card = {"dataset_query": {"native": {"query": "SELECT   1;  -- comentário"}}}
    assert conferir(texto, lambda _id: card, {1}) == (["ok         a (card 1)"], True)


@pytest.mark.usefixtures("gerencial", "dados")
@pytest.mark.parametrize("nome", sorted(BLOCOS))
async def test_card_roda_como_o_metabase(db_conn, nome):
    sp = await db_conn.begin_nested()
    try:
        await db_conn.exec_driver_sql(f"SET LOCAL ROLE {migration.ROLE}")
        await db_conn.exec_driver_sql(BLOCOS[nome])
    finally:
        await sp.rollback()
