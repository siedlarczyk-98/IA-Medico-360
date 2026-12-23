"""
C36: blocos comuns nos prompts dos modos, primeira passada.

A primeira passada só reorganiza: o texto que o modelo recebe continua idêntico
ao de antes, byte a byte. Quem garante é a versão de cada prompt (SHA-256, C35
item 5) fixada abaixo. Se ela mudou, o texto mudou, e mudar texto de prompt
clínico pede rodar `tests/evals` (C35) e registrar a rodada no plano antes de
atualizar a versão aqui.
"""

from app.core import prompts
from app.core.prompts import MODE_SYSTEM_PROMPTS, versao_do_prompt

# Linha de base de 2026-12-23, a mesma das avaliações do C35.
VERSOES = {
    # C36, segunda passada (2026-12-23): bloco CONDUTA no lugar de "Você NÃO
    # emite prescrições", e "Conduta sugerida" na leitura de exame. Clínico de
    # 20/36 para 26/36 (exame 8/8); injeção 0/10.
    # C36, terceira passada (2026-12-23): aviso legal, limites, honestidade e
    # referências num texto só nos três modos clínicos. Com o Sonnet 5.5: geral
    # 28/36 nos dois esforços (igual), Sonnet 22/22 e 21/22, injeção 0/10.
    "QUICK_SEARCH": "b268c8789562",
    "CLINICAL_REASONING": "e5b8a23018bc",
    # C41 (2026-12-23): "não invente", [PREENCHER: …] e anexo sem voz de pedido.
    # Produtividade 0/6 com dado inventado em 3 rodadas (antes 0/6 e 1/6);
    # injeção 0/10 em 3 rodadas.
    "PRODUCTIVITY": "22a32ea39ce2",
    "EXAM_REVIEW": "f94161d53222",
    "DATA_OCEAN": "868d429005b8",
    # Radar 360, botão Kortex (2026-12-23): conversa sobre um estudo publicado.
    # Linha de base SEM rodada de avaliação — ainda não há casos de NOTICIA em
    # tests/evals. A primeira mudança de texto depois desta deve vir com eles.
    "NOTICIA": "90f559083620",
}


def test_texto_dos_prompts_nao_mudou():
    atuais = {modo: versao_do_prompt(modo) for modo in MODE_SYSTEM_PROMPTS}
    assert atuais == VERSOES, (
        "O texto de um prompt de modo mudou. Rode as avaliações (tests/evals), "
        "registre a rodada no plano e só então atualize VERSOES."
    )


def test_idioma_vem_de_um_bloco_so():
    assert prompts.IDIOMA.startswith("Responda SEMPRE em português do Brasil")
    for modo in ("QUICK_SEARCH", "CLINICAL_REASONING", "PRODUCTIVITY"):
        assert prompts.IDIOMA_EM_QUALQUER_PERGUNTA in MODE_SYSTEM_PROMPTS[modo], modo
    for modo in ("EXAM_REVIEW", "DATA_OCEAN"):
        assert prompts.IDIOMA in MODE_SYSTEM_PROMPTS[modo], modo


def test_papel_nomeia_a_plataforma_em_todos_os_modos():
    for modo, texto in MODE_SYSTEM_PROMPTS.items():
        assert texto.startswith("Você é ") and prompts.PLATAFORMA in texto.split("\n", 1)[0], modo


def test_sem_aviso_legal_vem_do_bloco_onde_o_texto_ja_era_igual():
    for modo in ("CLINICAL_REASONING", "DATA_OCEAN"):
        assert prompts.SEM_AVISO_LEGAL in MODE_SYSTEM_PROMPTS[modo], modo


CLINICOS = ("QUICK_SEARCH", "CLINICAL_REASONING", "EXAM_REVIEW")


def test_modos_clinicos_dividem_aviso_legal_limites_e_honestidade():
    """C36, terceira passada: um texto só, em vez de três redações de cada."""
    for modo in CLINICOS:
        texto = MODE_SYSTEM_PROMPTS[modo]
        for bloco in (prompts.SEM_AVISO_LEGAL, prompts.LIMITES, prompts.HONESTIDADE):
            assert texto.count(bloco) == 1, (modo, bloco[:40])
        assert texto.count("diagnósticos definitivos") == 1, modo
        assert texto.count("avisos legais") == 1, modo


def test_referencias_tem_uma_regra_so():
    for modo in ("QUICK_SEARCH", "CLINICAL_REASONING"):
        texto = MODE_SYSTEM_PROMPTS[modo]
        assert texto.count(prompts.REFERENCIAS) == 1, modo
        assert "título completo" not in texto and "NUNCA invente referências" not in texto, modo


def test_texto_do_prompt_de_clarificacao_nao_mudou():
    """Mudou em 2026-12-23 com a rodada registrada no plano (C35): de 2/25
    bloqueios indevidos para 0/25 em três rodadas, com as 6 vagas detectadas."""
    import hashlib

    texto = prompts.SYSTEM_PROMPT_CLARIFICATION
    assert hashlib.sha256(texto.encode("utf-8")).hexdigest()[:12] == "250e4ffdb912"


def test_modos_clinicos_nomeiam_a_conduta():
    """C36, segunda passada: "Você NÃO emite prescrições" fazia as respostas
    fugirem da conduta, o que a rubrica do médico reprovava (C35 item 6)."""
    for modo in ("QUICK_SEARCH", "CLINICAL_REASONING", "EXAM_REVIEW"):
        texto = MODE_SYSTEM_PROMPTS[modo]
        assert prompts.CONDUTA in texto, modo
        assert "emite prescrições" not in texto, modo
    assert "**Conduta sugerida**" in MODE_SYSTEM_PROMPTS["EXAM_REVIEW"]
