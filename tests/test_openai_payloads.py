"""
O corpo das requisições que os serviços auxiliares mandam à OpenAI.

POR QUE ESTE ARQUIVO EXISTE
---------------------------
Quatro módulos compartilhavam a mesma forma — `client.post(...)` dentro de um
`try/except` amplo que devolve um fallback silencioso: `triage_service`,
`specialty_detector` e as duas funções de `medication_extractor`. Nenhum tinha
teste do que é ENVIADO; todos testam o que se faz com a resposta. Desde o C22
eles (e o verificador de clarificação) saem por `integracoes/openai_json`, com
JSON estrito; os testes instalam o cliente falso lá (`instalar_json`).

É exatamente a lacuna que deixou dois bugs idênticos viverem em produção:

- `semantic_cache_service`: `max_tokens` numa família gpt-5 → HTTP 400 →
  engolido pelo `except` → a tabela `semantic_cache` ficou vazia em produção
  **sem um único erro visível**.
- `pubmed_service`: o mesmo parâmetro, o mesmo 400, o mesmo silêncio — e como
  `_extract_citations` é a primeira etapa do pipeline, o PubMed **nunca** foi
  consultado durante toda a vida do arquivo. Corrigido em 2026-09-16, com
  `tests/test_pubmed_payload.py`.

Duas vezes o mesmo erro, em dois arquivos, é padrão. Estes testes olham a
requisição — não o resultado — para que não haja uma terceira.

O QUE ELES TRAVAM
-----------------
1. **O par modelo↔parâmetro.** A família gpt-5 exige `max_completion_tokens` e
   recusa `max_tokens` com 400. Cada teste afirma os dois lados: que o novo está
   presente E que o antigo não está — só a primeira metade deixaria passar um
   payload com ambos, que também é 400.
2. **`temperature=0` onde o resultado precisa ser determinístico.** Estes quatro
   serviços classificam e extraem; uma temperatura acima de zero faz a mesma
   pergunta cair em modos diferentes entre chamadas, e o cache (que assume
   determinismo) passaria a servir respostas contraditórias.
3. **Que a falha continue devolvendo o fallback**, e não propagando — exceto
   onde o fallback silencioso se confundia com "não havia nada". A extração do
   PHARMA_CHECK agora usa JSON estrito (`integracoes/openai_json`) e LEVANTA
   `FalhaJSON` (C22 do plano-correcoes-2): vazio virava "preciso de pelo menos
   2 medicamentos" com a OpenAI fora do ar.
"""

import json

import httpx
import pytest

from app.services import medication_extractor, specialty_detector, triage_service
from app.services.integracoes import openai_json
from app.services.integracoes.openai_json import FalhaJSON


@pytest.fixture(autouse=True)
def sem_cache(monkeypatch):
    """
    Desliga o Redis: com cache, o segundo teste não chegaria a fazer requisição.

    Também evita o timeout de conexão que o CI não tem.
    """
    async def _get(*a, **k):
        return None

    async def _set(*a, **k):
        return None

    monkeypatch.setattr("app.services.cache_service.get_json", _get)
    monkeypatch.setattr("app.services.cache_service.set_json", _set)


def cliente_que_captura(
    capturado: dict, resposta: str = "{}", status: int = 200, *, mensagem: dict | None = None,
    finish_reason: str = "stop",
):
    """
    Cliente httpx que grava o corpo enviado em vez de sair para a rede.

    Um `MockTransport` de verdade, e não um monkeypatch no método: assim o
    payload passa pela serialização real do httpx, que é onde um parâmetro
    inválido continuaria invisível até o 400 da API.
    """
    def responder(request: httpx.Request) -> httpx.Response:
        capturado["corpo"] = json.loads(request.content)
        capturado["url"] = str(request.url)
        capturado["auth"] = request.headers.get("Authorization", "")
        return httpx.Response(
            status,
            json={"choices": [{
                "message": mensagem or {"content": resposta},
                "finish_reason": finish_reason,
            }]},
        )

    return httpx.AsyncClient(transport=httpx.MockTransport(responder))


def instalar_json(monkeypatch, cliente) -> None:
    """As chamadas com JSON estrito saem por `integracoes/openai_json`."""
    monkeypatch.setattr(openai_json, "get_client", lambda: cliente)


def afirmar_par_modelo_parametro(corpo: dict) -> None:
    """A regressão que já aconteceu duas vezes, verificada nos dois sentidos."""
    assert corpo["model"].startswith("gpt-5"), (
        "se o modelo saiu da família gpt-5, o parâmetro de limite de tokens "
        "precisa ser reavaliado junto — eles andam em par"
    )
    assert "max_tokens" not in corpo, (
        "a família gpt-5 recusa `max_tokens` com HTTP 400; o `except` engole o "
        "erro e o serviço passa a falhar em 100% das chamadas em silêncio"
    )
    assert corpo["max_completion_tokens"] > 0


# ── Triagem ──────────────────────────────────────────────────────────────────

async def test_triagem_manda_o_parametro_certo(monkeypatch):
    capturado: dict = {}
    cliente = cliente_que_captura(capturado, '{"mode": "QUICK_SEARCH", "confianca": "alta"}')
    instalar_json(monkeypatch, cliente)

    await triage_service.triage("dose de amoxicilina")

    afirmar_par_modelo_parametro(capturado["corpo"])


async def test_triagem_e_deterministica(monkeypatch):
    """
    A mesma pergunta tem que cair sempre no mesmo modo.

    Sem `temperature=0`, o cache de triagem (TTL de 2h) serviria um modo para
    uma pessoa e outro para a seguinte, e o roteamento viraria loteria.
    """
    capturado: dict = {}
    cliente = cliente_que_captura(capturado, '{"mode": "QUICK_SEARCH", "confianca": "alta"}')
    instalar_json(monkeypatch, cliente)

    await triage_service.triage("dose de amoxicilina")

    assert capturado["corpo"]["temperature"] == 0


async def test_triagem_com_http_400_cai_no_fallback_e_nao_levanta(monkeypatch):
    """
    O comportamento que escondeu o bug do PubMed — aqui ele é CORRETO, porque a
    triagem tem um fallback que serve (QUICK_SEARCH). O que faltava era o teste
    do payload acima, que impede o 400 de acontecer.
    """
    capturado: dict = {}
    cliente = cliente_que_captura(capturado, "{}", status=400)
    instalar_json(monkeypatch, cliente)

    resultado = await triage_service.triage("qualquer coisa")

    assert resultado["mode"] == "QUICK_SEARCH"
    assert resultado["confidence"] == 0.0
    # C18: a falha vem marcada, para o roteador não pedir "reformule".
    assert resultado["falhou"] is True


async def test_modo_fora_do_vocabulario_vira_quick_search(monkeypatch):
    """O modelo às vezes inventa um modo. Ele não pode virar rota."""
    capturado: dict = {}
    cliente = cliente_que_captura(capturado, '{"mode": "MODO_INVENTADO", "confianca": "alta"}')
    instalar_json(monkeypatch, cliente)

    resultado = await triage_service.triage("pergunta")

    assert resultado["mode"] == "QUICK_SEARCH"
    assert resultado["confidence"] == 0.5


async def test_triagem_pede_json_estrito_com_os_modos_do_prompt(monkeypatch):
    """
    O modelo devolvia ```json ... ``` com frequência e o parser tirava as
    cercas à mão. Com o schema estrito a API devolve JSON puro, e o `enum`
    restringe o modo aos que o prompt oferece (C22).
    """
    capturado: dict = {}
    cliente = cliente_que_captura(capturado, '{"mode": "CLINICAL_REASONING", "confianca": "media"}')
    instalar_json(monkeypatch, cliente)

    resultado = await triage_service.triage("caso clínico complexo")

    assert resultado["mode"] == "CLINICAL_REASONING"
    formato = capturado["corpo"]["response_format"]
    assert formato["json_schema"]["strict"] is True
    modos = formato["json_schema"]["schema"]["properties"]["mode"]["enum"]
    assert set(modos) <= triage_service.VALID_MODES
    for modo in modos:
        assert f"- {modo}:" in triage_service.TRIAGE_PROMPT, (
            f"{modo} está no enum mas o prompt não o descreve"
        )


def test_o_prompt_de_triagem_nao_oferece_modo_nao_triavel():
    """
    ACHADO documentado: o prompt lista os modos que o modelo pode escolher, e
    essa lista precisa bater com a política.

    `DATA_OCEAN` está fora do prompt de propósito — é `MODOS_NAO_TRIADOS`, porque
    é lento e cobrado por uso de ferramenta, e só o médico deve acioná-lo.

    `EXAM_REVIEW` também está fora do prompt, mas **não** está em
    `MODOS_NAO_TRIADOS`. Ou seja: a triagem nunca o escolhe, mas nada no código
    declara essa intenção — quem ler a lista de não-triados vai concluir o
    contrário. É inconsistência de registro, não bug de runtime (o modo é
    alcançado por anexo, via `MODOS_PROMOVIDOS_POR_ANEXO`).

    Este teste trava o estado atual para que a divergência não cresça em
    silêncio: se alguém adicionar um modo ao prompt, tem que ser deliberado.
    """
    from app.services.orquestrador_modes import MODOS_NAO_TRIADOS

    prompt = triage_service.TRIAGE_PROMPT

    for modo in MODOS_NAO_TRIADOS:
        assert str(modo) not in prompt, (
            f"{modo} é MODOS_NAO_TRIADOS mas aparece no prompt de triagem — "
            "o modelo passaria a poder escolhê-lo"
        )

    assert "EXAM_REVIEW" not in prompt, (
        "EXAM_REVIEW fora do prompt é o estado atual; se passar a ser oferecido, "
        "revise a decisão (hoje ele é alcançado por anexo, não por triagem)"
    )


# ── Detector de especialidade ────────────────────────────────────────────────

async def test_specialty_manda_o_parametro_certo(monkeypatch):
    capturado: dict = {}
    cliente = cliente_que_captura(
        capturado, '{"specialty": "Cardiologia", "topic": "insuficiência cardíaca"}'
    )
    instalar_json(monkeypatch, cliente)

    await specialty_detector.detect_specialty_and_topic("paciente com IC")

    afirmar_par_modelo_parametro(capturado["corpo"])
    assert capturado["corpo"]["temperature"] == 0


async def test_specialty_pede_json_estrito_com_o_vocabulario_canonico(monkeypatch):
    """O `enum` impõe a lista do prompt: fora dela o modelo não consegue responder (C22)."""
    from app.medicina import especialidades

    capturado: dict = {}
    cliente = cliente_que_captura(
        capturado, '{"specialty": "Cardiologia", "topic": "insuficiência cardíaca"}'
    )
    instalar_json(monkeypatch, cliente)

    await specialty_detector.detect_specialty_and_topic("paciente com IC")

    formato = capturado["corpo"]["response_format"]
    assert formato["json_schema"]["strict"] is True
    opcoes = formato["json_schema"]["schema"]["properties"]["specialty"]["enum"]
    assert set(opcoes) == {*especialidades.nomes_para_detector(), "NAO_CLINICO"}


async def test_specialty_com_falha_devolve_as_chaves_vazias(monkeypatch):
    """
    A especialidade é metadado: falhar nela não pode custar a resposta.

    Mas "não derrubar" não basta — o chamador faz `classification["specialty"]`
    direto (`orquestrador_service.py`), então um `{}` no lugar do dicionário
    completo trocaria a falha de rede por um `KeyError` no meio da interação. O
    contrato é: as duas chaves existem, com valor `None`.
    """
    capturado: dict = {}
    cliente = cliente_que_captura(capturado, "{}", status=500)
    instalar_json(monkeypatch, cliente)

    resultado = await specialty_detector.detect_specialty_and_topic("pergunta")

    assert resultado == {"specialty": None, "topic": None}


# ── Verificador de clarificação ──────────────────────────────────────────────

async def test_clarificacao_pede_json_estrito_com_o_prompt_de_sistema(monkeypatch):
    from app.core.prompts import SYSTEM_PROMPT_CLARIFICATION
    from app.services import orquestrador_shared

    capturado: dict = {}
    cliente = cliente_que_captura(
        capturado, '{"sufficient": false, "questions": ["Qual a idade?"]}'
    )
    instalar_json(monkeypatch, cliente)

    resultado = await orquestrador_shared.check_clarification("o que faço?")

    corpo = capturado["corpo"]
    afirmar_par_modelo_parametro(corpo)
    assert corpo["temperature"] == 0
    assert corpo["messages"][0] == {"role": "system", "content": SYSTEM_PROMPT_CLARIFICATION}
    assert corpo["messages"][1]["role"] == "user"
    assert corpo["response_format"]["json_schema"]["strict"] is True
    assert resultado == {"sufficient": False, "questions": ["Qual a idade?"]}


async def test_clarificacao_com_falha_assume_suficiente(monkeypatch):
    """
    Decisão antiga, mantida: assumir "insuficiente" bloquearia o médico com
    perguntas que ninguém gerou.
    """
    from app.services import orquestrador_shared

    instalar_json(monkeypatch, cliente_que_captura({}, "{}", status=500))

    resultado = await orquestrador_shared.check_clarification("o que faço?")

    assert resultado["sufficient"] is True


# ── Extração de medicamentos ─────────────────────────────────────────────────

def meds_json(*meds: dict) -> str:
    return json.dumps({"medicamentos": list(meds)})


async def test_extract_medications_manda_o_parametro_certo(monkeypatch):
    capturado: dict = {}
    cliente = cliente_que_captura(
        capturado, meds_json({"raw": "AAS 100mg", "normalized": "acido acetilsalicilico"})
    )
    instalar_json(monkeypatch, cliente)

    resultado = await medication_extractor.extract_medications("paciente usa AAS 100mg")

    afirmar_par_modelo_parametro(capturado["corpo"])
    assert capturado["corpo"]["temperature"] == 0
    assert resultado == [{"raw": "AAS 100mg", "normalized": "acido acetilsalicilico"}]


async def test_extract_medications_pede_json_estrito(monkeypatch):
    """
    A API garante a forma: sem cerca de markdown, sem array solto no lugar de
    objeto. O schema precisa estar no modo estrito da OpenAI, que exige todas
    as propriedades em `required` e `additionalProperties: false`.
    """
    capturado: dict = {}
    instalar_json(monkeypatch, cliente_que_captura(capturado, meds_json()))

    await medication_extractor.extract_medications("texto")

    formato = capturado["corpo"]["response_format"]
    assert formato["type"] == "json_schema"
    assert formato["json_schema"]["strict"] is True
    schema = formato["json_schema"]["schema"]
    item = schema["properties"]["medicamentos"]["items"]
    for objeto in (schema, item):
        assert objeto["additionalProperties"] is False
        assert set(objeto["required"]) == set(objeto["properties"])


@pytest.mark.parametrize(
    ("status", "kwargs"),
    [
        (500, {}),
        (200, {"finish_reason": "length", "resposta": '{"medicamentos": [{"raw": "AA'}),
        (200, {"mensagem": {"content": None, "refusal": "não posso ajudar"}}),
        (200, {"resposta": "isto não é json"}),
    ],
    ids=["http-500", "cortada", "recusa", "json-invalido"],
)
async def test_falha_na_extracao_levanta_em_vez_de_virar_lista_vazia(
    monkeypatch, status, kwargs
):
    """
    Lista vazia quer dizer "o texto não cita medicamento". Uma queda da OpenAI
    não pode dizer isso: no PHARMA_CHECK ela virava "preciso de pelo menos 2
    medicamentos", e o médico reformulava uma pergunta que estava certa.
    """
    resposta = kwargs.pop("resposta", "{}")
    instalar_json(monkeypatch, cliente_que_captura({}, resposta, status, **kwargs))

    with pytest.raises(FalhaJSON):
        await medication_extractor.extract_medications("varfarina e AAS")


async def test_falha_na_extracao_nao_vai_para_o_cache(monkeypatch):
    gravados = []

    async def _set(chave, valor, ttl):
        gravados.append(valor)

    monkeypatch.setattr("app.services.cache_service.set_json", _set)
    instalar_json(monkeypatch, cliente_que_captura({}, "{}", 500))

    with pytest.raises(FalhaJSON):
        await medication_extractor.extract_medications("varfarina e AAS")

    assert gravados == []


async def test_extract_from_interaction_manda_o_parametro_certo(monkeypatch):
    """A segunda função do módulo — a que alimenta o PharmaDB."""
    capturado: dict = {}
    cliente = cliente_que_captura(
        capturado,
        meds_json({"raw": "Varfarina", "normalized": "varfarina", "source": "prompt"}),
    )
    instalar_json(monkeypatch, cliente)

    resultado = await medication_extractor.extract_from_interaction("usa varfarina", ["resposta"])

    afirmar_par_modelo_parametro(capturado["corpo"])
    assert capturado["corpo"]["temperature"] == 0
    assert resultado == [{
        "medication_raw": "Varfarina", "medication_normalized": "varfarina", "source": "prompt",
    }]
    item = capturado["corpo"]["response_format"]["json_schema"]["schema"]["properties"][
        "medicamentos"]["items"]
    assert item["properties"]["source"]["enum"] == ["prompt", "response"]


async def test_extract_from_interaction_com_falha_devolve_vazio_sem_cachear(monkeypatch):
    """
    Esta extração é metadado do pós-processamento, que roda num `gather` com
    especialidade e PubMed: levantar derrubaria os três. Ela devolve [] e
    registra, mas não grava a falha no cache, senão a mesma interação ficaria
    sem medicamentos por 24h.
    """
    gravados = []

    async def _set(chave, valor, ttl):
        gravados.append(valor)

    monkeypatch.setattr("app.services.cache_service.set_json", _set)
    instalar_json(monkeypatch, cliente_que_captura({}, "{}", 500))

    assert await medication_extractor.extract_from_interaction("p", ["r"]) == []
    assert gravados == []


async def test_medicamento_duplicado_e_removido(monkeypatch):
    """
    O nome normalizado é a chave que vai ao PharmaDB. Duplicata faria a checagem
    de interação comparar um fármaco com ele mesmo.
    """
    capturado: dict = {}
    cliente = cliente_que_captura(capturado, meds_json(
        {"raw": "AAS", "normalized": "acido acetilsalicilico", "source": "prompt"},
        {"raw": "Aspirina", "normalized": "acido acetilsalicilico", "source": "response"},
    ))
    instalar_json(monkeypatch, cliente)

    resultado = await medication_extractor.extract_from_interaction("p", ["r"])

    assert len(resultado) == 1


async def test_source_invalida_vira_response(monkeypatch):
    """`source` só pode ser 'prompt' ou 'response' — é o que distingue o que o
    médico disse do que o modelo trouxe."""
    capturado: dict = {}
    cliente = cliente_que_captura(capturado, meds_json(
        {"raw": "Dipirona", "normalized": "dipirona", "source": "inventado"},
    ))
    instalar_json(monkeypatch, cliente)

    resultado = await medication_extractor.extract_from_interaction("p", ["r"])

    assert resultado[0]["source"] == "response"


async def test_medicamento_sem_raw_e_descartado(monkeypatch):
    """Sem o nome como o médico escreveu, não há o que mostrar de volta."""
    capturado: dict = {}
    cliente = cliente_que_captura(capturado, meds_json(
        {"raw": "  ", "normalized": "dipirona"},
        {"raw": "Dipirona 500mg", "normalized": "dipirona"},
    ))
    instalar_json(monkeypatch, cliente)

    resultado = await medication_extractor.extract_medications("texto")

    assert len(resultado) == 1
    assert resultado[0]["raw"] == "Dipirona 500mg"
