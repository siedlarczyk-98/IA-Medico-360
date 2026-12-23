"""
C28 (plano-correcoes-2): todo gasto com modelo vira uma linha em `custos_ia`.

Antes, só o modelo que dava a resposta final tinha custo
(`interactions.token_cost_usd`). Ficavam de fora a triagem, o esclarecimento,
as extrações, o tagger e o cache semântico, que passam por `chamar_json` ou
chamam a API direto, e os tokens de cache da Anthropic. Esses tokens vêm FORA
de `input_tokens` na resposta e eram descartados. Pela Q4, o painel mostra todo
o gasto, como na fatura.

Três travas:
  - `calculate_cost` conta o cache e alarma quando o modelo não tem preço, em
    vez de devolver zero calado;
  - `custo_ia.registrar` grava a linha; `registrar_avulso` grava numa sessão
    própria, para quem não recebe o banco (as chamadas auxiliares);
  - varredura do fonte: quem chama um modelo registra, e ninguém mais chama
    `calculate_cost` por fora do registro.
"""

import ast
import json
import pathlib
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models.models import CustoIA
from app.services import custo_ia, pricing
from app.services.integracoes import openai_json
from app.services.integracoes.ai_providers import AnthropicProvider
from tests.test_providers_streaming import instalar_cliente, sse  # noqa: F401

RAIZ_APP = pathlib.Path(__file__).resolve().parents[1] / "app"


# ── Preço ─────────────────────────────────────────────────────────────────


async def test_cache_da_anthropic_entra_no_custo(db, model_pricing_factory):
    """Leitura de cache custa 10% da entrada; escrita, 125%. Com 3 e 15 por milhão:
    1000 de entrada (0,003) + 100 de saída (0,0015) + 10000 lidos do cache (0,003)
    + 2000 escritos no cache (0,0075) = 0,015."""
    await model_pricing_factory("claude-teste", "anthropic", "3.00", "15.00")

    custo = await pricing.calculate_cost(
        db, "claude-teste", 1000, 100, cache_leitura=10000, cache_escrita=2000
    )

    assert custo == Decimal("0.015000")


async def test_leitura_de_cache_do_sonnet_5_5_custa_metade(db, model_pricing_factory):
    """Sonnet 5.5: entrada a $2, leitura de cache a $0,10 (5%, não 10%)."""
    await model_pricing_factory("claude-sonnet-5-5", "anthropic", "2.00", "10.00")
    custo = await pricing.calculate_cost(db, "claude-sonnet-5-5", 0, 0, cache_leitura=1_000_000)
    assert custo == Decimal("0.100000")


async def test_sem_cache_o_custo_nao_muda(db, model_pricing_factory):
    await model_pricing_factory("claude-teste", "anthropic", "3.00", "15.00")
    assert await pricing.calculate_cost(db, "claude-teste", 1000, 100) == Decimal("0.004500")


async def test_modelo_sem_preco_alarma_em_vez_de_zerar_calado(db, model_pricing_factory, monkeypatch):
    alarmes = []
    monkeypatch.setattr(pricing, "alarmar", lambda **kw: alarmes.append(kw) or True)

    custo = await pricing.calculate_cost(db, "modelo-sem-preco", 1000, 100)

    assert custo == Decimal("0")
    assert [a["tag"] for a in alarmes] == ["custo.modelo_sem_preco"]
    assert alarmes[0]["contexto"]["modelo"] == "modelo-sem-preco"


async def test_chamada_sem_tokens_nao_alarma(db, model_pricing_factory, monkeypatch):
    """Chamada que falhou antes de gastar não é modelo sem preço."""
    alarmes = []
    monkeypatch.setattr(pricing, "alarmar", lambda **kw: alarmes.append(kw) or True)
    assert await pricing.calculate_cost(db, "modelo-sem-preco", None, None) == Decimal("0")
    assert alarmes == []


# ── Registro ──────────────────────────────────────────────────────────────


async def test_registrar_grava_a_linha_e_devolve_o_custo(db, model_pricing_factory, user_factory):
    await model_pricing_factory("claude-teste", "anthropic", "3.00", "15.00")
    medico = await user_factory()

    custo = await custo_ia.registrar(
        db, origem="resposta", modelo="claude-teste", tokens_in=1000, tokens_out=100,
        cache_leitura=10000, adicional_usd=Decimal("0.01"), user_id=medico.id,
    )
    await db.flush()

    assert custo == Decimal("0.017500")
    linha = (await db.execute(select(CustoIA))).scalar_one()
    assert (linha.origem, linha.modelo, linha.user_id) == ("resposta", "claude-teste", medico.id)
    assert (linha.tokens_in, linha.tokens_out, linha.cache_leitura, linha.cache_escrita) == (1000, 100, 10000, None)
    assert linha.custo_usd == Decimal("0.017500")


async def test_registrar_avulso_usa_sessao_propria(db, fabrica_de_sessao, model_pricing_factory, monkeypatch):
    await model_pricing_factory("gpt-teste", "openai", "0.20", "1.25")
    monkeypatch.setattr(custo_ia, "_fabrica", fabrica_de_sessao)

    await custo_ia.registrar_avulso(origem="triagem", modelo="gpt-teste", tokens_in=1000, tokens_out=200)

    linha = (await db.execute(select(CustoIA))).scalar_one()
    assert (linha.origem, linha.user_id, linha.custo_usd) == ("triagem", None, Decimal("0.000450"))


async def test_registrar_avulso_nunca_derruba_quem_chamou(monkeypatch):
    """O registro é contabilidade: falhar nele não pode tirar a resposta do médico."""
    def _quebrada():
        raise RuntimeError("banco fora do ar")

    monkeypatch.setattr(custo_ia, "_fabrica", _quebrada)
    await custo_ia.registrar_avulso(origem="triagem", modelo="gpt-teste", tokens_in=1, tokens_out=1)


# ── Onde o gasto nasce ────────────────────────────────────────────────────


async def test_anthropic_traz_os_tokens_de_cache_no_stream(instalar_cliente):  # noqa: F811
    instalar_cliente([
        sse({"type": "message_start", "message": {"usage": {
            "input_tokens": 50, "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 1200,
        }}}),
        sse({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "ok"}}),
        sse({"type": "message_delta", "usage": {"output_tokens": 30}}),
    ])

    final = [t async for t in AnthropicProvider().stream("claude-sonnet-5", "p", system_prompt="s")][-1]

    assert (final.tokens_in, final.tokens_out) == (50, 30)
    assert (final.cache_leitura, final.cache_escrita) == (9000, 1200)


class _RespostaJSON:
    def __init__(self, corpo):
        self._corpo = corpo

    def raise_for_status(self):
        return None

    def json(self):
        return self._corpo


class _ClienteJSON:
    def __init__(self, corpo):
        self._corpo = corpo

    async def post(self, *a, **kw):
        return _RespostaJSON(self._corpo)


def _resposta_openai(conteudo, *, recusa=None):
    return {
        "choices": [{"finish_reason": "stop", "message": {"content": conteudo, "refusal": recusa}}],
        "usage": {"prompt_tokens": 300, "completion_tokens": 40},
    }


async def _chamar(monkeypatch, corpo):
    registros = []

    async def _registrar(**kw):
        registros.append(kw)

    monkeypatch.setattr(openai_json, "get_client", lambda: _ClienteJSON(corpo))
    monkeypatch.setattr(custo_ia, "registrar_avulso", _registrar)
    try:
        await openai_json.chamar_json(
            nome="triagem", modelo="gpt-5.4-nano", prompt="p",
            schema={"type": "object"}, max_tokens=50, timeout=5,
        )
    except openai_json.FalhaJSON:
        pass
    return registros


async def test_chamada_auxiliar_registra_o_custo(monkeypatch):
    registros = await _chamar(monkeypatch, _resposta_openai(json.dumps({"modo": "BIZU"})))
    assert registros == [{"origem": "triagem", "modelo": "gpt-5.4-nano", "tokens_in": 300, "tokens_out": 40}]


async def test_chamada_auxiliar_recusada_tambem_custou(monkeypatch):
    """A OpenAI cobra a recusa: o gasto existe mesmo quando a resposta não serve."""
    registros = await _chamar(monkeypatch, _resposta_openai(None, recusa="não posso"))
    assert [r["origem"] for r in registros] == ["triagem"]


# ── Varredura do fonte ────────────────────────────────────────────────────

# URLs que cobram por token de texto. Embeddings ficam de fora: centavos por mês
# e sem preço em `model_pricing` (ver docs/plano-correcoes-2.md, C28).
_URLS_DE_MODELO = (
    "api.anthropic.com/v1/messages",
    "api.openai.com/v1/chat/completions",
    "api.openai.com/v1/responses",
)

# Arquivos que chamam um modelo mas não registram ali mesmo, e por quê.
_REGISTRA_EM_OUTRO_LUGAR = {
    # Os provedores devolvem os tokens; quem registra é o orquestrador ou o agregador.
    "services/integracoes/ai_providers.py",
    # `extract_image` devolve os tokens; `uploads.py` registra, com o médico.
    "services/file_extractor_service.py",
    # Transporte do redator e do revisor de notícias; o lote do redator registra
    # cada chamada (`_redigir_e_revisar`).
    "news/services/news_llm.py",
}

# Só estes podem chamar `calculate_cost`: o registro, que chama, e o próprio preço.
_PODEM_CALCULAR = {"services/custo_ia.py", "services/pricing.py"}


def _chamadas(caminho: pathlib.Path) -> set[str]:
    nomes: set[str] = set()
    for no in ast.walk(ast.parse(caminho.read_text(encoding="utf-8"))):
        if isinstance(no, ast.Call):
            alvo = no.func
            nomes.add(alvo.id if isinstance(alvo, ast.Name) else getattr(alvo, "attr", ""))
    return nomes


def _arquivos():
    for arquivo in sorted(RAIZ_APP.rglob("*.py")):
        yield arquivo.relative_to(RAIZ_APP).as_posix(), arquivo


def test_quem_chama_modelo_registra_o_custo():
    sem_registro = [
        relativo for relativo, arquivo in _arquivos()
        if relativo not in _REGISTRA_EM_OUTRO_LUGAR
        and any(url in arquivo.read_text(encoding="utf-8") for url in _URLS_DE_MODELO)
        and not {"registrar", "registrar_avulso"} & _chamadas(arquivo)
    ]
    assert not sem_registro, f"chamam modelo e não registram o custo: {sem_registro}"


def test_ninguem_calcula_custo_por_fora_do_registro():
    por_fora = [
        relativo for relativo, arquivo in _arquivos()
        if relativo not in _PODEM_CALCULAR and "calculate_cost" in _chamadas(arquivo)
    ]
    assert not por_fora, f"calculam custo sem gravar a linha em custos_ia: {por_fora}"


@pytest.mark.parametrize("relativo", sorted(_REGISTRA_EM_OUTRO_LUGAR | _PODEM_CALCULAR))
def test_excecoes_apontam_para_arquivo_que_existe(relativo):
    assert (RAIZ_APP / relativo).exists()
