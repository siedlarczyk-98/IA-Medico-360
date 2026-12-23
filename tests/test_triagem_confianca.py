"""
C37: a triagem diz a confiança em alta/média/baixa, e o prompt tem um gabarito só.

O modelo dava um número de 0 a 1 que ninguém calibrou (0,93 e 0,96 nos
exemplos, sem critério para a diferença). Agora ele escolhe entre três rótulos
que descrevem o que acontece com a pergunta, e a triagem os converte para os
pisos que `decidir_rota` já usa.
"""

import re

from app.services import triage_service
from app.services.orquestrador_modes import PHARMA_CHECK_MIN_CONFIDENCE
from app.services.orquestrador_shared import CONFIANCA_MINIMA_TRIAGEM
from tests.test_openai_payloads import cliente_que_captura, instalar_json


def test_schema_pede_rotulo_e_nao_numero():
    props = triage_service.SCHEMA_TRIAGEM["properties"]
    assert props["confianca"] == {"type": "string", "enum": ["alta", "media", "baixa"]}
    assert "confidence" not in props
    assert triage_service.SCHEMA_TRIAGEM["required"] == ["mode", "confianca"]


def test_cada_rotulo_cai_no_lado_certo_dos_pisos_do_roteador():
    """baixa pede reformulação; média responde, mas não aciona a farmácia; alta aciona."""
    valor = triage_service.CONFIANCA_DO_ROTULO
    assert valor["baixa"] < CONFIANCA_MINIMA_TRIAGEM <= valor["media"]
    assert valor["media"] < PHARMA_CHECK_MIN_CONFIDENCE <= valor["alta"]


async def test_rotulo_vira_numero_na_saida(monkeypatch):
    for rotulo, esperado in triage_service.CONFIANCA_DO_ROTULO.items():
        cliente = cliente_que_captura({}, f'{{"mode": "PHARMA_BULA", "confianca": "{rotulo}"}}')
        instalar_json(monkeypatch, cliente)
        resultado = await triage_service.triage(f"bula do omeprazol ({rotulo})")
        assert resultado == {"mode": "PHARMA_BULA", "confidence": esperado}


def _linha_da_categoria(modo: str) -> str:
    achado = re.search(rf"^- {modo}:.*$", triage_service.TRIAGE_PROMPT, re.MULTILINE)
    assert achado, modo
    return achado.group(0).lower()


def test_prompt_nao_tem_gabarito_duplo_entre_bula_e_busca_rapida():
    """Contraindicações e posologia de um fármaco são bula; o prompt antigo as
    punha também na busca rápida, com um exemplo para cada lado."""
    busca = _linha_da_categoria("QUICK_SEARCH")
    bula = _linha_da_categoria("PHARMA_BULA")
    for termo in ("contraindica", "posologia", "efeitos adversos"):
        assert termo not in busca, termo
    for termo in ("contraindica", "posologia"):
        assert termo in bula, termo
    exemplos_de_busca = re.findall(
        r'^- "([^"]+)" → \{\{"mode": "QUICK_SEARCH"', triage_service.TRIAGE_PROMPT, re.MULTILINE
    )
    for exemplo in exemplos_de_busca:
        assert not re.match(r"(quais as )?(contraindica|posologia)", exemplo.lower()), exemplo


def test_pedido_vago_nao_e_off_topic():
    """Quem pede ajuda sem dizer com o quê precisa reformular, não ouvir que
    saiu do assunto (rf01 e rf03 da linha de base)."""
    off = _linha_da_categoria("OFF_TOPIC")
    assert "saudação" in off
    assert '"baixa"' in triage_service.TRIAGE_PROMPT
    assert "não é off_topic" in triage_service.TRIAGE_PROMPT.lower()
