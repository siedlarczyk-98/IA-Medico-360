"""
C40: a limpeza da bula só formata, confere os números e guarda o resultado.

A instrução antiga mandava "preservar apenas o conteúdo clínico relevante" e
"ser conciso": um resumo, e resumo de bula pode perder dose. O teto de 1500
tokens cortava bula longa, e aí o médico recebia o texto bruto inteiro. Agora o
modelo só formata, o teto acompanha o tamanho da bula, e uma conferência
determinística exige que todo número com unidade da entrada esteja na saída;
faltando algum, volta o texto bruto. O resultado conferido fica no Redis.
"""

import pytest

from app.services import cache_service
from app.services.integracoes import pharmadb_service
from app.services.integracoes.pharmadb_service import _limpar_secoes_bula, _numeros_com_unidade

SECOES = {
    "Posologia": "1. POSOLOGIA\nAdultos: 500 mg de 8/8 horas por 7 dias. Crianças: 2,5 mg/kg/dia, até 20 gotas.",
    "Contraindicações": "Hipersensibilidade. Farm. Resp.: Fulano CRF-SP 12345. SAC 0800 000 0000.",
}


class ClienteFalso:
    def __init__(self, texto: str, stop_reason: str = "end_turn"):
        self.texto = texto
        self.stop_reason = stop_reason
        self.payloads: list[dict] = []

    async def post(self, url, **kwargs):
        self.payloads.append(kwargs.get("json"))
        cliente = self

        class Resp:
            status_code = 200

            def raise_for_status(_self):
                return None

            def json(_self):
                return {
                    "content": [{"type": "text", "text": cliente.texto}],
                    "stop_reason": cliente.stop_reason,
                    "usage": {"input_tokens": 10, "output_tokens": 10},
                }

        return Resp()


@pytest.fixture
def cache_em_memoria(monkeypatch):
    guardado: dict[str, object] = {}

    async def get_json(chave):
        return guardado.get(chave)

    async def set_json(chave, valor, ttl):
        guardado[chave] = valor

    monkeypatch.setattr(cache_service, "get_json", get_json)
    monkeypatch.setattr(cache_service, "set_json", set_json)
    return guardado


def _instalar(monkeypatch, texto: str, stop_reason: str = "end_turn") -> ClienteFalso:
    cliente = ClienteFalso(texto, stop_reason)
    monkeypatch.setattr(pharmadb_service, "get_client", lambda: cliente)
    return cliente


FORMATADA = (
    "### Posologia\n- **Adultos:** 500 mg de 8/8 horas por 7 dias.\n"
    "- **Crianças:** 2,5 mg/kg/dia, até 20 gotas.\n\n### Contraindicações\n- Hipersensibilidade."
)


def test_numeros_com_unidade_normaliza_espaco_virgula_e_plural():
    achados = _numeros_com_unidade("500 mg de 8/8 horas por 7 dias; 2,5 mg/kg/dia, 20 gotas e 1 gota")
    assert achados == {"500mg", "8h", "7dia", "2.5mg/kg/dia", "20gota", "1gota"}
    # A grafia não muda o que é: "500mg", "8 h" e "2.5 mg/kg/dia" são os mesmos números.
    assert _numeros_com_unidade("500mg a cada 8 h, 2.5 mg/kg/dia") <= achados


def test_numero_sem_unidade_nao_entra_na_conferencia():
    """CRF, SAC e numeração de seção saem de propósito na limpeza."""
    assert _numeros_com_unidade("1. POSOLOGIA CRF-SP 12345, SAC 0800 000 0000") == set()


async def test_formatacao_completa_e_usada(monkeypatch, cache_em_memoria):
    _instalar(monkeypatch, FORMATADA)
    assert await _limpar_secoes_bula("Amoxicilina", SECOES) == FORMATADA


async def test_formatacao_que_perde_uma_dose_volta_ao_texto_bruto(monkeypatch, cache_em_memoria, caplog):
    _instalar(monkeypatch, FORMATADA.replace("2,5 mg/kg/dia", "dose por peso"))
    texto = await _limpar_secoes_bula("Amoxicilina", SECOES)
    assert "2,5 mg/kg/dia" in texto
    assert "### Posologia" in texto and "CRF-SP" in texto  # é o bruto
    assert "2.5mg/kg/dia" in caplog.text  # o log diz o que faltou
    assert not cache_em_memoria  # bruto não vai para o cache


async def test_bula_formatada_vai_para_o_cache_e_nao_e_paga_de_novo(monkeypatch, cache_em_memoria):
    cliente = _instalar(monkeypatch, FORMATADA)
    primeira = await _limpar_secoes_bula("Amoxicilina", SECOES)
    segunda = await _limpar_secoes_bula("Amoxicilina", SECOES)
    assert primeira == segunda == FORMATADA
    assert len(cliente.payloads) == 1


async def test_bula_diferente_nao_reaproveita_o_cache(monkeypatch, cache_em_memoria):
    cliente = _instalar(monkeypatch, FORMATADA)
    await _limpar_secoes_bula("Amoxicilina", SECOES)
    await _limpar_secoes_bula("Amoxicilina", {**SECOES, "Posologia": SECOES["Posologia"] + " Idosos: igual."})
    assert len(cliente.payloads) == 2


async def test_teto_acompanha_o_tamanho_da_bula(monkeypatch, cache_em_memoria):
    longa = {"Posologia": "Tomar 500 mg ao dia com água. " * 2000}
    cliente = _instalar(monkeypatch, "### Posologia\n" + "Tomar 500 mg ao dia com água. " * 2000)
    await _limpar_secoes_bula("Amoxicilina", longa)
    assert cliente.payloads[0]["max_tokens"] > 1500
    curta = await _limpar_secoes_bula("Amoxicilina", {"Posologia": "500 mg ao dia."})
    assert curta  # bula curta segue com o piso


def test_prompt_pede_formatacao_e_nao_resumo():
    prompt = pharmadb_service._BULA_CLEANUP_PROMPT.lower()
    assert "não resuma" in prompt
    assert "conciso" not in prompt
    assert "apenas o conteúdo clínico relevante" not in prompt
