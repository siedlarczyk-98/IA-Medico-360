"""
Conversa sobre um estudo do Radar 360 (botão Kortex) — modo NOTICIA.

O que este arquivo trava:
  - `noticia_id` força o modo NOTICIA e o abstract chega ao modelo;
  - o estudo entra em TODA mensagem, inclusive na continuação da conversa;
  - o que fica gravado é só a pergunta do médico, não o despejo do estudo;
  - destaque inexistente ou não publicado responde 404;
  - a triagem nunca escolhe NOTICIA.

Os providers são fakes; nada toca a rede. Reaproveita o harness do stream
(`sem_dependencias_externas` desliga triagem, cache, PubMed e pós-processamento).
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.prompts import MODE_SYSTEM_PROMPTS
from app.models.models import Interaction
from app.models.news import Article, ArticleStatus
from app.services import orquestrador_shared
from app.services.integracoes import ai_providers
from app.services.integracoes.ai_providers import StreamToken
from app.services.orquestrador_modes import (
    MODE_MODEL_MAP,
    MODOS_CACHEAVEIS,
    MODOS_NAO_TRIADOS,
    OrquestradorMode,
)
from tests.conftest import fabrica_sobre
from tests.test_orquestrador_stream import (  # noqa: F401 — fixtures do harness
    parse_sse,
    sem_dependencias_externas,
    servico,
)

ABSTRACT = "RESULTS: mortalidade 12% vs 15% (HR 0,78; IC95% 0,65–0,93)."


class ProviderQueGuardaOPrompt:
    """Fake que anota o prompt de cada chamada para o teste inspecionar."""

    def __init__(self):
        self.prompts: list[str] = []
        self.kwargs: list[dict] = []

    async def complete(self, model_id, prompt, **kwargs):
        raise NotImplementedError

    async def stream(self, model_id, prompt, **kwargs):
        self.prompts.append(prompt)
        self.kwargs.append(kwargs)
        yield StreamToken(delta="Resposta sobre o estudo.")
        yield StreamToken(delta="", done=True, tokens_in=100, tokens_out=50)


async def _artigo(db, status: str = ArticleStatus.PUBLISHED.value) -> Article:
    art = Article(
        journal_slug="lancet",
        source="pubmed",
        external_id=f"pmid-noticia-{status}",
        original_title="Drug X in heart failure",
        original_abstract=ABSTRACT,
        rewritten_title="Droga X reduz mortalidade na IC",
        rewritten_body="<p>O estudo mostrou <strong>queda</strong> de mortalidade.</p>"
        "<p><em>Fonte: The Lancet</em></p>",
        status=status,
        visible_at=datetime.now(UTC) - timedelta(hours=1),
    )
    db.add(art)
    await db.flush()
    return art


async def _preparar(model_pricing_factory, monkeypatch, db_conn) -> ProviderQueGuardaOPrompt:
    await model_pricing_factory(model_id="claude-sonnet-5-5", provider_type="anthropic")
    fake = ProviderQueGuardaOPrompt()
    monkeypatch.setitem(ai_providers.PROVIDER_TYPE_REGISTRY, "anthropic", fake)
    monkeypatch.setattr(
        "app.api.v1.endpoints.orquestrador.async_session_factory",
        fabrica_sobre(db_conn),
    )
    return fake


def _eventos(resp) -> list[tuple[str, dict]]:
    frames = [f for f in resp.text.split("\n\n") if f.strip()]
    return parse_sse(frames)


# ── Registro do modo ─────────────────────────────────────────────────────

def test_noticia_e_modo_explicito_nao_cacheavel():
    assert OrquestradorMode.NOTICIA in MODOS_NAO_TRIADOS
    assert OrquestradorMode.NOTICIA not in MODOS_CACHEAVEIS
    assert MODE_MODEL_MAP[OrquestradorMode.NOTICIA] == "claude-sonnet-5-5"
    assert "<noticia>" in MODE_SYSTEM_PROMPTS["NOTICIA"]


async def test_triagem_nao_escolhe_noticia(monkeypatch):
    async def _triagem(*a, **k):
        return {"mode": "NOTICIA", "confidence": 0.99, "category": "NOTICIA"}

    monkeypatch.setattr(orquestrador_shared, "triage", _triagem)
    decisao = await orquestrador_shared.decidir_rota("o que é IC?", None, False)
    assert decisao.mode == OrquestradorMode.QUICK_SEARCH


# ── Endpoint ─────────────────────────────────────────────────────────────

async def test_noticia_id_forca_o_modo_e_leva_o_abstract(
    as_user, db, db_conn, model_pricing_factory, monkeypatch
):
    art = await _artigo(db)
    fake = await _preparar(model_pricing_factory, monkeypatch, db_conn)

    # O cliente nem manda `mode`: a notícia decide.
    resp = await as_user.post(
        "/api/v1/orquestrador/stream",
        json={"prompt": "O efeito é clinicamente relevante?", "noticia_id": art.id},
    )

    assert resp.status_code == 200
    eventos = _eventos(resp)
    nomes = [e for e, _ in eventos]
    assert "error" not in nomes, resp.text
    assert "clarification" not in nomes
    assert eventos[0] == ("start", eventos[0][1]) and eventos[0][1]["mode"] == "NOTICIA"

    assert len(fake.prompts) == 1
    prompt = fake.prompts[0]
    assert ABSTRACT in prompt
    assert "The Lancet" in prompt  # nome de exibição da revista, não o slug
    assert "queda de mortalidade" in prompt  # o post, já sem HTML
    assert "Fonte:" not in prompt  # o rodapé de fonte é cortado
    assert prompt.endswith("O efeito é clinicamente relevante?")
    assert "<noticia>" in fake.kwargs[0]["system_prompt"]  # o prompt do modo

    # Gravado fica só o que o médico escreveu.
    interacao = await db.scalar(select(Interaction).order_by(Interaction.created_at.desc()))
    assert interacao.prompt_text == "O efeito é clinicamente relevante?"
    assert interacao.mode == "NOTICIA"


async def test_continuacao_mantem_o_estudo_no_contexto(
    as_user, db, db_conn, model_pricing_factory, monkeypatch
):
    art = await _artigo(db)
    fake = await _preparar(model_pricing_factory, monkeypatch, db_conn)

    primeira = await as_user.post(
        "/api/v1/orquestrador/stream",
        json={"prompt": "Qual o NNT?", "noticia_id": art.id},
    )
    conv_id = next(d for e, d in _eventos(primeira) if e == "done")["conversation_id"]

    segunda = await as_user.post(
        "/api/v1/orquestrador/stream",
        json={
            "prompt": "E as limitações?",
            "noticia_id": art.id,
            "conversation_id": conv_id,
        },
    )

    assert "error" not in [e for e, _ in _eventos(segunda)], segunda.text
    assert len(fake.prompts) == 2
    assert ABSTRACT in fake.prompts[1]
    assert fake.prompts[1].endswith("E as limitações?")

    # O histórico que o modelo recebe traz a pergunta anterior SEM o estudo —
    # o estudo vai uma vez, na mensagem atual, e não se acumula a cada turno.
    historico = fake.kwargs[1].get("history") or []
    textos = [m["content"] for m in historico if isinstance(m.get("content"), str)]
    assert "Qual o NNT?" in textos
    assert not any(ABSTRACT in t for t in textos)


async def test_destaque_inexistente_responde_404(as_user, db, db_conn, monkeypatch):
    monkeypatch.setattr(
        "app.api.v1.endpoints.orquestrador.async_session_factory",
        fabrica_sobre(db_conn),
    )
    resp = await as_user.post(
        "/api/v1/orquestrador/stream",
        json={"prompt": "E aí?", "noticia_id": 999_999},
    )
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Destaque não encontrado"


async def test_destaque_nao_publicado_responde_404(as_user, db, db_conn, monkeypatch):
    art = await _artigo(db, status=ArticleStatus.NEEDS_REVIEW.value)
    monkeypatch.setattr(
        "app.api.v1.endpoints.orquestrador.async_session_factory",
        fabrica_sobre(db_conn),
    )
    resp = await as_user.post(
        "/api/v1/orquestrador/stream",
        json={"prompt": "E aí?", "noticia_id": art.id},
    )
    assert resp.status_code == 404


async def test_modo_noticia_sem_id_e_rejeitado(as_user):
    resp = await as_user.post(
        "/api/v1/orquestrador/stream",
        json={"prompt": "Fala do estudo", "mode": "NOTICIA"},
    )
    assert resp.status_code == 422
