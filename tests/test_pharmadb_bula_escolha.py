"""
PharmaDB — QUAL bula mostrar, e como mostrar.

O QUE ISTO VEIO CONSERTAR
Um médico buscou "nimesulida" e a resposta abriu com "## CIMELIDE" e
"Laboratório: CIMED INDUSTRIA S.A" logo abaixo. Ele leu como produto
patrocinado. Não era: a busca de bulas devolve dezenas de produtos em ordem de id
interno, e o serviço pegava o primeiro. Mas para quem lê, não há diferença entre
"o primeiro da lista" e "quem pagou".

O QUE SE PROTEGE
- **Busca por princípio ativo não promove marca.** O título é o PA; marca e
  laboratório vão para uma linha de fonte no fim, e o nome comercial não é
  passado ao LLM que limpa o texto (era ele que repetia "CIMELIDE" no corpo).
- **A bula vem do medicamento de referência**, desempatado pelo número de
  genéricos (a base marca como "novo" também o Arflex Retard, uma formulação
  de liberação prolongada — posologia diferente). Sem referência, um genérico.
- **Busca por marca continua mostrando a marca**, que foi o que o médico pediu.
- **O desempate não derruba a base.** O PharmaDB tem cota diária e limite de
  taxa; consultas de desempate em paralelo estouraram o limite (429) e abriram
  o disjuntor para todos. Elas saem em série, com teto, e falha nelas não é
  "PharmaDB indisponível".

Os ids e nomes imitam o que a API devolveu para nimesulida em 18/12/2026.
"""

import json

import httpx
import pytest

from app.services.integracoes import pharmadb_service
from app.services.integracoes.pharmadb_service import (
    MAX_MARCAS_DESEMPATE,
    PharmaDBService,
    _escolher_bula,
)

# produto_id → dados que o batch devolve
PRODUTOS = {
    21618: {"id": 21618, "nome": "CIMELIDE", "categoria_regulatoria": "similar",
            "laboratorio": "CIMED INDUSTRIA S.A", "principios_ativos": ["nimesulida"],
            "comercializado": True},
    21621: {"id": 21621, "nome": "NIMESULIDA", "categoria_regulatoria": "generico",
            "laboratorio": "CIMED INDUSTRIA S.A", "principios_ativos": ["nimesulida"],
            "comercializado": True},
    21577: {"id": 21577, "nome": "ARFLEX RETARD", "categoria_regulatoria": "novo",
            "laboratorio": "DIFFUCAP", "principios_ativos": ["nimesulida"],
            "comercializado": True},
    21589: {"id": 21589, "nome": "NISULID", "categoria_regulatoria": "novo",
            "laboratorio": "ACHÉ LABORATÓRIOS FARMACÊUTICOS S.A",
            "principios_ativos": ["nimesulida"], "comercializado": True},
    21638: {"id": 21638, "nome": "NIMESULIDA BETACICLODEXTRINA",
            "categoria_regulatoria": "generico", "laboratorio": "EUROFARMA",
            "principios_ativos": ["nimesulida betaciclodextrina"], "comercializado": True},
}

# Na ordem em que a API devolve: por id de bula, a CIMELIDE primeiro.
BULAS_NIMESULIDA = [
    {"id": 17969, "tipo": "profissional", "produto_id": 21618, "produto_nome": "CIMELIDE"},
    {"id": 18491, "tipo": "profissional", "produto_id": 21577, "produto_nome": "ARFLEX RETARD"},
    {"id": 18716, "tipo": "profissional", "produto_id": 21621, "produto_nome": "NIMESULIDA"},
    {"id": 22013, "tipo": "profissional", "produto_id": 21638,
     "produto_nome": "NIMESULIDA BETACICLODEXTRINA"},
    {"id": 28789, "tipo": "profissional", "produto_id": 21589, "produto_nome": "NISULID"},
]

GENERICOS = {21577: 0, 21589: 10}


def _bula_completa(bula_id: int) -> dict:
    item = next(i for i in BULAS_NIMESULIDA if i["id"] == bula_id)
    produto = PRODUTOS[item["produto_id"]]
    return {
        "id": bula_id, "tipo": "profissional",
        "produto": {"nome": produto["nome"], "laboratorio": produto["laboratorio"],
                    "principios_ativos": produto["principios_ativos"]},
        "texto_indicacoes": f"{produto['nome']} é indicado para dor e inflamação.",
        "texto_contraindicacoes": "Úlcera péptica ativa.",
    }


class ApiFalsa:
    """PharmaDB falso que registra o que foi pedido."""

    def __init__(self, bulas=None, batch_falha=False, genericos_falha=False):
        self.bulas = BULAS_NIMESULIDA if bulas is None else bulas
        self.batch_falha = batch_falha
        self.genericos_falha = genericos_falha
        self.pedidos: list[httpx.Request] = []

    def caminhos(self, prefixo: str) -> list[str]:
        return [r.url.path for r in self.pedidos if r.url.path.startswith(prefixo)]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.pedidos.append(request)
        caminho = request.url.path
        if caminho == "/auth/token":
            return httpx.Response(200, json={"access_token": "token-de-teste"})
        if caminho == "/v1/bulas/busca":
            tipo = request.url.params.get("tipo")
            itens = [b for b in self.bulas if tipo is None or b["tipo"] == tipo]
            return httpx.Response(200, json={"total": len(itens), "items": itens})
        if caminho == "/v1/produtos/batch":
            if self.batch_falha:
                return httpx.Response(503, text="fora")
            ids = json.loads(request.content)["produto_ids"]
            return httpx.Response(200, json={
                "produtos": [PRODUTOS[i] for i in ids if i in PRODUTOS],
                "nao_encontrados": [], "total": len(ids),
            })
        if caminho.startswith("/v1/produtos/") and caminho.endswith("/genericos"):
            if self.genericos_falha:
                return httpx.Response(429, json={"detail": "Rate limit excedido"})
            pid = int(caminho.split("/")[3])
            return httpx.Response(200, json={"total_genericos": GENERICOS.get(pid, 0)})
        if caminho.startswith("/v1/bulas/"):
            return httpx.Response(200, json=_bula_completa(int(caminho.rsplit("/", 1)[1])))
        return httpx.Response(404, json={"detail": "not found"})


@pytest.fixture
def servico_com(monkeypatch):
    """`PharmaDBService` real sobre a `ApiFalsa`, sem Redis e sem LLM."""
    clientes = []

    def _montar(api: ApiFalsa) -> PharmaDBService:
        cliente = httpx.AsyncClient(transport=httpx.MockTransport(api))
        clientes.append(cliente)
        monkeypatch.setattr(pharmadb_service, "get_client", lambda: cliente)
        servico = PharmaDBService()

        async def _sem_cache_get(_chave):
            return None

        async def _sem_cache_set(*_a, **_kw):
            return None

        servico._cache_get = _sem_cache_get
        servico._cache_set = _sem_cache_set
        return servico

    return _montar


@pytest.fixture
def llm_falso(monkeypatch):
    """Devolve as seções sem mexer e guarda o nome que o LLM receberia."""
    recebidos: list[str] = []

    async def _limpar(nome, secoes):
        recebidos.append(nome)
        return "\n".join(f"### {t}\n{c}" for t, c in secoes.items())

    monkeypatch.setattr(pharmadb_service, "_limpar_secoes_bula", _limpar)
    return recebidos


# ── Busca por princípio ativo ────────────────────────────────────────────────

async def test_principio_ativo_usa_a_referencia_e_nao_a_primeira_da_lista(servico_com):
    bula = await servico_com(ApiFalsa()).buscar_bula("nimesulida")

    assert bula["produto_nome"] == "NISULID", (
        "A CIMELIDE só vinha por ser o menor id. A referência é o Nisulid — o "
        "Arflex Retard também é 'novo', mas não tem genéricos ligados a ele."
    )
    assert bula["titulo"] == "Nimesulida"
    assert bula["busca_por_principio_ativo"] is True


async def test_principio_ativo_nao_poe_marca_nem_laboratorio_no_topo(servico_com, llm_falso):
    servico = servico_com(ApiFalsa())
    texto = await servico.formatar_bula(await servico.buscar_bula("nimesulida"))

    topo, _, rodape = texto.rpartition("---")
    assert texto.startswith("## Nimesulida")
    assert "**Laboratório:**" not in texto
    assert "CIMELIDE" not in texto and "CIMED" not in texto
    assert "NISULID" in rodape and "medicamento de referência" in rodape
    assert llm_falso == ["Nimesulida"], "O LLM de limpeza não pode receber o nome comercial."


async def test_sem_referencia_prefere_generico_a_similar(servico_com):
    bulas = [b for b in BULAS_NIMESULIDA if b["produto_id"] not in (21577, 21589)]

    bula = await servico_com(ApiFalsa(bulas=bulas)).buscar_bula("nimesulida")

    assert bula["produto_nome"] == "NIMESULIDA"
    assert bula["categoria_regulatoria"] == "generico"


async def test_batch_fora_ainda_evita_a_marca(servico_com):
    """Sem categoria, o genérico ainda é achado pelo nome — e nada vira 'indisponível'."""
    bula = await servico_com(ApiFalsa(batch_falha=True)).buscar_bula("nimesulida")

    assert bula["produto_nome"] == "NIMESULIDA"
    assert bula["titulo"] == "Nimesulida"


async def test_desempate_falhando_nao_derruba_a_bula(servico_com):
    api = ApiFalsa(genericos_falha=True)

    bula = await servico_com(api).buscar_bula("nimesulida")

    assert bula["categoria_regulatoria"] == "novo"
    assert len(api.caminhos("/v1/produtos/2")) == 1, (
        "Depois do primeiro 429 o desempate para: insistir é o que abre o disjuntor."
    )


# ── Busca por marca ──────────────────────────────────────────────────────────

async def test_marca_continua_mostrando_a_marca(servico_com, llm_falso):
    bulas = [b for b in BULAS_NIMESULIDA if b["produto_nome"] == "CIMELIDE"]
    servico = servico_com(ApiFalsa(bulas=bulas))

    bula = await servico.buscar_bula("Cimelide")
    texto = await servico.formatar_bula(bula)

    assert bula["busca_por_principio_ativo"] is False
    assert texto.startswith("## CIMELIDE")
    assert "**Laboratório:** CIMED INDUSTRIA S.A" in texto
    assert "Fonte:" not in texto


def test_marca_com_variantes_nao_vira_principio_ativo():
    """'Nisulid' traz NISULID e NISULID XR: dois nomes, mas nenhum é PA."""
    itens = [
        {"id": 1, "produto_id": 21589, "produto_nome": "NISULID"},
        {"id": 2, "produto_id": 58534, "produto_nome": "NISULID XR"},
    ]
    produtos = {
        21589: PRODUTOS[21589],
        58534: {**PRODUTOS[21589], "id": 58534, "nome": "NISULID XR", "categoria_regulatoria": "similar"},
    }

    escolha = _escolher_bula("Nisulid", itens, produtos)

    assert escolha["principio_ativo"] is None
    assert escolha["item"]["produto_nome"] == "NISULID"


# ── Custo na API ─────────────────────────────────────────────────────────────

async def test_so_pede_bula_de_profissional_quando_ela_existe(servico_com):
    api = ApiFalsa()

    await servico_com(api).buscar_bula("nimesulida")

    tipos = [r.url.params.get("tipo") for r in api.pedidos if r.url.path == "/v1/bulas/busca"]
    assert tipos == ["profissional"]
    assert len(api.caminhos("/v1/produtos/batch")) == 1


def test_desempate_consulta_uma_marca_por_vez_e_com_teto():
    """Um produto por marca: Tylenol tem 8 produtos e conta como uma consulta."""
    itens, produtos = [], {}
    for marca in range(MAX_MARCAS_DESEMPATE + 3):
        for forma in range(3):
            pid = 1000 + marca * 10 + forma
            itens.append({"id": pid, "produto_id": pid, "produto_nome": f"MARCA {marca}"})
            produtos[pid] = {"id": pid, "categoria_regulatoria": "novo",
                             "principios_ativos": ["paracetamol"], "comercializado": True}

    escolha = _escolher_bula("paracetamol", itens, produtos)

    representantes = escolha["referencias_empatadas"]
    assert len(representantes) == MAX_MARCAS_DESEMPATE + 3
    assert len({(pid - 1000) // 10 for pid in representantes}) == len(representantes)


async def test_cache_novo_nao_serve_a_escolha_antiga(servico_com):
    """A chave mudou de versão: o 'nimesulida → CIMELIDE' do Redis não volta."""
    servico = servico_com(ApiFalsa())
    chaves = []

    async def _registra(chave):
        chaves.append(chave)
        return None

    servico._cache_get = _registra
    await servico.buscar_bula("nimesulida")

    assert chaves[0] == "pharmadb:bula:v2:nome:nimesulida"
