"""
O revisor de notícias e o que o lote faz com o parecer.

Fluxo: o redator escreve, o revisor compara com o abstract; se reprovar, o
redator reescreve UMA vez com o parecer em mãos; reprovado de novo, o artigo
fica retido (`needs_review`) para revisão humana e não vai ao feed. Parecer que
não pôde ser obtido é falha, nunca aprovação.
"""

import json

import pytest

from app.models.news import Article, ArticleStatus
from app.news.services import news_llm, news_revisor_service, news_writer_service
from app.news.services.news_revisor_service import BLOQUEANTE, MENOR, Parecer, Problema
from app.services import custo_ia

asyncio = pytest.mark.asyncio

ABSTRACT = (
    "BACKGROUND: Ensaio randomizado em adultos críticos com influenza. "
    "FINDINGS: By day 90, 17 (14%) of 124 patients in the no antiviral group and "
    "32 (20%) of 162 in the oseltamivir group had died. Adjusted odds ratio 2·13 "
    "(95% credible interval 1·03-4·52). " + "Texto de preenchimento do abstract. " * 25
)


def _problema(severidade=BLOQUEANTE):
    return Problema("medida_de_efeito", severidade, "mais do que o dobro", "OR não é risco", "Use razão de chances")


# ── Parecer ─────────────────────────────────────────────────────────────────

def test_parecer_sem_problemas_aprova():
    assert Parecer().aprovado


def test_problema_menor_nao_segura_o_post():
    assert Parecer(problemas=[_problema(MENOR)]).aprovado


def test_problema_bloqueante_reprova():
    parecer = Parecer(problemas=[_problema(), _problema(MENOR)])
    assert not parecer.aprovado
    assert len(parecer.bloqueantes) == 1
    assert "mais do que o dobro" in parecer.para_redator()
    assert "Use razão de chances" in parecer.para_redator()


def test_severidade_desconhecida_conta_como_bloqueante():
    problemas = news_revisor_service._ler_problemas([
        {"category": "outro", "severity": "talvez", "excerpt": "x", "problem": "y", "suggestion": "z"}
    ])
    assert problemas[0].severidade == BLOQUEANTE


def test_parecer_malformado_e_erro_e_nao_aprovacao():
    with pytest.raises(ValueError):
        news_revisor_service._ler_problemas(None)
    with pytest.raises(ValueError):
        news_revisor_service._ler_problemas(["texto solto"])


def test_registro_do_parecer_e_json_legivel():
    registro = json.loads(Parecer(problemas=[_problema()], numeros_sem_suporte=["2"]).para_registro())
    assert registro["aprovado"] is False
    assert registro["numeros_sem_suporte"] == ["2"]
    assert registro["problemas"][0]["trecho"] == "mais do que o dobro"


# ── Chamada do revisor ──────────────────────────────────────────────────────

class _Resposta:
    def __init__(self, entrada, stop_reason="tool_use"):
        self._dados = {
            "stop_reason": stop_reason,
            "content": [{"type": "tool_use", "name": "submit_review", "input": entrada}],
            "usage": {"input_tokens": 50, "output_tokens": 30},
        }

    def raise_for_status(self):
        return None

    def json(self):
        return self._dados


class _Cliente:
    def __init__(self, resposta):
        self.resposta = resposta
        self.payloads = []

    async def post(self, *a, json=None, **kw):
        self.payloads.append(json)
        return self.resposta


def _artigo_solto():
    return Article(
        id=1, journal_slug="lancet", source="pubmed", external_id="x",
        original_title="Oseltamivir (REMAP-CAP)", original_abstract=ABSTRACT,
    )


@asyncio
async def test_revisor_recebe_abstract_post_e_numeros_sinalizados(monkeypatch):
    cliente = _Cliente(_Resposta({"issues": []}))
    monkeypatch.setattr(news_llm, "get_client", lambda: cliente)

    parecer, uso = await news_revisor_service.revisar(
        _artigo_solto(), "Oseltamivir", "<p>O risco foi 3 vezes maior.</p>"
    )

    assert parecer.aprovado
    assert parecer.numeros_sem_suporte == ["3"]
    assert uso["output_tokens"] == 30
    payload = cliente.payloads[0]
    assert payload["tool_choice"] == {"type": "tool", "name": "submit_review"}
    prompt = payload["messages"][0]["content"]
    assert "<abstract>" in prompt and "<post_corpo>" in prompt
    assert "O risco foi 3 vezes maior." in prompt  # sem as tags HTML
    assert "checagem automática): 3" in prompt


@asyncio
async def test_acervo_revisa_so_o_card(monkeypatch):
    """No preenchimento do acervo o post já está no ar: o revisor recebe só o card,
    e o número checado é o do card."""
    cliente = _Cliente(_Resposta({"issues": []}))
    monkeypatch.setattr(news_llm, "get_client", lambda: cliente)
    card = {
        "figura": "so_frase", "frase": ["", "Oseltamivir", " na influenza grave"],
        "titulo_curto": "Oseltamivir", "achado": "Mortes 3 vezes maiores", "legenda": "x",
        "pontos": [{"rotulo": "Resultado", "texto": "Mais mortes com oseltamivir."}],
    }

    parecer, _ = await news_revisor_service.revisar_card(_artigo_solto(), card)

    assert parecer.aprovado
    assert parecer.numeros_sem_suporte == ["3"]
    prompt = cliente.payloads[0]["messages"][0]["content"]
    assert "<post_card>" in prompt and "<post_corpo>" not in prompt
    assert "Revise SÓ o card" in prompt


@asyncio
async def test_parecer_cortado_no_teto_e_erro(monkeypatch):
    cliente = _Cliente(_Resposta({"issues": []}, stop_reason="max_tokens"))
    monkeypatch.setattr(news_llm, "get_client", lambda: cliente)

    with pytest.raises(ValueError, match="max_tokens"):
        await news_revisor_service.revisar(_artigo_solto(), "t", "<p>c</p>")


# ── O lote com o revisor ────────────────────────────────────────────────────

async def _artigo(db, **kwargs) -> Article:
    padrao = dict(
        journal_slug="lancet", source="pubmed", external_id="rev-teste",
        original_title="Título original", original_abstract=ABSTRACT,
        status=ArticleStatus.TAGGED.value,
    )
    art = Article(**{**padrao, **kwargs})
    db.add(art)
    await db.flush()
    await db.refresh(art)
    return art


class _Roteiro:
    """Redator e revisor de mentira: cada chamada consome o próximo item."""

    def __init__(self, monkeypatch, pareceres):
        self.pareceres = list(pareceres)
        self.redacoes = []
        self.revisoes = 0
        self.custos = []
        self.cards = []

        async def redige(article, journal, anterior=None, parecer=None, **kw):
            self.redacoes.append({"anterior": anterior, "parecer": parecer})
            n = len(self.redacoes)
            return f"Título v{n}", f"<p>Corpo v{n}</p>", {"figura": "so_frase", "v": n}, {"input_tokens": 100, "output_tokens": 50}

        async def revisa(article, titulo, corpo, card=None):
            self.cards.append(card)
            self.revisoes += 1
            item = self.pareceres.pop(0)
            if isinstance(item, Exception):
                raise item
            return item, {"input_tokens": 80, "output_tokens": 20}

        async def registra(db, *, origem, **kw):
            self.custos.append(origem)
            from decimal import Decimal
            return Decimal("0")

        monkeypatch.setattr(news_writer_service, "redigir", redige)
        monkeypatch.setattr(news_revisor_service, "revisar", revisa)
        monkeypatch.setattr(custo_ia, "registrar", registra)


@asyncio
async def test_aprovado_de_primeira_vai_ao_ar(db, monkeypatch):
    roteiro = _Roteiro(monkeypatch, [Parecer()])
    art = await _artigo(db)

    resultado = await news_writer_service.redigir_lote(db)

    await db.refresh(art)
    assert art.status == ArticleStatus.PUBLISHED.value
    assert art.visible_at is not None
    assert art.rewritten_title == "Título v1"
    assert "Fonte:" in art.rewritten_body
    assert len(roteiro.redacoes) == 1 and roteiro.revisoes == 1
    assert resultado["publicados"] == 1 and resultado["retidos"] == 0
    assert roteiro.custos == [custo_ia.REDATOR_NOTICIAS, custo_ia.REVISOR_NOTICIAS]
    # O card sai junto com o post e passa pelo revisor antes de ser guardado.
    assert art.card == {"figura": "so_frase", "v": 1}
    assert roteiro.cards == [{"figura": "so_frase", "v": 1}]


@asyncio
async def test_reprovado_reescreve_uma_vez_com_o_parecer(db, monkeypatch):
    reprovado = Parecer(problemas=[_problema()])
    roteiro = _Roteiro(monkeypatch, [reprovado, Parecer()])
    art = await _artigo(db)

    resultado = await news_writer_service.redigir_lote(db)

    await db.refresh(art)
    assert art.status == ArticleStatus.PUBLISHED.value
    assert art.rewritten_title == "Título v2"
    segunda = roteiro.redacoes[1]
    assert segunda["anterior"] == ("Título v1", "<p>Corpo v1</p>")
    assert "mais do que o dobro" in segunda["parecer"]
    assert resultado["publicados"] == 1
    assert len(roteiro.custos) == 4


@asyncio
async def test_reprovado_duas_vezes_fica_retido_e_fora_do_feed(db, monkeypatch):
    reprovado = Parecer(problemas=[_problema()], numeros_sem_suporte=["2"])
    roteiro = _Roteiro(monkeypatch, [reprovado, reprovado])
    art = await _artigo(db)

    resultado = await news_writer_service.redigir_lote(db)

    await db.refresh(art)
    assert art.status == ArticleStatus.NEEDS_REVIEW.value
    assert art.visible_at is None
    # O texto fica guardado para a revisão humana decidir sem gerar de novo.
    assert art.rewritten_title == "Título v2"
    assert "Fonte:" in art.rewritten_body
    registro = json.loads(art.last_error)
    assert registro["problemas"][0]["trecho"] == "mais do que o dobro"
    assert art.retry_count == 0
    assert len(roteiro.redacoes) == 2
    assert resultado["publicados"] == 0 and resultado["retidos"] == 1 and resultado["falhas"] == 0


@asyncio
async def test_retido_nao_volta_para_o_lote(db, monkeypatch):
    reprovado = Parecer(problemas=[_problema()])
    roteiro = _Roteiro(monkeypatch, [reprovado, reprovado])
    await _artigo(db)
    await news_writer_service.redigir_lote(db)

    await news_writer_service.redigir_lote(db)

    assert len(roteiro.redacoes) == 2


@asyncio
async def test_revisor_que_falha_nao_aprova(db, monkeypatch):
    _Roteiro(monkeypatch, [ValueError("parecer cortado")])
    art = await _artigo(db)

    resultado = await news_writer_service.redigir_lote(db)

    await db.refresh(art)
    assert art.status == ArticleStatus.FAILED.value
    assert art.visible_at is None
    assert art.retry_count == 1
    assert "parecer cortado" in art.last_error
    assert resultado["falhas"] == 1 and resultado["publicados"] == 0
