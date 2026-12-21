"""
O payload que o `pubmed_service` manda à OpenAI.

POR QUE ESTE ARQUIVO EXISTE
---------------------------
A validação PubMed ficou quebrada em produção durante toda a vida do arquivo por
um parâmetro errado: `max_tokens` num modelo da família gpt-5, que responde HTTP
400. O `except` amplo virava isso em "sem validação", a seção sumia da tela e
nenhum erro aparecia.

Os testes existentes não pegaram porque TODOS substituem `validate_with_pubmed`
por um dublê (`tests/test_orquestrador_stream.py`,
`tests/test_pos_processamento_background.py`) ou injetam `extra_metadata` à mão
(`tests/test_conversas_referencias.py`). Eles cobrem o que é feito com o
resultado; ninguém olhava a requisição.

O mesmo defeito já havia esvaziado a tabela `semantic_cache`. Duas vezes o mesmo
erro, em dois arquivos, é padrão — e o que impede a terceira é um teste que olhe
o corpo da requisição, não o resultado dela.
"""

import json

import httpx
import pytest

from app.services.integracoes import openai_json, pubmed_service
from app.services.integracoes.openai_json import FalhaJSON


@pytest.fixture
def instalar(monkeypatch):
    """A extração sai por `openai_json` (JSON estrito, C22)."""
    def _instalar(cliente):
        monkeypatch.setattr(openai_json, "get_client", lambda: cliente)
    return _instalar


def _cliente_que_captura(capturado: dict, referencias: list[str]) -> httpx.AsyncClient:
    """
    Cliente que grava o corpo da requisição em vez de sair para a rede.

    Um transporte falso, e não um monkeypatch no método, para que o payload
    passe pela serialização de verdade do httpx — é exatamente ali que um
    parâmetro inválido continuaria invisível.
    """

    def responder(request: httpx.Request) -> httpx.Response:
        capturado["corpo"] = json.loads(request.content)
        capturado["url"] = str(request.url)
        return httpx.Response(
            200,
            json={"choices": [{
                "message": {"content": json.dumps({"referencias": referencias})},
                "finish_reason": "stop",
            }]},
        )

    return httpx.AsyncClient(transport=httpx.MockTransport(responder))


@pytest.mark.asyncio
async def test_usa_max_completion_tokens_e_nunca_max_tokens(instalar):
    """
    A regressão exata que derrubou a validação.

    Afirma os dois lados: que o parâmetro novo está lá E que o antigo não está.
    Só o primeiro deixaria passar um payload com ambos, que também é 400.
    """
    capturado: dict = {}
    instalar(_cliente_que_captura(capturado, ["Diretriz X 2024"]))
    await pubmed_service._extract_citations("texto clínico qualquer")

    corpo = capturado["corpo"]
    assert "max_tokens" not in corpo, (
        "a família gpt-5 rejeita `max_tokens` com HTTP 400 — ver o comentário "
        "no payload de `_extract_citations`"
    )
    assert corpo["max_completion_tokens"] > 0


@pytest.mark.asyncio
async def test_modelo_e_da_familia_que_exige_o_parametro_novo(instalar):
    """
    Amarra o par modelo↔parâmetro.

    Se alguém trocar o modelo por um da família antiga, `max_completion_tokens`
    passa a ser o errado — este teste falha e obriga a decisão consciente, em
    vez de deixar o par divergir em silêncio.
    """
    capturado: dict = {}
    instalar(_cliente_que_captura(capturado, []))
    await pubmed_service._extract_citations("texto")

    assert capturado["corpo"]["model"].startswith("gpt-5")


@pytest.mark.asyncio
async def test_extrai_as_citacoes_do_json_devolvido(instalar):
    """O caminho feliz — que o payload correto de fato produz citações."""
    capturado: dict = {}
    esperado = ["2022 AHA/ACC/HFSA Heart Failure Guideline", "Graus et al. Lancet Neurol 2016"]
    instalar(_cliente_que_captura(capturado, esperado))
    citacoes = await pubmed_service._extract_citations("resposta clínica")

    assert citacoes == esperado


@pytest.mark.asyncio
async def test_erro_http_propaga_para_o_chamador(instalar):
    """
    `_extract_citations` NÃO engole erro.

    Quem decide o fallback é `validate_with_pubmed`, uma camada acima, que loga
    em ERROR com o corpo da resposta. Se esta função passasse a devolver `[]` no
    erro, a falha voltaria a ser indistinguível de "nenhuma citação no texto" —
    que foi o que escondeu o bug original.
    """

    def responder(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "Unsupported parameter"}})

    instalar(httpx.AsyncClient(transport=httpx.MockTransport(responder)))
    with pytest.raises(FalhaJSON):
        await pubmed_service._extract_citations("texto")


@pytest.mark.asyncio
async def test_pede_json_estrito(instalar):
    """
    O parser procurava `[...]` no meio do texto com regex e, se não achasse,
    devolvia `[]`: "sem citação" e "resposta ilegível" saíam iguais (C22).
    """
    capturado: dict = {}
    instalar(_cliente_que_captura(capturado, []))
    await pubmed_service._extract_citations("texto")

    formato = capturado["corpo"]["response_format"]
    assert formato["json_schema"]["strict"] is True
    assert formato["json_schema"]["schema"]["required"] == ["referencias"]


# ── C19: a extração lê o fim da resposta, onde ficam as referências ──────────


@pytest.mark.asyncio
async def test_referencias_no_fim_de_resposta_longa_chegam_ao_extrator(instalar):
    corpo_clinico = "Conduta detalhada para insuficiência cardíaca. " * 280  # ~13 mil caracteres
    referencias = (
        "\n\nReferências:\n1. 2022 AHA/ACC/HFSA Heart Failure Guideline\n"
        "2. McDonagh et al. Eur Heart J 2021"
    )
    resposta = corpo_clinico + referencias
    assert len(resposta) > 13_000

    capturado: dict = {}
    instalar(_cliente_que_captura(capturado, ["2022 AHA/ACC/HFSA Heart Failure Guideline"]))
    await pubmed_service._extract_citations(resposta)

    enviado = capturado["corpo"]["messages"][-1]["content"]
    assert "McDonagh et al. Eur Heart J 2021" in enviado
    assert "2022 AHA/ACC/HFSA Heart Failure Guideline" in enviado
    assert enviado.startswith("Conduta detalhada")
    assert len(enviado) <= pubmed_service.TETO_TEXTO_EXTRACAO + len(pubmed_service._EMENDA)


def test_resposta_curta_vai_inteira():
    texto = "Resposta curta. Ref: Diretriz Brasileira de IC 2018."
    assert pubmed_service.trecho_para_extracao(texto) == texto
