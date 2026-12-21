"""
C25 (plano-correcoes-2): a lista de andares de farmacêutica em dia, e andar
novo não passa calado.

Conferida em 2026-12-21 com `list_member_areas`: entrou o ST-ATTRs - Español
(quem tinha `[CFM]`/`[ONBOARDING]` e só esse andar caía como "LP do Médico
360"); saiu o Pfizer - IOA, cujo uuid não existe mais (renomear mantém o uuid,
então foi apagado).

Todo andar da Waid tem de estar numa das duas listas — farmacêutica ou "não é".
O que não está em nenhuma é alarmado pela sincronização diária: decidir de que
lado ele fica é do Ruben, e sem o alarme a próxima área nova repetiria o
ST-ATTRs - Español.
"""

import logging

import pytest

from app.medicina import canal
from app.services import membros_waid_service as svc
from app.services.integracoes import curseduca_service

ST_ATTRS_ES = {"uuid": "6ad9b1d1-e184-49b3-baba-d7ba46901572", "name": "ST-ATTRs - Español"}
PFIZER_IOA = {"uuid": "c1f519e4-db6b-45a0-a240-3a16e6291cff", "name": "Pfizer - IOA"}
MEDICO360 = {"uuid": "4037b710-50c5-11ed-b97b-16058182e383", "name": "Médico 360"}
NOVO = {"uuid": "00000000-aaaa-bbbb-cccc-000000000001", "name": "Laboratório Novo"}


def test_st_attrs_espanol_e_farmaceutica():
    assert canal.e_andar_de_farmaceutica(ST_ATTRS_ES)


def test_pfizer_ioa_saiu_da_lista():
    assert not canal.e_andar_de_farmaceutica(PFIZER_IOA)


def test_andar_de_teste_nao_e_farmaceutica():
    # "Construção - Waid" é andar de teste da equipe (Ruben, 2026-12-21).
    construcao = {"uuid": "ce1c7ec0-1017-4368-b65d-b3df97e6e22f", "name": "Construção - Waid"}
    assert not canal.e_andar_de_farmaceutica(construcao)
    assert canal.andares_desconhecidos([{"id": 1, "name": "x", "tenants": [construcao]}]) == []


def test_as_duas_listas_nao_se_cruzam():
    assert not set(canal.ANDARES_FARMACEUTICA) & set(canal.ANDARES_QUE_NAO_SAO_FARMACEUTICA)


def test_andar_conhecido_nao_e_desconhecido():
    relatorio = [
        {"id": 1, "name": "[CFM] CARDIOLOGIA", "tenants": [MEDICO360]},
        {"id": 2, "name": "[Pfizer] ST-ATTRs - ES", "tenants": [ST_ATTRS_ES]},
    ]
    assert canal.andares_desconhecidos(relatorio) == []


def test_andar_fora_das_duas_listas_e_desconhecido_uma_vez_so():
    relatorio = [
        {"id": 1, "name": "[CFM] CARDIOLOGIA", "tenants": [MEDICO360, NOVO]},
        {"id": 2, "name": "Lab Novo - Médicos", "tenants": [NOVO]},
        {"id": 3, "name": "Sem andar", "tenants": None},
    ]
    assert canal.andares_desconhecidos(relatorio) == [NOVO]


RELATORIO = [
    {"id": 47, "name": "[CFM] CARDIOLOGIA", "membersCount": 1, "tenants": [MEDICO360]},
    {"id": 90, "name": "Lab Novo - Médicos", "membersCount": 1, "tenants": [NOVO]},
]


@pytest.fixture
def waid(monkeypatch):
    async def relatorio():
        return RELATORIO

    async def listar_membros_do_grupo(grupo_id):
        return [{"id": 1, "uuid": "u-1", "name": "x", "email": "x@example.com",
                 "enteredAt": "2026-12-01T00:00:00Z", "hasAccess": True}]

    monkeypatch.setattr(curseduca_service, "listar_relatorio_de_grupos", relatorio)
    monkeypatch.setattr(curseduca_service, "listar_membros_do_grupo", listar_membros_do_grupo)


async def test_sincronizacao_alarma_andar_desconhecido(waid, monkeypatch, caplog):
    alarmes: list[dict] = []
    monkeypatch.setattr(svc, "alarmar", lambda **kw: alarmes.append(kw) or True)

    with caplog.at_level(logging.WARNING, logger=svc.logger.name):
        membros = await svc.coletar()

    # A rodada segue: o alarme pede uma decisão, não para a sincronização.
    assert "u-1" in membros
    assert len(alarmes) == 1
    assert alarmes[0]["tag"] == "membros_waid.andar_desconhecido"
    assert alarmes[0]["contexto"]["andares"] == [NOVO]
    assert any("Laboratório Novo" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)


async def test_sem_andar_desconhecido_nao_alarma(monkeypatch):
    async def relatorio():
        return RELATORIO[:1]

    async def listar_membros_do_grupo(grupo_id):
        return []

    monkeypatch.setattr(curseduca_service, "listar_relatorio_de_grupos", relatorio)
    monkeypatch.setattr(curseduca_service, "listar_membros_do_grupo", listar_membros_do_grupo)
    alarmes: list[dict] = []
    monkeypatch.setattr(svc, "alarmar", lambda **kw: alarmes.append(kw) or True)

    await svc.coletar()

    assert alarmes == []
