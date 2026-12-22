"""Erro dos apps chega ao Sentry, limpo (C45).

Os frontends não têm SDK de telemetria: mandam o erro para
`POST /api/v1/telemetria/erro-do-app`, e o backend repassa ao Sentry que já
existe. O scrubbing é o mesmo do backend, desde o primeiro evento: a mensagem e
a pilha passam pelo DLP aqui, e a rota chega sem query string (onde já andou
`?email=`).
"""

import pytest

from app.api.v1.endpoints import erros_do_app

URL = "/api/v1/telemetria/erro-do-app"

ERRO = {
    "app": "chat",
    "tipo": "render",
    "nome": "TypeError",
    "mensagem": "Cannot read properties of undefined (reading 'map')",
    "pilha": "TypeError: Cannot read properties of undefined\n    at Lista (index-abc.js:1:200)",
    "rota": "/conversa/123",
    "versao": "abc123",
}


@pytest.fixture
def enviados(monkeypatch):
    capturados: list[dict] = []
    monkeypatch.setattr(erros_do_app, "_enviar_ao_sentry", lambda **kw: capturados.append(kw))
    return capturados


async def test_erro_do_app_vai_ao_sentry_sem_login(client, enviados):
    r = await client.post(URL, json=ERRO)

    assert r.status_code == 204
    assert len(enviados) == 1
    evento = enviados[0]
    assert evento["app"] == "chat"
    assert evento["tipo"] == "render"
    assert "TypeError" in evento["titulo"]
    assert "reading 'map'" in evento["titulo"]
    assert evento["rota"] == "/conversa/123"
    assert evento["versao"] == "abc123"


async def test_mensagem_e_pilha_passam_pelo_dlp(client, enviados):
    com_pii = {
        **ERRO,
        "mensagem": "Falhou ao salvar CPF 529.982.247-25 de maria@exemplo.com",
        "pilha": "Error: paciente Joao Silva, tel (11) 99999-0000\n    at x (a.js:1:1)",
    }

    r = await client.post(URL, json=com_pii)

    assert r.status_code == 204
    evento = enviados[0]
    texto = evento["titulo"] + evento["pilha"]
    assert "529.982.247-25" not in texto
    assert "maria@exemplo.com" not in texto
    assert "99999-0000" not in texto
    assert "Joao Silva" not in texto


async def test_rota_chega_sem_query_string_nem_fragmento(client, enviados):
    r = await client.post(URL, json={**ERRO, "rota": "/embed-auth?email=a@b.com#x"})

    assert r.status_code == 204
    assert enviados[0]["rota"] == "/embed-auth"


@pytest.mark.parametrize(
    "campo,valor",
    [
        ("app", "outro-app"),
        ("tipo", "qualquer"),
        ("mensagem", "x" * 2001),
        ("pilha", "x" * 8001),
        ("rota", "https://fora.com/"),
    ],
)
async def test_relato_fora_do_formato_e_recusado(client, enviados, campo, valor):
    r = await client.post(URL, json={**ERRO, campo: valor})

    assert r.status_code == 422
    assert enviados == []


async def test_sem_sentry_configurado_nao_quebra(client):
    """Sem DSN (dev, CI) o relato é aceito e não vai a lugar nenhum."""
    r = await client.post(URL, json=ERRO)

    assert r.status_code == 204
