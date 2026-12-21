"""
Paridade entre `/orquestrador/query` e `/orquestrador/stream`.

Os dois serviços nasceram como cópias um do outro e ja tinham divergido — a mais
cara sendo o atalho de saudacao, que existia so no streaming. No `/query`, a
triagem devolvendo OFF_TOPIC levava a `MODE_MODEL_MAP["OFF_TOPIC"]`, que
estourava KeyError: o médico dizia "bom dia" e recebia erro interno.

Estes testes travam o que agora é compartilhado. Se voltarem a divergir, falham
aqui e não em produção.
"""

import pathlib

import pytest

from app.services import orquestrador_service, orquestrador_shared, orquestrador_stream_service
from app.services.orquestrador_modes import (
    MODE_MODEL_MAP,
    VALID_MODES,
    OrquestradorMode,
)
from app.services.orquestrador_shared import make_title

# ── Modos ────────────────────────────────────────────────────────────────────

def test_todo_modo_valido_tem_roteamento_declarado():
    """Um modo sem entrada no mapa e um KeyError esperando o usuario certo."""
    faltando = VALID_MODES - MODE_MODEL_MAP.keys()
    assert not faltando, f"Modos sem entrada em MODE_MODEL_MAP: {faltando}"


def test_off_topic_nao_roteia_para_modelo():
    # OFF_TOPIC e atendido por atalho local; ter um modelo aqui significaria
    # gastar chamada de LLM para responder "bom dia".
    assert MODE_MODEL_MAP[OrquestradorMode.OFF_TOPIC] is None


def test_modos_pharma_nao_roteiam_para_modelo():
    for modo in ("PHARMA_CHECK", "PHARMA_BULA", "PHARMA_RECEITA", "PHARMA_GENERICO"):
        assert MODE_MODEL_MAP[modo] is None


def test_os_dois_servicos_usam_o_mesmo_mapa_de_modelo():
    """Antes eram dois dicionarios literais, e ja diferiam entre si."""
    assert orquestrador_service.MODE_MODEL_MAP is orquestrador_stream_service.MODE_MODEL_MAP


def test_os_dois_servicos_usam_a_mesma_temperatura():
    assert (
        orquestrador_service.MODE_TEMPERATURE_MAP
        is orquestrador_stream_service.MODE_TEMPERATURE_MAP
    )


def test_enum_e_a_lista_de_modos_validos_nao_divergem():
    assert VALID_MODES == {m.value for m in OrquestradorMode}


# A montagem de contexto (antes `build_enriched_prompt`, hoje turnos com
# orçamento de tokens) tem casa própria em tests/test_contexto.py.


# ── Titulo ───────────────────────────────────────────────────────────────────

def test_titulo_ignora_prefixo_de_imagem():
    # Sem isto a conversa se chamaria "[Imagem: exame.png]".
    assert make_title("[Imagem: exame.png]\n\nlaudo de tomografia") == "laudo de tomografia"


def test_titulo_ignora_texto_de_arquivo_anexado():
    assert make_title("[Arquivo: a.pdf]\nconteudo\n\n---\n\npergunta real") == "pergunta real"


def test_titulo_longo_e_truncado_com_reticencias():
    titulo = make_title("a" * 200)
    assert len(titulo) == 103
    assert titulo.endswith("...")


# ── Saudacao ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_saudacao_no_query_nao_estoura_keyerror(db, user):
    """A regressao: antes disto, "bom dia" no /query virava erro interno."""
    servico = orquestrador_service.OrquestradorService(db=db, user_id=user.id)
    resposta = await servico.query(prompt="bom dia")

    assert resposta["status"] == "ok"
    assert resposta["mode"] == "OFF_TOPIC"
    assert resposta["model_used"] == "off_topic_shortcut"
    assert resposta["cost_usd"] == 0.0


@pytest.mark.asyncio
async def test_saudacao_no_query_nao_gasta_chamada_de_modelo(db, user, monkeypatch):
    """Responder "oi" com um LLM e custo puro."""
    def explode(*args, **kwargs):
        raise AssertionError("nenhum provider deveria ser chamado numa saudacao")

    monkeypatch.setattr(orquestrador_service, "get_provider_by_type", explode)
    # A triagem vive em `orquestrador_shared` desde que os dois caminhos
    # passaram a compartilhar o roteamento.
    monkeypatch.setattr(orquestrador_shared, "triage", explode)

    servico = orquestrador_service.OrquestradorService(db=db, user_id=user.id)
    resposta = await servico.query(prompt="olá")

    assert resposta["mode"] == "OFF_TOPIC"


@pytest.mark.asyncio
async def test_saudacao_responde_o_mesmo_texto_nos_dois_caminhos(db, user):
    """O médico nao deve receber respostas diferentes por causa do transporte."""
    from app.services.orquestrador_modes import GREETING_REPLY

    servico = orquestrador_service.OrquestradorService(db=db, user_id=user.id)
    resposta = await servico.query(prompt="bom dia")

    assert resposta["response_text"] == GREETING_REPLY


@pytest.mark.asyncio
async def test_saudacao_entra_no_historico(db, user):
    servico = orquestrador_service.OrquestradorService(db=db, user_id=user.id)
    resposta = await servico.query(prompt="oi")

    assert resposta["conversation_id"]
    assert resposta["interaction_id"]


# ── Roteamento ───────────────────────────────────────────────────────────────
# O bloco de triagem/roteamento era o mesmo código escrito duas vezes, com os
# limiares (0.7 e PHARMA_CHECK_MIN_CONFIDENCE) como literais em cada arquivo.
# JÁ TINHA DIVERGIDO: na mesma situação de confiança baixa, o `/query` dizia
# "Preciso de um pouco mais de aprofundamento PARA TE INDICAR O AGENTE CORRETO"
# e o `/stream` dizia só "Preciso de um pouco mais de aprofundamento" — mesma
# pergunta, resposta diferente conforme o transporte.


@pytest.mark.asyncio
async def test_modo_explicito_dispensa_triagem():
    """Se o frontend já escolheu o agente, gastar uma chamada de LLM é desperdício."""
    decisao = await orquestrador_shared.decidir_rota("qualquer coisa", "QUICK_SEARCH", False)
    assert decisao.mode == "QUICK_SEARCH"
    assert decisao.confidence == 1.0
    assert decisao.precisa_refinar is False


@pytest.mark.asyncio
async def test_confianca_baixa_pede_reformulacao(monkeypatch):
    async def _triagem(_):
        return {"mode": "CLINICAL_REASONING", "confidence": 0.4}

    monkeypatch.setattr(orquestrador_shared, "triage", _triagem)
    decisao = await orquestrador_shared.decidir_rota("hmm", None, False)

    assert decisao.precisa_refinar is True


@pytest.mark.asyncio
async def test_triagem_que_falhou_responde_em_busca_rapida_sem_pedir_reformulacao(monkeypatch):
    """C18 (plano-correcoes-2): OpenAI fora do ar não é pergunta vaga."""
    async def _triagem(_):
        return {"mode": "QUICK_SEARCH", "confidence": 0.0, "falhou": True}

    monkeypatch.setattr(orquestrador_shared, "triage", _triagem)
    decisao = await orquestrador_shared.decidir_rota("dose de amoxicilina em otite", None, False)

    assert decisao.precisa_refinar is False
    assert decisao.mode == "QUICK_SEARCH"


@pytest.mark.asyncio
async def test_openai_fora_do_ar_a_pergunta_segue_em_busca_rapida(monkeypatch):
    """De ponta a ponta na triagem real: erro HTTP na OpenAI → QUICK_SEARCH."""
    from app.services import triage_service

    class _ForaDoAr:
        async def post(self, *a, **kw):
            raise ConnectionError("OpenAI fora do ar")

    async def _sem_cache(*_a, **_kw):
        return None

    from app.services.integracoes import openai_json

    monkeypatch.setattr(openai_json, "get_client", lambda: _ForaDoAr())
    monkeypatch.setattr(triage_service.cache_service, "get_json", _sem_cache)
    monkeypatch.setattr(triage_service.cache_service, "set_json", _sem_cache)

    decisao = await orquestrador_shared.decidir_rota("dose de amoxicilina em otite", None, False)

    assert decisao.precisa_refinar is False
    assert decisao.mode == "QUICK_SEARCH"


@pytest.mark.asyncio
async def test_pharma_check_explicito_ignora_o_gate_de_confianca(monkeypatch):
    """O usuário já escolheu o modo — a triagem serve só para achar o sub-modo."""
    async def _triagem(_):
        return {"mode": "PHARMA_BULA", "confidence": 0.3}

    monkeypatch.setattr(orquestrador_shared, "triage", _triagem)
    decisao = await orquestrador_shared.decidir_rota("bula de losartana", "PHARMA_CHECK", False)

    assert decisao.precisa_refinar is False


@pytest.mark.asyncio
async def test_submodo_pharma_inseguro_cai_para_busca_rapida(monkeypatch):
    """Responder a bula errada é pior do que responder de forma genérica."""
    async def _triagem(_):
        return {"mode": "PHARMA_BULA", "confidence": 0.8}

    monkeypatch.setattr(orquestrador_shared, "triage", _triagem)
    decisao = await orquestrador_shared.decidir_rota("algo sobre remédio", None, False)

    assert decisao.mode == "QUICK_SEARCH"


@pytest.mark.asyncio
async def test_anexo_promove_raciocinio_clinico_para_leitura_de_exame():
    """A triagem só vê o TEXTO e não sabe que veio anexo.

    "O que você acha disso?" com uma tomografia junto e a mesma frase sem anexo
    pedem modos diferentes — a promoção acontece aqui, não lá.
    """
    decisao = await orquestrador_shared.decidir_rota("o que você acha", "CLINICAL_REASONING", True)
    assert decisao.mode == "EXAM_REVIEW"


@pytest.mark.asyncio
async def test_anexo_nao_promove_produtividade():
    """Anexar um documento e pedir "resuma isto" continua sendo produtividade."""
    decisao = await orquestrador_shared.decidir_rota("resuma isto", "PRODUCTIVITY", True)
    assert decisao.mode == "PRODUCTIVITY"


def test_os_dois_servicos_pedem_reformulacao_com_o_mesmo_texto():
    """A divergência que este bloco veio consertar.

    Um texto por transporte significa que o médico recebe respostas diferentes
    para a mesma pergunta, dependendo de o frontend ter pedido streaming.
    """
    assert (
        orquestrador_service.MENSAGEM_PRECISA_REFINAR
        is orquestrador_stream_service.MENSAGEM_PRECISA_REFINAR
    )


def test_o_limiar_de_confianca_existe_num_lugar_so():
    """Estava como literal `0.7` nos dois arquivos."""
    from app.services.orquestrador_shared import CONFIANCA_MINIMA_TRIAGEM

    assert 0 < CONFIANCA_MINIMA_TRIAGEM < 1
    for fonte in ("orquestrador_service", "orquestrador_stream_service"):
        caminho = pathlib.Path("app/services") / f"{fonte}.py"
        assert "0.7" not in caminho.read_text(encoding="utf-8"), (
            f"{fonte} voltou a ter o limiar escrito à mão"
        )


# ── Anexo no meio da conversa ────────────────────────────────────────────────
# O médico está discutindo um caso, anexa um exame e escreve "e esse aqui?".
# Sem modo explícito na UI, a triagem lê quatro palavras SEM o anexo e sem o
# histórico, e devolve QUICK_SEARCH — que roteia para um modelo SEM VISÃO.
# O exame nunca chega ao modelo, e o médico recebe uma resposta confiante
# construída sobre um exame que ele viu na tela e o modelo não.


@pytest.mark.asyncio
async def test_anexo_sem_modo_explicito_nao_cai_em_modelo_cego(monkeypatch):
    """O caso real: anexo no meio da conversa, sem modo escolhido na UI.

    A triagem classifica o texto curto como busca rápida. Sem tratamento, o
    roteamento manda um exame para um modelo que não enxerga imagem.
    """
    async def _triagem(_):
        return {"mode": "QUICK_SEARCH", "confidence": 0.95}

    monkeypatch.setattr(orquestrador_shared, "triage", _triagem)
    decisao = await orquestrador_shared.decidir_rota("e esse aqui?", None, True)

    assert decisao.mode == "EXAM_REVIEW", (
        "anexo sem modo explícito caiu em "
        f"{decisao.mode}, que não garante visão"
    )


@pytest.mark.asyncio
async def test_anexo_com_confianca_baixa_nao_pede_reformulacao(monkeypatch):
    """"E esse aqui?" é vago como TEXTO, mas o anexo é a informação que falta.

    Pedir reformulação de uma mensagem que já veio com um exame anexado manda
    o médico reescrever uma pergunta que estava completa.
    """
    async def _triagem(_):
        return {"mode": "CLINICAL_REASONING", "confidence": 0.3}

    monkeypatch.setattr(orquestrador_shared, "triage", _triagem)
    decisao = await orquestrador_shared.decidir_rota("e esse aqui?", None, True)

    assert decisao.precisa_refinar is False
    assert decisao.mode == "EXAM_REVIEW"


# ── O exame sobrevive ao fallback ────────────────────────────────────────────
# `MODES_REQUIRING_VISION` existia com um comentário afirmando que cair num
# modelo cego "devolveria uma leitura de exame feita sem o exame" — mas a
# constante não era lida por ninguém, e as duas cadeias de fallback chamavam
# `provider.complete` SEM `image_content`. A garantia estava documentada e não
# implementada: quando o modelo primário falhava, a imagem ficava para trás e o
# secundário respondia sobre um exame que nunca viu.


class _ProviderQueCapturaImagem:
    """Registra o que recebeu, para provar que a imagem atravessou o fallback."""

    def __init__(self):
        self.image_content = "NUNCA CHAMADO"

    async def complete(self, model_id, prompt, **kwargs):
        self.image_content = kwargs.get("image_content")

        class _R:
            text = "ok"
            tokens_in = 1
            tokens_out = 1
        return _R()


IMAGEM = [{"base64": "x", "media_type": "image/png", "file_name": "tc.png"}]


@pytest.mark.asyncio
async def test_fallback_do_query_nao_perde_a_imagem(monkeypatch):
    capturador = _ProviderQueCapturaImagem()

    class _Pricing:
        provider_type = "anthropic"

    async def _execute(_query):
        class _Res:
            def scalar_one_or_none(self):
                return _Pricing()
        return _Res()

    monkeypatch.setattr(
        orquestrador_service, "get_provider_by_type", lambda _t: capturador
    )

    servico = orquestrador_service.OrquestradorService.__new__(
        orquestrador_service.OrquestradorService
    )
    servico.db = type("DB", (), {"execute": staticmethod(_execute)})()

    await servico._try_fallback(
        "EXAM_REVIEW", "leia o exame", "sys", "erro original", image_content=IMAGEM
    )

    assert capturador.image_content == IMAGEM, (
        "o fallback do /query chamou o modelo secundário sem a imagem"
    )


@pytest.mark.asyncio
async def test_fallback_do_stream_nao_perde_a_imagem(monkeypatch):
    capturador = _ProviderQueCapturaImagem()

    class _Pricing:
        provider_type = "anthropic"

    async def _pricing(_db, _model):
        return _Pricing()

    monkeypatch.setattr(orquestrador_stream_service, "get_model_pricing", _pricing)
    monkeypatch.setattr(
        orquestrador_stream_service, "get_provider_by_type", lambda _t: capturador
    )

    servico = orquestrador_stream_service.OrquestradorStreamService.__new__(
        orquestrador_stream_service.OrquestradorStreamService
    )

    class SessaoQueSoComita:
        """`_fallback_complete` solta a conexão (commit) antes de esperar o modelo."""

        async def commit(self):
            return None

    await servico._fallback_complete(
        SessaoQueSoComita(), "EXAM_REVIEW", "leia o exame", "sys", image_content=IMAGEM
    )

    assert capturador.image_content == IMAGEM, (
        "o fallback do /stream chamou o modelo secundário sem a imagem"
    )


# ── Custo entra no medidor semanal nos DOIS caminhos ─────────────────────────
# O quarto bug desta família: `record_cost` existia só no `/stream`. Como
# `check_limit` é chamado nos dois endpoints e lê o contador que só um deles
# incrementava, um beta_user consumindo pelo `/query` — o caminho de todos os
# modos PharmaDB — nunca batia o limite semanal. O custo ficava na auditoria
# (`interaction.token_cost_usd`) e fora do medidor.


def test_os_dois_caminhos_registram_custo_no_medidor_semanal():
    """`check_limit` lê o que `record_cost` escreve. Um caminho que cobra sem
    registrar torna o limite inaplicável — e a divergência só aparece na fatura.
    """
    for modulo in ("orquestrador_service", "orquestrador_stream_service"):
        fonte = (pathlib.Path(__file__).resolve().parents[1] / "app" / "services" / f"{modulo}.py").read_text(encoding="utf-8")
        assert "await record_cost(" in fonte, (
            f"{modulo} calcula custo mas não o soma ao medidor semanal"
        )


def test_todo_produtor_de_custo_registra():
    """Varredura mais ampla: qualquer serviço que calcule custo tem de somá-lo.

    Pega o caso de um serviço NOVO que copie o cálculo e esqueça o registro —
    que foi exatamente como o `/query` ficou para trás.
    """
    raiz = pathlib.Path(__file__).resolve().parents[1] / "app"
    faltando: list[str] = []
    for arquivo in raiz.rglob("*.py"):
        texto = arquivo.read_text(encoding="utf-8")
        # `calculate_cost` é o cálculo; `record_cost` é o registro no medidor.
        if "await calculate_cost(" in texto and "record_cost" not in texto:
            faltando.append(str(arquivo.relative_to(raiz)))

    assert not faltando, (
        "serviço calcula custo sem registrar no medidor semanal: " + ", ".join(faltando)
    )


# ── O pós-processamento vive num lugar só ────────────────────────────────────
# Eram ~45 linhas idênticas nos dois serviços: o `gather` de especialidade,
# medicamentos e PubMed, mais os três laços de persistência. É a forma exata
# dos quatro bugs de divergência que este projeto já teve — alguém corrige um
# campo de um lado e o outro caminho segue gravando dado diferente para a
# mesma interação.


def test_os_dois_caminhos_usam_o_pos_processamento_compartilhado():
    for modulo in ("orquestrador_service", "orquestrador_stream_service"):
        fonte = (pathlib.Path(__file__).resolve().parents[1] / "app" / "services" / f"{modulo}.py").read_text(encoding="utf-8")
        assert "pos_processar_interacao(" in fonte, f"{modulo} não usa o shared"


def test_a_persistencia_do_pos_processamento_nao_voltou_a_ser_duplicada():
    """Trava a extração: se alguém recolar os laços de persistência num dos
    serviços, a divergência volta a ser possível."""
    for modulo in ("orquestrador_service", "orquestrador_stream_service"):
        fonte = (pathlib.Path(__file__).resolve().parents[1] / "app" / "services" / f"{modulo}.py").read_text(encoding="utf-8")
        assert "PubmedValidation(" not in fonte, (
            f"{modulo} voltou a persistir PubmedValidation por conta própria"
        )
        assert "InteractionMedication(" not in fonte, (
            f"{modulo} voltou a persistir InteractionMedication por conta própria"
        )
