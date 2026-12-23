"""
O card do Radar 360: o redator preenche, `news_card.montar` confere.

O card é um modelo fixo desenhado no app. O que o torna confiável é que o
desenho só sai quando o número bate com o abstract; senão, o card vira só a
frase (o texto já passou pelo revisor, o desenho não).
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.news.services import news_card
from tests.conftest import auth_headers
from tests.test_news_feed import CARDIO, CORE, _escolhe, _publicado, _tema

asyncio = pytest.mark.asyncio

REMAP = (
    "By day 90, 17 (14%) of 124 patients in the no antiviral group, 32 (20%) of 162 "
    "patients in the 5-day oseltamivir group had died. The median adjusted odds ratio "
    "for 90-day mortality was 2·13 (95% credible interval 1·03-4·52)."
)
CELESTIMO = (
    "Mosunetuzumab plus lenalidomide reduced the risk of progression or death "
    "(hazard ratio 0·70; 95% CI 0·51-0·96; p=0·027). At 36 months, 64·0% were "
    "progression-free versus 54·7% with rituximab."
)
ESTUDO_COM_OR = "Antibiotic irrigation reduced explantation (adjusted odds ratio 0·64; 95% CI 0·45-0·91)."


def _base(**extra):
    return {
        "frase_antes": "",
        "frase_destaque": "Oseltamivir",
        "frase_depois": "na influenza grave com suporte orgânico",
        "titulo_curto": "Oseltamivir na influenza grave",
        "achado_curto": "Mortes: 20%, contra 14% sem antiviral",
        "pontos": [
            {"rotulo": "Resultado", "texto": "Em 90 dias, morreram 14% sem antiviral e 20% com oseltamivir."},
            {"rotulo": "Em quem", "texto": "442 pacientes com influenza grave."},
            {"rotulo": "Inventado", "texto": "rótulo fora da lista some"},
        ],
        **extra,
    }


def test_dois_grupos_com_os_numeros_do_abstract():
    card, avisos = news_card.montar(_base(
        figura="dois_grupos", medida="morreram em 90 dias",
        grupo_a_nome="sem antiviral", grupo_a_valor=14, grupo_b_nome="oseltamivir", grupo_b_valor=20,
    ), REMAP)

    assert avisos == []
    assert card["figura"] == "dois_grupos"
    assert card["grupos"] == [
        {"nome": "sem antiviral", "valor": 14, "valor_texto": "14%"},
        {"nome": "oseltamivir", "valor": 20, "valor_texto": "20%"},
    ]
    assert [p["rotulo"] for p in card["pontos"]] == ["Resultado", "Em quem"]
    # O app junta as três partes da frase: o espaço precisa estar lá.
    assert "".join(card["frase"]) == "Oseltamivir na influenza grave com suporte orgânico"


def test_dois_grupos_com_numero_inventado_vira_so_frase():
    card, avisos = news_card.montar(_base(
        figura="dois_grupos", medida="morreram", grupo_a_nome="a", grupo_a_valor=14,
        grupo_b_nome="b", grupo_b_valor=28,
    ), REMAP)

    assert card["figura"] == "so_frase"
    assert card["legenda"] == "Mortes: 20%, contra 14% sem antiviral"
    assert "não é percentual do abstract" in avisos[0]


def test_dois_grupos_so_com_percentual():
    """Bitopertina: 41,1 horas de sol sem dor contra 28,9. Os números estão no
    abstract, mas são horas; o anel diria 41,1%."""
    abstract = "Mean time in sunlight without pain was 41·1 h versus 28·9 h with placebo (p<0·001)."
    card, avisos = news_card.montar(_base(
        figura="dois_grupos", medida="horas de sol sem dor", grupo_a_nome="bitopertina",
        grupo_a_valor=41.1, grupo_b_nome="placebo", grupo_b_valor=28.9,
    ), abstract)

    assert card["figura"] == "so_frase"
    assert "percentual" in avisos[0]


def test_reducao_relativa_sai_de_hazard_ratio():
    card, avisos = news_card.montar(_base(
        figura="reducao_relativa", valor=30, valor_texto="−30%",
        legenda="no risco relativo de progressão ou morte",
    ), CELESTIMO)

    assert avisos == []
    assert card["figura"] == "reducao_relativa"
    assert card["valor"] == 30


def test_reducao_relativa_nunca_sai_de_odds_ratio():
    """O erro do post do REMAP-CAP, agora no desenho: OR 0,64 não é "−36% no risco"."""
    card, avisos = news_card.montar(_base(
        figura="reducao_relativa", valor=36, valor_texto="−36%", legenda="no risco de explante",
    ), ESTUDO_COM_OR)

    assert card["figura"] == "so_frase"
    assert "odds ratio" in avisos[0]


def test_proporcao_precisa_estar_no_abstract():
    ok, _ = news_card.montar(_base(figura="proporcao", valor=64, valor_texto="64%", legenda="livres de progressão"), CELESTIMO)
    ruim, avisos = news_card.montar(_base(figura="proporcao", valor=71, valor_texto="71%", legenda="x"), CELESTIMO)

    assert ok["figura"] == "proporcao"
    assert ruim["figura"] == "so_frase" and avisos


def test_melhora_piora_guarda_ate_tres_setas_validas():
    card, _ = news_card.montar(_base(figura="melhora_piora", itens=[
        {"direcao": "sem_diferenca", "texto": "Sem diferença em morte"},
        {"direcao": "aumentou", "texto": "Mais sangramento grave", "alerta": True},
        {"direcao": "subiu", "texto": "direção inválida some"},
    ]), REMAP)

    assert card["figura"] == "melhora_piora"
    assert card["itens"] == [
        {"direcao": "sem_diferenca", "texto": "Sem diferença em morte", "alerta": False},
        {"direcao": "aumentou", "texto": "Mais sangramento grave", "alerta": True},
    ]


def test_sem_os_textos_basicos_nao_ha_card():
    assert news_card.montar({"figura": "so_frase", "frase_destaque": "x"}, REMAP)[0] is None
    assert news_card.montar(None, REMAP)[0] is None


def test_pontos_serializados_e_frase_sem_destaque_ainda_dao_card():
    import json

    entrada = _base(figura="so_frase", legenda="x", frase_antes="Oseltamivir na influenza grave",
                    frase_destaque="", frase_depois="")
    entrada["pontos"] = json.dumps(entrada["pontos"])
    card, _ = news_card.montar(entrada, REMAP)

    assert card is not None
    assert [p["rotulo"] for p in card["pontos"]] == ["Resultado", "Em quem"]
    assert "".join(card["frase"]).strip() == "Oseltamivir na influenza grave"


def test_card_embrulhado_numa_chave_card_ainda_da_card():
    import json

    entrada = _base(figura="so_frase", legenda="x", frase_antes="Oseltamivir na influenza grave")
    esperado, _ = news_card.montar(entrada, REMAP)

    embrulhado, _ = news_card.montar({"card": entrada}, REMAP)
    em_texto, _ = news_card.montar({"card": json.dumps(entrada)}, REMAP)

    assert esperado is not None
    assert embrulhado == esperado
    assert em_texto == esperado


def test_frase_longa_demais_gera_aviso():
    _, avisos = news_card.montar(_base(figura="so_frase", frase_depois="x" * 100), REMAP)
    assert any("caracteres" in a for a in avisos)


def test_card_vai_para_o_revisor_em_texto():
    card, _ = news_card.montar(_base(
        figura="dois_grupos", medida="morreram em 90 dias",
        grupo_a_nome="sem antiviral", grupo_a_valor=14, grupo_b_nome="oseltamivir", grupo_b_valor=20,
    ), REMAP)

    texto = news_card.para_revisao(card)

    assert "Desenho (dois grupos): morreram em 90 dias: 14% (sem antiviral) e 20% (oseltamivir)" in texto
    assert "Resultado: Em 90 dias" in texto
    assert news_card.para_revisao(None) == ""


@asyncio
async def test_card_sai_no_feed(client, db, user):
    tema = await _tema(db, "cardio", [(CARDIO, CORE)])
    user.specialty = CARDIO
    await db.flush()
    await _escolhe(db, user, [tema])
    art = await _publicado(db, "Com card", [(tema, 0.9)])
    art.visible_at = datetime.now(UTC) - timedelta(hours=1)
    art.card = {"figura": "so_frase", "titulo_curto": "Curto"}
    await db.flush()

    resp = await client.get("/api/v1/news/highlights", headers=auth_headers(user))
    det = await client.get(f"/api/v1/news/articles/{art.id}", headers=auth_headers(user))

    assert resp.json()["itens"][0]["card"] == {"figura": "so_frase", "titulo_curto": "Curto"}
    assert det.json()["card"] == {"figura": "so_frase", "titulo_curto": "Curto"}
