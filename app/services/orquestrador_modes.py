"""
Modos do Orquestrador — definição única.

Antes isto vivia replicado em quatro lugares: `triage_service` (VALID_MODES),
`orquestrador_service` e `orquestrador_stream_service` (um jogo de mapas cada) e
`core/prompts` (um terceiro mapa modo→prompt). Acrescentar um modo exigia achar
os quatro, e esquecer um deles falhava em runtime, não no import.
"""

from dataclasses import dataclass
from enum import StrEnum


class OrquestradorMode(StrEnum):
    """Modos que a triagem pode devolver e que a API aceita explicitamente."""

    QUICK_SEARCH = "QUICK_SEARCH"
    CLINICAL_REASONING = "CLINICAL_REASONING"
    PHARMA_CHECK = "PHARMA_CHECK"
    PHARMA_BULA = "PHARMA_BULA"
    PHARMA_RECEITA = "PHARMA_RECEITA"
    PHARMA_GENERICO = "PHARMA_GENERICO"
    PRODUCTIVITY = "PRODUCTIVITY"
    # Discussão de exames anexados (laudo em PDF, imagem, laboratorial em
    # documento). Exige modelo com visão — ver MODES_REQUIRING_VISION.
    EXAM_REVIEW = "EXAM_REVIEW"
    # Consulta a bases de dados públicas brasileiras (DATASUS, CNES, ANVISA,
    # InfoDengue, IBGE...) via ferramenta Data Ocean da Maritaca. NÃO é
    # escolhido pela triagem: o médico o seleciona na interface — ver
    # `decidir_rota` e o comentário em MODOS_NAO_TRIADOS.
    DATA_OCEAN = "DATA_OCEAN"
    # Conversa sobre um estudo do Radar 360 (botão Kortex da notícia). NÃO é
    # escolhido pela triagem: só chega com `noticia_id`, que traz o abstract
    # para o contexto — sem ele, o modo responderia sobre um estudo que não viu.
    NOTICIA = "NOTICIA"
    # Saudação / mensagem sem conteúdo clínico. Atendido por atalho local,
    # sem gastar chamada de modelo.
    OFF_TOPIC = "OFF_TOPIC"


VALID_MODES: frozenset[str] = frozenset(m.value for m in OrquestradorMode)

PHARMA_MODES: frozenset[str] = frozenset({
    OrquestradorMode.PHARMA_CHECK,
    OrquestradorMode.PHARMA_BULA,
    OrquestradorMode.PHARMA_RECEITA,
    OrquestradorMode.PHARMA_GENERICO,
})

# Modos que consultam o cache semântico. Estava escrito como literal em
# `orquestrador_service` e `orquestrador_stream_service` — as duas cópias que
# este módulo existe para evitar —, e agora também é lido pela vigilância, que
# mede a taxa de acerto do cache. Se a medição usasse a própria lista, ela
# poderia continuar dizendo "o cache está saudável" depois de alguém mudar
# quais modos o consultam.
#
# `EXAM_REVIEW` fica de fora de propósito: a pergunta vem acompanhada de um
# exame específico de um paciente, e nada ali é reaproveitável entre usuários.
# `DATA_OCEAN` também fica de fora, por motivo diferente do EXAM_REVIEW: as
# respostas dele são reaproveitáveis entre usuários, mas não ENTRE DIAS. Um
# alerta epidemiológico, o número de leitos livres ou a cobertura vacinal
# mudam; servir do cache entregaria um número velho com cara de atual, que é
# pior do que não ter o recurso — o médico não teria como perceber.
MODOS_CACHEAVEIS: frozenset[str] = frozenset({
    OrquestradorMode.QUICK_SEARCH,
    OrquestradorMode.CLINICAL_REASONING,
})

# Modos que a TRIAGEM nunca deve devolver — só chegam por escolha explícita
# do médico na interface.
#
# `DATA_OCEAN` está aqui porque é lento (fluxo agêntico de dezenas de segundos)
# e cobrado por uso de ferramenta. Deixar a triagem escolhê-lo significaria
# mandar uma pergunta clínica comum para um caminho caro e demorado por causa
# de uma classificação errada — e a triagem lê só o texto, sem contexto: ela
# já erra com mensagens curtas (foi o que motivou a correção do EXAM_REVIEW).
# Quando o médico escolhe, ele sabe o que está pedindo e a espera se justifica.
#
# A defesa real está em `decidir_rota`, que descarta o modo se a triagem o
# devolver mesmo assim; esta lista é o registro de QUAIS modos têm essa regra.
#
# `NOTICIA` está aqui porque depende do estudo no contexto: escolhido pela
# triagem numa pergunta solta, ele discutiria "o estudo" sem estudo nenhum.
MODOS_NAO_TRIADOS: frozenset[str] = frozenset({OrquestradorMode.DATA_OCEAN, OrquestradorMode.NOTICIA})

# Threshold mínimo de confiança para acionar o PharmaDB.
PHARMA_CHECK_MIN_CONFIDENCE = 0.90

# Modos atendidos por PharmaDB (sem LLM) mapeiam para None: o roteamento por
# modelo não se aplica a eles.
MODE_MODEL_MAP: dict[str, str | None] = {
    OrquestradorMode.QUICK_SEARCH: "sonar-pro",
    # Sonnet 5.5 desde 2026-12-23: com o esforço explícito (C38) ganhou do
    # Sonnet 5 na avaliação clínica, 21/22 contra 17/22 no rápido (duas rodadas)
    # e 21/22 contra 19/22 no detalhado. Recusa: ver `FALLBACK_DE_RECUSA`.
    OrquestradorMode.CLINICAL_REASONING: "claude-sonnet-5-5",
    OrquestradorMode.PRODUCTIVITY: "gpt-5.4-nano",
    OrquestradorMode.EXAM_REVIEW: "claude-sonnet-5-5",
    # `sabia-4-thinking`: a ferramenta Data Ocean só existe nos modelos
    # `sabia-4*` (a API devolve 400 nos demais), e a variante `thinking` é a
    # que raciocina sobre quais bases cruzar.
    OrquestradorMode.DATA_OCEAN: "sabia-4-thinking",
    # O mesmo modelo do raciocínio clínico: discutir um estudo é clínico, e o
    # modelo do Produtividade (nano) não lê evidência com o rigor necessário.
    OrquestradorMode.NOTICIA: "claude-sonnet-5-5",
    OrquestradorMode.PHARMA_CHECK: None,
    OrquestradorMode.PHARMA_BULA: None,
    OrquestradorMode.PHARMA_RECEITA: None,
    OrquestradorMode.PHARMA_GENERICO: None,
    OrquestradorMode.OFF_TOPIC: None,
}

# temperature=0 para modos clínicos garante respostas consistentes e reproduzíveis.
#
# ATENÇÃO: a partir do Sonnet 5 a API removeu `temperature` e um payload que o
# inclua volta 400. Este mapa continua sendo a intenção declarada por modo, mas
# quem decide se o parâmetro CHEGA ao provider é
# `AnthropicProvider._supports_temperature`. Não remova o filtro de lá achando
# que o valor daqui é inofensivo — ele quebra o modo clínico inteiro.
MODE_TEMPERATURE_MAP: dict[str, float] = {
    OrquestradorMode.QUICK_SEARCH: 0.0,
    OrquestradorMode.CLINICAL_REASONING: 0.0,
    OrquestradorMode.PRODUCTIVITY: 0.7,
    # Leitura de exame é descrição de achados, não geração criativa.
    OrquestradorMode.EXAM_REVIEW: 0.0,
    # Resposta ancorada em números consultados na hora: não há o que inventar.
    OrquestradorMode.DATA_OCEAN: 0.0,
    OrquestradorMode.NOTICIA: 0.0,
}

# Modos que só funcionam com um modelo capaz de ver a imagem. Rotear um deles
# para Perplexity, por exemplo, entregaria ao médico uma discussão de exame
# baseada só na descrição textual gerada por outro modelo — sem que ele saiba.
MODES_REQUIRING_VISION: frozenset[str] = frozenset({OrquestradorMode.EXAM_REVIEW})

# Teto do toggle Rápido/Detalhado nos modelos SEM parâmetro de esforço (sonar,
# gpt-5.4, sabiá): ali o teto é o único controle de tamanho.
EFFORT_MAX_TOKENS: dict[str, int] = {
    "rápido": 700,
    "detalhado": 4096,
}

PREFIXO_RAPIDO = "Responda de forma direta e concisa, foco nos pontos essenciais.\n\n"

# C38: nos modelos com `output_config.effort` (Claude 5 em diante), o toggle vira
# o esforço do modelo. O Sonnet 5 sem `thinking` pensa em esforço alto, e o
# `max_tokens` conta o raciocínio junto com o texto: os 700 tokens do rápido
# viravam resposta cortada. Aqui o teto é só rede de segurança.
MODELOS_COM_ESFORCO = (
    "claude-sonnet-5",
    "claude-opus-5",
    "claude-opus-4-7",
    "claude-opus-4-8",
    "claude-fable-5",
    "claude-mythos-5",
)
ESFORCO_DO_MODELO: dict[str, str] = {"rápido": "low", "detalhado": "high"}
TETO_COM_ESFORCO: dict[str, int] = {"rápido": 4096, "detalhado": 8192}


@dataclass(frozen=True)
class ParametrosDoEsforco:
    """O que o toggle Rápido/Detalhado muda numa chamada de modelo.

    Um lugar só para o stream e para as avaliações (`tests/evals`): a avaliação
    que não monta a chamada como a produção mede outra coisa.
    """

    max_tokens: int
    prefixo_do_prompt: str = ""
    # `output_config.effort`; None nos modelos que não o aceitam.
    esforco_do_modelo: str | None = None


def parametros_do_esforco(effort: str, model_id: str | None) -> ParametrosDoEsforco:
    prefixo = PREFIXO_RAPIDO if effort == "rápido" else ""
    if model_id and model_id.startswith(MODELOS_COM_ESFORCO):
        return ParametrosDoEsforco(
            max_tokens=TETO_COM_ESFORCO.get(effort, TETO_COM_ESFORCO["detalhado"]),
            prefixo_do_prompt=prefixo,
            esforco_do_modelo=ESFORCO_DO_MODELO.get(effort, ESFORCO_DO_MODELO["detalhado"]),
        )
    return ParametrosDoEsforco(max_tokens=EFFORT_MAX_TOKENS.get(effort, 4096), prefixo_do_prompt=prefixo)

# Cadeia de fallback por modo, usada quando o provider primário falha.
# `DATA_OCEAN` NÃO tem fallback, e a ausência é a decisão.
#
# Nenhum outro modelo consulta as bases brasileiras: cair para o Claude ou o
# GPT devolveria uma resposta plausível, fluente e SEM DADO NENHUM — construída
# da memória de treino, com números possivelmente inventados, no lugar de uma
# consulta ao DATASUS. O médico veria uma resposta com a mesma aparência da
# verdadeira. Falhar visivelmente é melhor.
FALLBACK_MODELS: dict[str, list[str]] = {
    OrquestradorMode.QUICK_SEARCH: ["gemini-2.5-flash"],
    OrquestradorMode.CLINICAL_REASONING: ["gpt-4o", "gemini-2.5-flash"],
    OrquestradorMode.PRODUCTIVITY: ["gemini-2.5-flash"],
    # Todos com visão — cair num modelo cego aqui devolveria uma leitura de
    # exame feita sem o exame.
    OrquestradorMode.EXAM_REVIEW: ["gpt-4o", "gemini-2.5-flash"],
    # Os do raciocínio clínico. O estudo vai junto na mensagem, então o
    # fallback responde com o mesmo abstract à frente.
    OrquestradorMode.NOTICIA: ["gpt-4o", "gemini-2.5-flash"],
}

# Recusa (`stop_reason: "refusal"`, HTTP 200). O Sonnet 5.5 recusa em mais
# categorias que o Sonnet 5, e `general_harms` pega pergunta benigna às vezes. O
# fallback do servidor da Anthropic só repete `cyber` e `frontier_llm`, que não
# são as de uma pergunta clínica, então a repetição é nossa: recusa ANTES de
# qualquer texto vai para o modelo daqui. Recusa no meio do texto não repete (o
# começo já foi para a tela); nos dois casos sem resposta, o médico lê o aviso.
FALLBACK_DE_RECUSA: dict[str, str] = {"claude-sonnet-5-5": "claude-sonnet-5"}

AVISO_RECUSA = (
    "\n\n> ⚠️ O modelo de IA interrompeu esta resposta pelo filtro de segurança "
    "dele. Se for uma dúvida clínica, reformule com o contexto do caso."
)

# Modos que um anexo promove a EXAM_REVIEW. `QUICK_SEARCH` está aqui porque é
# o que a triagem devolve para "e esse aqui?" — texto curto que só faz sentido
# junto do exame anexado — e roteá-lo mandaria o exame a um modelo cego.
_MODOS_PROMOVIVEIS_POR_ANEXO: frozenset[str] = frozenset({
    OrquestradorMode.CLINICAL_REASONING,
    OrquestradorMode.QUICK_SEARCH,
})


def upgrade_mode_for_attachments(mode: str | None, tem_anexos: bool) -> str | None:
    """
    Promove CLINICAL_REASONING para EXAM_REVIEW quando há exame anexado.

    Por que não deixar a triagem escolher EXAM_REVIEW: ela só vê o TEXTO da
    pergunta e não sabe se veio anexo. "O que você acha disso?" com uma
    tomografia junto e a mesma frase sem anexo pedem modos diferentes, e a
    triagem não tem como distinguir.

    Por que não a partir de PRODUCTIVITY: anexar um documento e pedir "resuma
    isto" é produtividade, e continua sendo. O mesmo vale para os modos de
    pharma, onde o anexo costuma ser uma receita a transcrever, não um exame.

    QUICK_SEARCH TAMBÉM promove, e este é o caso que mais aparece na prática.
    No meio de uma discussão, o médico anexa um exame e escreve "e esse aqui?".
    A triagem lê quatro palavras sem ver o anexo, classifica como busca rápida
    — e QUICK_SEARCH roteia para um modelo SEM VISÃO (`sonar-pro`). O exame
    nunca chegava ao modelo, que respondia com confiança sobre um exame que o
    médico via na tela e ele não. Um anexo somado a uma pergunta curta não é
    busca rápida: é leitura de exame com a pergunta encurtada pelo contexto.

    Um modo explícito vindo da interface nunca é promovido: se o médico
    escolheu, ele mandou.
    """
    if not tem_anexos:
        return mode
    if mode in _MODOS_PROMOVIVEIS_POR_ANEXO:
        return OrquestradorMode.EXAM_REVIEW.value
    return mode


# Resposta do atalho de saudação. Constante porque `/query` e `/stream`
# precisam devolver exatamente a mesma coisa.
GREETING_REPLY = (
    "Olá! Sou o assistente do Médico 360. Pode me perguntar sobre posologia, "
    "protocolos, interações medicamentosas ou descrever um caso clínico que eu ajudo."
)
