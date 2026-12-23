"""
C17 (plano-correcoes-2): textos do Radar que chegavam errados à tela.

O resumo do card é o começo do corpo do post sem as tags, e a tela o mostra
como TEXTO. As entidades do HTML (`&lt;`, `&amp;`) iam junto e apareciam
literalmente: "p &lt; 0,05" no lugar de "p < 0,05".
"""

from app.news.routers.news_router import _resumo


def test_resumo_do_card_traz_o_caractere_e_nao_a_entidade():
    assert _resumo("<p>Redução significativa (p &lt; 0,05) em <strong>A &amp; B</strong>.</p>") == (
        "Redução significativa (p < 0,05) em A & B ."
    )


def test_resumo_vazio_continua_vazio():
    assert _resumo(None) is None
    assert _resumo("") is None
