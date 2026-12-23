"""
Médico 360 — Serviço PharmaDB.
Integração com API PharmaDB para checagem farmacológica, bulas, receitas e genéricos.
Cache via Redis. Token JWT com renovação automática antes de 60min.
"""

import asyncio
import hashlib
import json
import logging
import re
import time
import unicodedata
from datetime import timedelta

import httpx
import redis.asyncio as redis

from app.core import circuit_breaker
from app.core.config import get_settings
from app.core.http_client import get_client
from app.services import custo_ia

settings = get_settings()
logger = logging.getLogger(__name__)

BASE_URL = "https://api.pharmadb.com.br"

TTL_PA = timedelta(days=90)
TTL_PRODUTO = timedelta(days=90)
TTL_INTERACOES = timedelta(days=30)
TTL_BULA = timedelta(days=30)
TTL_RECEITA = timedelta(days=30)
TTL_GENERICOS = timedelta(days=7)

TOKEN_LIFETIME_S = 3300  # renova 5min antes de expirar (60min = 3600s)

# Busca de bula: até 300 bulas de um tipo (dipirona tem 261 de profissional) e o
# batch de produtos, que aceita 100 ids por chamada. Só na primeira busca de cada
# termo — depois vem do cache.
MAX_PAGINAS_BULA = 3
POR_PAGINA_BULA = 100
MAX_IDS_BATCH_PRODUTOS = 100
# Quantas marcas de referência, no máximo, consultar (uma chamada `/genericos`
# cada, em série) para desempatar. Paracetamol tem 5 (Tylenol, Sonridor, Vick
# Pyrena...). O PharmaDB tem cota DIÁRIA de requisições (250 no plano atual): a
# primeira busca de um termo custa até 3 páginas + 1 batch + estas + 1 bula.
MAX_MARCAS_DESEMPATE = 5

# "novo" é como a base marca o medicamento novo que serve de referência (Nisulid
# para nimesulida); "referencia" aparece em outros produtos.
CATEGORIAS_REFERENCIA = frozenset({"referencia", "novo"})

class InteracoesIndisponiveisError(RuntimeError):
    """
    A checagem de interações não pôde ser concluída.

    Existe para separar "consultei e não há interação" de "não consegui
    consultar". Sem essa distinção a segunda virava a primeira, e o médico
    recebia um 🟢 "nenhuma interação conhecida" com a base fora do ar — uma
    afirmação falsa sobre risco de prescrição.

    Quem trata é `AtendimentoFarmacia._handle_pharma_check`, que avisa o médico e
    cai para CLINICAL_REASONING marcado como `is_fallback`.
    """


class PharmaDBIndisponivelError(RuntimeError):
    """
    A consulta ao PharmaDB não pôde ser concluída — e isso NÃO é "não encontrado".

    Mesma distinção de `InteracoesIndisponiveisError`, agora para bula,
    receituário, genéricos, produto e princípio ativo. Todas essas funções
    terminavam em `except Exception: return None`, e o orquestrador lê `None`
    como "a base respondeu e não tem": com o PharmaDB fora do ar o médico recebia
    "não encontrado na base PharmaDB. Verifique o nome do medicamento". No
    receituário isso é perigoso — "não encontrado" se lê como "não é controlado".

    `None` agora significa UMA coisa: a base respondeu e não achou (lista vazia ou
    404). Todo o resto — timeout, erro de conexão, 5xx, circuito aberto, 401 que
    sobrevive à renovação do token, resposta malformada — levanta esta exceção,
    e `AtendimentoFarmacia._handle_pharma` cai para o modelo COM o aviso de que a
    base está indisponível. Aquele ramo já existia; só nunca era alcançado.
    """


def _nao_encontrado_ou_levanta(contexto: str, exc: Exception) -> None:
    """Devolve `None` se a base respondeu 404; senão levanta indisponibilidade."""
    if isinstance(exc, PharmaDBIndisponivelError):
        raise exc
    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404:
        return None
    # Tipo junto da mensagem: `httpx.ReadTimeout` tem `str()` vazio.
    logger.error("PharmaDB indisponível em %s: %s: %s", contexto, type(exc).__name__, exc)
    raise PharmaDBIndisponivelError(f"falha ao consultar {contexto}") from exc


SEMAFORO = {
    "grave":    {"level": 4, "color": "RED",    "emoji": "🔴"},
    "moderada": {"level": 3, "color": "YELLOW", "emoji": "🟡"},
    "leve":     {"level": 1, "color": "GREEN",  "emoji": "🟢"},
}


_BULA_CLEANUP_PROMPT = """Você recebe seções brutas de uma bula de medicamento extraídas de PDF.
Sua tarefa é só FORMATAR em markdown limpo para leitura médica. Não resuma, não reescreva
e não omita conteúdo clínico: o médico precisa da bula inteira.
- Mantenha todo número, dose, unidade, intervalo, duração, faixa etária e peso exatamente como estão
- Mantenha todas as indicações, contraindicações, advertências, reações e interações, mesmo as raras
- Remova a numeração das seções (ex: "1.", "2.", "8.")
- Remova só o ruído legal e administrativo: dados de fabricante, CNPJ, CRF, endereços, números de
  página, "vide embalagem", "ligue para 0800", histórico de alterações
- Use bullet points e negrito onde ajudarem a leitura
- Não escreva título nem cabeçalho com o nome do medicamento: comece direto pela primeira seção
- Não cite nomes comerciais nem laboratórios: quando o texto nomear o produto, use "{nome}"

Medicamento: {nome}

Seções:
{secoes}

Retorne APENAS o markdown formatado, sem comentários."""


# ID canônico, sem sufixo de data. O sufixo `-20251001` existia aqui e em mais
# dois lugares; divergir um deles fazia `calculate_cost` devolver zero em
# silêncio (ver `pricing.get_model_pricing`).
#
# Esta chamada roda por dentro do PharmaDB, sem `db` nem usuário no escopo, então
# não há a quem descontar: o custo dela não entra no medidor semanal. Ver
# `c6a996e:docs/plano-correcoes.md`, T3.
MODELO_LIMPEZA_BULA = "claude-haiku-4-5"

# Teto da limpeza (C40). Era 1500 fixo: bula longa batia no limite e o médico
# recebia o texto bruto inteiro. Agora acompanha o tamanho da entrada (a saída
# formatada tem mais ou menos o mesmo tamanho), com piso e teto.
TETO_LIMPEZA_MIN = 1500
TETO_LIMPEZA_MAX = 16000
_CARACTERES_POR_TOKEN = 3  # português fica perto de 3,5; 3 deixa folga

# Número seguido de unidade clínica: é o que a limpeza não pode perder. Número
# sem unidade (CRF, SAC, numeração de seção) sai de propósito e fica de fora.
_UNIDADE = (
    r"(mcg|µg|μg|ug|mg|g|kg|ml|l|ui|meq|mmol|%|horas?|h|dias?|semanas?|gotas?"
    r"|comprimidos?|c[áa]psulas?|min)"
)
_NUMERO_COM_UNIDADE = re.compile(
    r"(?<![\w.,])(\d+(?:[.,]\d+)*)\s*" + _UNIDADE
    + r"((?:\s*/\s*(?:kg|m2|m²|dia|h|min|dose))*)(?![a-zà-ú0-9])",
    re.IGNORECASE,
)
_SINGULAR = {
    "horas": "h", "hora": "h", "dias": "dia", "semanas": "semana", "gotas": "gota",
    "comprimidos": "comprimido", "capsulas": "capsula", "cápsulas": "capsula",
    "cápsula": "capsula", "µg": "mcg", "μg": "mcg", "ug": "mcg",
}


def _normalizar_numero(numero: str) -> str:
    """'2,5' → '2.5'; '1.000' (milhar) → '1000'."""
    if re.fullmatch(r"[1-9]\d{0,2}(?:\.\d{3})+", numero):
        return numero.replace(".", "")
    return numero.replace(",", ".")


def _numeros_com_unidade(texto: str) -> set[str]:
    """Doses, intervalos e durações do texto, numa grafia só (C40).

    "500 mg", "500mg" e "500 MG" viram "500mg"; "2,5 mg/kg/dia" vira
    "2.5mg/kg/dia"; "8 horas" e "8 h" viram "8h". A conferência compara conjuntos,
    então reordenar ou pôr em bullet não conta como perda.
    """
    achados = set()
    for numero, unidade, sufixo in _NUMERO_COM_UNIDADE.findall(texto or ""):
        unidade = unidade.lower()
        unidade = _SINGULAR.get(unidade, unidade)
        sufixo = re.sub(r"\s+", "", sufixo.lower()).replace("m²", "m2")
        sufixo = sufixo.replace("/horas", "/h").replace("/hora", "/h")
        achados.add(f"{_normalizar_numero(numero)}{unidade}{sufixo}")
    return achados


def _normalizar(texto: str | None) -> str:
    """Minúsculas, sem acento e com espaços colapsados — para comparar nomes."""
    sem_acento = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return " ".join(sem_acento.lower().split())


def _principio_ativo_buscado(termo: str, produtos: dict[int, dict], itens: list[dict]) -> str | None:
    """
    O princípio ativo que o médico digitou, ou None se ele digitou uma marca.

    "nimesulida" → "Nimesulida"; "losartana" → "Losartana potássica"; "Cimelide" → None.
    Compara pelas palavras: todas as do termo precisam estar no nome do PA.
    """
    palavras = set(_normalizar(termo).split())
    if not palavras:
        return None

    nomes_pa = {
        pa for p in produtos.values() for pa in (p.get("principios_ativos") or []) if pa
    }
    candidatos = [pa for pa in nomes_pa if palavras <= set(_normalizar(pa).split())]
    if candidatos:
        # O mais curto é o mais próximo do que foi digitado ("nimesulida", não
        # "nimesulida betaciclodextrina").
        escolhido = min(candidatos, key=lambda pa: (len(_normalizar(pa)), _normalizar(pa)))
        return escolhido[:1].upper() + escolhido[1:]

    if produtos:
        return None

    # Sem dados de produto (o batch falhou): a busca por PA traz várias marcas
    # diferentes, e uma delas tem exatamente o nome do termo (o genérico).
    nomes = {_normalizar(i.get("produto_nome")) for i in itens}
    if _normalizar(termo) in nomes and len(nomes) > 1:
        return termo.strip()[:1].upper() + termo.strip()[1:].lower()
    return None


def _ids_para_batch(termo: str, itens: list[dict]) -> list[int]:
    """
    Os produtos a enriquecer no batch (que aceita 100), marcas primeiro.

    Na busca por princípio ativo, os produtos com o nome do termo são os
    genéricos ("NIMESULIDA"); a referência está entre os de nome comercial. Com
    mais de 100 produtos, são os genéricos que ficam de fora — e eles ainda são
    achados pelo nome (`_escolher_bula`, prioridade 2).
    """
    termo_n = _normalizar(termo)
    ids = list(dict.fromkeys(i["produto_id"] for i in itens if i.get("produto_id")))
    nome = {i.get("produto_id"): _normalizar(i.get("produto_nome")) for i in itens}
    ids.sort(key=lambda pid: nome.get(pid, "").startswith(termo_n))  # estável: mantém a ordem
    return ids[:MAX_IDS_BATCH_PRODUTOS]


def _escolher_bula(
    termo: str,
    itens: list[dict],
    produtos: dict[int, dict],
    total_genericos: dict[int, int] | None = None,
) -> dict:
    """
    Escolhe UMA bula entre as que a busca devolveu, com critério — nunca pela ordem.

    Busca por princípio ativo, nesta ordem:
      1. medicamento de referência com só aquele PA (o texto que genéricos e
         similares seguem);
      2. genérico com só aquele PA;
      3. produto cujo nome é o próprio PA;
      4. o restante.
    Busca por marca: a bula daquela marca (nome exato, depois nome que começa
    pelo termo).

    Empate: comercializado antes de descontinuado; entre referências, a MARCA
    com mais genéricos ligados a ela (`total_genericos`) — a base marca como
    "novo" também formulações derivadas, como o Arflex Retard, e é o número de
    genéricos que aponta o Nisulid. Por fim o menor id, para a mesma pergunta
    sempre dar a mesma bula.

    Devolve também `referencias_empatadas`: UM produto por marca de referência
    empatada (o de menor id; marcas com mais produtos primeiro), vazio se for
    uma marca só. Quem chama consulta os genéricos deles e chama de novo.
    """
    total_genericos = total_genericos or {}
    principio_ativo = _principio_ativo_buscado(termo, produtos, itens)
    termo_n = _normalizar(termo)

    def produto(item: dict) -> dict:
        return produtos.get(item.get("produto_id"), {})

    def marca(item: dict) -> str:
        return _normalizar(item.get("produto_nome"))

    genericos_por_marca: dict[str, int] = {}
    nome_por_produto = {i.get("produto_id"): marca(i) for i in itens}
    for pid, total in total_genericos.items():
        chave_marca = nome_por_produto.get(pid, "")
        genericos_por_marca[chave_marca] = genericos_por_marca.get(chave_marca, 0) + total

    def categoria(item: dict) -> str:
        return _normalizar(produto(item).get("categoria_regulatoria"))

    def so_esse_pa(item: dict) -> bool:
        pas = [_normalizar(pa) for pa in (produto(item).get("principios_ativos") or [])]
        return pas == [_normalizar(principio_ativo)]

    def prioridade(item: dict) -> int:
        nome_n = _normalizar(item.get("produto_nome"))
        if principio_ativo is not None:
            if so_esse_pa(item) and categoria(item) in CATEGORIAS_REFERENCIA:
                return 0
            if so_esse_pa(item) and categoria(item) == "generico":
                return 1
            if nome_n in (termo_n, _normalizar(principio_ativo)):
                return 2
            return 3
        if nome_n == termo_n:
            return 0
        if nome_n.startswith(termo_n):
            return 1
        return 2

    def descontinuado(item: dict) -> bool:
        return produto(item).get("comercializado") is False

    def chave(item: dict) -> tuple:
        return (
            prioridade(item),
            descontinuado(item),
            -genericos_por_marca.get(marca(item), 0),
            -total_genericos.get(item.get("produto_id"), 0),
            item["id"],
        )

    item = min(itens, key=chave)

    empatados = []
    if principio_ativo is not None and prioridade(item) == 0:
        empatados = [
            i for i in itens
            if prioridade(i) == 0 and descontinuado(i) == descontinuado(item) and i.get("produto_id")
        ]
    produtos_por_marca: dict[str, set[int]] = {}
    for i in empatados:
        produtos_por_marca.setdefault(marca(i), set()).add(i["produto_id"])
    representantes = [
        min(ids)
        for _, ids in sorted(produtos_por_marca.items(), key=lambda kv: (-len(kv[1]), min(kv[1])))
    ]

    return {
        "item": item,
        "principio_ativo": principio_ativo,
        "categoria_regulatoria": produto(item).get("categoria_regulatoria"),
        "referencias_empatadas": representantes if len(representantes) > 1 else [],
    }


_DESCRICAO_CATEGORIA = {
    "referencia": "medicamento de referência",
    "novo": "medicamento de referência",
    "generico": "genérico",
    "similar": "similar",
}


def _linha_de_fonte(bula: dict) -> str:
    """De qual produto saiu o texto — transparência, no rodapé, sem destaque."""
    tipo = "paciente" if bula.get("apenas_paciente") else "profissional"
    detalhes = [
        d for d in (
            _DESCRICAO_CATEGORIA.get(_normalizar(bula.get("categoria_regulatoria"))),
            bula.get("laboratorio"),
        ) if d
    ]
    sufixo = f" ({', '.join(detalhes)})" if detalhes else ""
    return f"*Fonte: bula para o {tipo} de {bula['produto_nome']}{sufixo}, base PharmaDB.*"


async def _limpar_secoes_bula(nome: str, secoes: dict[str, str]) -> str:
    """Formata a bula com um modelo pequeno, confere e guarda o resultado (C40).

    O modelo só formata. A conferência não depende dele: todo número com unidade
    da entrada precisa estar na saída, senão volta o texto bruto. Só o resultado
    conferido vai para o cache; a chave leva o modelo, a instrução e o texto, então
    mudar qualquer um dos três invalida sozinho.
    """
    from app.services import cache_service

    secoes_texto = "\n\n".join(f"### {titulo}\n{texto}" for titulo, texto in secoes.items())
    chave = cache_service.make_key(
        "bula_limpa", MODELO_LIMPEZA_BULA,
        hashlib.sha1(_BULA_CLEANUP_PROMPT.encode("utf-8")).hexdigest(), nome, secoes_texto,
    )
    guardada = await cache_service.get_json(chave)
    if isinstance(guardada, dict) and guardada.get("texto"):
        return guardada["texto"]

    max_tokens = min(
        TETO_LIMPEZA_MAX,
        max(TETO_LIMPEZA_MIN, len(secoes_texto) // _CARACTERES_POR_TOKEN),
    )
    try:
        client = get_client()
        resp = await client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": settings.anthropic_api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": MODELO_LIMPEZA_BULA,
                "max_tokens": max_tokens,
                "messages": [{
                    "role": "user",
                    "content": _BULA_CLEANUP_PROMPT.format(nome=nome, secoes=secoes_texto),
                }],
            },
            # O Haiku escreve na casa de 100 tokens/s: o prazo cresce com o teto.
            timeout=20 + max_tokens / 100,
        )
        resp.raise_for_status()
        data = resp.json()
        uso = data.get("usage") or {}
        await custo_ia.registrar_avulso(
            origem=custo_ia.LIMPEZA_BULA, modelo=MODELO_LIMPEZA_BULA,
            tokens_in=uso.get("input_tokens"), tokens_out=uso.get("output_tokens"),
        )
        if data.get("stop_reason") == "max_tokens":
            # Bula pela metade é pior que bula sem formatação: a seção cortada
            # pode ser a de contraindicações (C21 do plano-correcoes-2).
            logger.warning("Limpeza da bula de %s cortada pelo limite de tokens; usando o texto bruto", nome)
            return secoes_texto
        formatada = data["content"][0]["text"].strip()
    except Exception as e:
        logger.warning(f"Falha ao limpar bula via LLM: {e}")
        # fallback: retorna texto bruto concatenado
        return secoes_texto

    faltando = _numeros_com_unidade(secoes_texto) - _numeros_com_unidade(formatada)
    if faltando:
        logger.warning(
            "Limpeza da bula de %s perdeu %d número(s) com unidade (%s); usando o texto bruto",
            nome, len(faltando), ", ".join(sorted(faltando)),
        )
        return secoes_texto
    await cache_service.set_json(chave, {"texto": formatada}, ttl=cache_service.TTL_BULA_LIMPA)
    return formatada


class PharmaDBService:

    def __init__(self):
        self.api_key = settings.pharmadb_api_key
        self._jwt_token: str | None = None
        self._token_obtained_at: float = 0.0
        self._redis: redis.Redis | None = None
        logger.info(f"PharmaDB init — configured={bool(self.api_key)}")

    # ── Redis ────────────────────────────────────────────────────────────────

    async def _get_redis(self) -> redis.Redis:
        if self._redis is None:
            # O MESMO cliente do resto da app — pool bloqueante, com timeouts. Era
            # um segundo pool de 20 conexões, sem timeout, só para o PharmaDB.
            from app.services.cache_service import _get_redis

            self._redis = _get_redis()
        return self._redis

    async def _cache_get(self, key: str) -> dict | list | None:
        try:
            r = await self._get_redis()
            data = await r.get(key)
            if data:
                return json.loads(data)
        except Exception as e:
            logger.warning(f"Redis cache get error: {e}")
        return None

    async def _cache_set(self, key: str, value: dict | list, ttl: timedelta) -> None:
        try:
            r = await self._get_redis()
            await r.setex(key, int(ttl.total_seconds()), json.dumps(value, ensure_ascii=False))
        except Exception as e:
            logger.warning(f"Redis cache set error: {e}")

    # ── Autenticação ─────────────────────────────────────────────────────────

    def _token_valid(self) -> bool:
        return bool(self._jwt_token) and (time.monotonic() - self._token_obtained_at) < TOKEN_LIFETIME_S

    async def _get_token(self) -> str:
        if self._token_valid():
            return self._jwt_token

        logger.info("PharmaDB auth — obtendo novo token")
        client = get_client()
        resp = await client.post(
            f"{BASE_URL}/auth/token",
            headers={"x-api-key": self.api_key},
            timeout=10,
        )
        logger.info(f"PharmaDB auth status: {resp.status_code}")
        resp.raise_for_status()
        self._jwt_token = resp.json()["access_token"]
        self._token_obtained_at = time.monotonic()
        return self._jwt_token

    # ── HTTP helpers ─────────────────────────────────────────────────────────

    async def _request(self, method: str, path: str, **kwargs) -> dict:
        """
        Executa uma requisição autenticada. Renova o token automaticamente
        e refaz a chamada uma vez em caso de 401 (token expirado server-side).
        """
        client = get_client()
        url = f"{BASE_URL}{path}"
        extra_headers = kwargs.pop("headers", {})

        async def _call() -> "httpx.Response":
            token = await self._get_token()
            headers = {"Authorization": f"Bearer {token}", **extra_headers}
            return await client.request(method, url, headers=headers, timeout=15, **kwargs)

        async def _com_retry_de_token() -> "httpx.Response":
            resp = await _call()
            if resp.status_code == 401:
                self._jwt_token = None
                resp = await _call()
            resp.raise_for_status()
            return resp

        # Sob disjuntor: quando o PharmaDB está lento, cada consulta esperaria
        # 15s antes de desistir. Depois de 5 falhas seguidas o circuito abre e
        # as chamadas falham na hora, devolvendo a degradação que o orquestrador
        # já sabe mostrar ("checagem de interações temporariamente indisponível").
        resp = await circuit_breaker.pharmadb.chama(_com_retry_de_token)
        return resp.json()

    async def _get(self, path: str, params: dict | None = None) -> dict:
        return await self._request("GET", path, params=params)

    async def _post(self, path: str, body: dict) -> dict:
        return await self._request("POST", path, json=body)


    # ── Princípios Ativos ─────────────────────────────────────────────────────

    async def buscar_pa(self, nome: str) -> dict | None:
        """Busca PA por nome genérico/DCB. Retorna {pa_id, nome_dcb, codigo_atc, total_interacoes}."""
        cache_key = f"pharmadb:pa:nome:{nome.lower().strip()}"
        cached = await self._cache_get(cache_key)
        if cached:
            return cached

        try:
            data = await self._get("/v1/principios-ativos/busca", {"q": nome, "per_page": 5})
            items = data.get("items", [])
            if not items:
                return None

            pa = items[0]
            try:
                detalhe = await self._get(f"/v1/principios-ativos/{pa['id']}")
                result = {
                    "pa_id": detalhe["id"],
                    "nome_dcb": detalhe["nome_dcb"],
                    "codigo_atc": detalhe.get("codigo_atc"),
                    "total_interacoes": detalhe.get("total_interacoes", 0),
                }
            except Exception:
                result = {"pa_id": pa["id"], "nome_dcb": pa["nome_dcb"], "codigo_atc": None, "total_interacoes": 0}

            await self._cache_set(cache_key, result, TTL_PA)
            return result
        except Exception as e:
            return _nao_encontrado_ou_levanta(f"princípio ativo '{nome}'", e)

    # ── Produtos ──────────────────────────────────────────────────────────────

    async def buscar_produto(self, nome: str) -> dict | None:
        """Busca produto por nome (comercial ou genérico). Retorna dados completos."""
        cache_key = f"pharmadb:produto:busca:{nome.lower().strip()}"
        cached = await self._cache_get(cache_key)
        if cached:
            return cached

        try:
            data = await self._get("/v1/produtos/busca", {"q": nome, "per_page": 5})
            items = data.get("items", [])
            if not items:
                return None

            prod = items[0]
            result = {
                "produto_id": prod["id"],
                "nome": prod["nome"],
                "laboratorio": prod.get("laboratorio"),
                "tarja": prod.get("tarja"),
                "categoria_regulatoria": prod.get("categoria_regulatoria"),
                "principios_ativos": prod.get("principios_ativos", []),
            }
            await self._cache_set(cache_key, result, TTL_PRODUTO)
            return result
        except Exception as e:
            return _nao_encontrado_ou_levanta(f"produto '{nome}'", e)

    # ── Interações ────────────────────────────────────────────────────────────

    async def _interacoes_do_pa(self, pa_id) -> list:
        """Interações de um princípio ativo, com cache. Levanta em erro (o caller loga)."""
        cache_key = f"pharmadb:interacoes:pa:{pa_id}"
        interacoes_pa = await self._cache_get(cache_key)
        if interacoes_pa is None:
            data = await self._get(f"/v1/interacoes/pa/{pa_id}", {"per_page": 200})
            interacoes_pa = data.get("interacoes", [])
            await self._cache_set(cache_key, interacoes_pa, TTL_INTERACOES)
        return interacoes_pa

    async def checar_interacoes(self, nomes_genericos: list[str]) -> dict:
        """
        Recebe nomes genéricos (já normalizados pelo extrator).
        Fluxo: nome → pa_id → /interacoes/pa/{id} filtrando pelos outros pa_ids.
        """
        if len(nomes_genericos) < 2:
            return {
                "status": "sem_interacao",
                "message": "É necessário informar pelo menos 2 medicamentos para checar interações.",
                "medicamentos_encontrados": [],
                "interacoes": [],
            }

        # 1. Resolver pa_ids (em paralelo: uma requisição por medicamento)
        pas = []
        nao_encontrados = []
        pa_results = await asyncio.gather(
            *(self.buscar_pa(nome) for nome in nomes_genericos),
            return_exceptions=True,
        )
        for nome, pa in zip(nomes_genericos, pa_results):
            if isinstance(pa, BaseException):
                # Mesma regra das interações, um passo antes: o fármaco cuja
                # busca FALHOU ia para `nao_encontrados`, e com a base fora do ar
                # o médico lia "Encontrei apenas 0 fármaco(s) na base".
                logger.error("Falha ao resolver o PA de '%s' — checagem abortada: %s", nome, pa)
                raise InteracoesIndisponiveisError(
                    f"não foi possível consultar o princípio ativo de {nome}"
                ) from pa
            elif pa:
                pas.append(pa)
            else:
                nao_encontrados.append(nome)

        if len(pas) < 2:
            return {
                "status": "insuficiente",
                "message": f"Encontrei apenas {len(pas)} fármaco(s) na base. Preciso de pelo menos 2.",
                "medicamentos_encontrados": [p["nome_dcb"] for p in pas],
                "nao_encontrados": nao_encontrados,
                "interacoes": [],
            }

        pa_ids = {p["pa_id"] for p in pas}

        # 2. Para cada PA, buscar interações e filtrar onde pa_b está no nosso conjunto
        interacoes_encontradas = []
        pares_vistos: set[tuple] = set()

        # Busca em paralelo; a deduplicação abaixo continua sequencial na ordem de `pas`
        # para manter o resultado determinístico.
        interacoes_por_pa = await asyncio.gather(
            *(self._interacoes_do_pa(pa["pa_id"]) for pa in pas),
            return_exceptions=True,
        )

        # Uma consulta que FALHOU não é uma consulta sem resultado.
        #
        # Antes, a exceção era logada e o laço seguia com `continue`: o PA ficava
        # como se não tivesse interação nenhuma. Com todas as consultas falhando,
        # `alertas` saía vazio e a função devolvia `status="sem_interacao"` — que
        # o formatador renderiza como "🟢 Nenhuma interação conhecida encontrada".
        # Ou seja: o PharmaDB caía e o médico lia uma luz verde, que é uma
        # afirmação clínica FALSA sobre risco de prescrição.
        #
        # Propagar é o certo: `_handle_pharma_check` já sabe tratar isso — avisa
        # que a checagem automática está indisponível e cai para
        # CLINICAL_REASONING marcado como `is_fallback`. Aquele caminho existia e
        # só não era alcançado, porque a falha morria aqui dentro.
        #
        # Qualquer falha invalida a checagem, não só a falha total: se a consulta
        # da varfarina falhou e a do AAS não, não há como afirmar que os dois não
        # interagem. "Verifiquei metade" não é uma resposta que sirva.
        for pa, interacoes_pa in zip(pas, interacoes_por_pa):
            if isinstance(interacoes_pa, BaseException):
                logger.error(
                    "Falha ao buscar interações do PA %s — checagem abortada: %s",
                    pa["pa_id"], interacoes_pa,
                )
                raise InteracoesIndisponiveisError(
                    f"não foi possível consultar as interações de {pa['nome_dcb']}"
                ) from interacoes_pa
            for interacao in interacoes_pa:
                pa_b_id = interacao.get("pa_b", {}).get("id")
                if pa_b_id not in pa_ids or pa_b_id == pa["pa_id"]:
                    continue
                par = tuple(sorted([pa["pa_id"], pa_b_id]))
                if par in pares_vistos:
                    continue
                pares_vistos.add(par)
                interacoes_encontradas.append(interacao)

        # 3. Montar alertas com semáforo
        alertas = []
        for interacao in interacoes_encontradas:
            gravidade = interacao.get("gravidade", "leve")
            semaforo = SEMAFORO.get(gravidade, SEMAFORO["leve"])
            refs = interacao.get("referencias", [])
            alertas.append({
                "pa_a": interacao.get("pa_a", {}).get("nome_dcb", ""),
                "pa_b": interacao.get("pa_b", {}).get("nome_dcb", ""),
                "gravidade": gravidade,
                "semaforo_level": semaforo["level"],
                "semaforo_color": semaforo["color"],
                "semaforo_emoji": semaforo["emoji"],
                "tipo_interacao": interacao.get("tipo_interacao", ""),
                "efeito_clinico": interacao.get("efeito_clinico", ""),
                "mecanismo": interacao.get("mecanismo", ""),
                "manejo_clinico": interacao.get("manejo_clinico", ""),
                "descricao_estendida": interacao.get("descricao_estendida_pt", ""),
                "referencias": refs,
            })

        alertas.sort(key=lambda x: x["semaforo_level"], reverse=True)

        if not alertas:
            return {
                "status": "sem_interacao",
                "message": "Nenhuma interação conhecida encontrada entre os fármacos informados.",
                "medicamentos_encontrados": [p["nome_dcb"] for p in pas],
                "nao_encontrados": nao_encontrados,
                "interacoes": [],
            }

        return {
            "status": "interacoes_encontradas",
            "total_interacoes": len(alertas),
            "medicamentos_encontrados": [p["nome_dcb"] for p in pas],
            "nao_encontrados": nao_encontrados,
            "interacoes": alertas,
        }

    # ── Bulas ─────────────────────────────────────────────────────────────────

    async def _buscar_itens_de_bula(self, nome: str, tipo: str) -> list[dict]:
        """
        Todas as bulas de um `tipo` que a busca devolve, até `MAX_PAGINAS_BULA` páginas.

        A busca por princípio ativo devolve dezenas de produtos (nimesulida: 80
        bulas de profissional, dipirona: 261), em ordem de id interno. Ler só a
        primeira página deixava o medicamento de referência de fora.
        """
        itens: list[dict] = []
        for pagina in range(1, MAX_PAGINAS_BULA + 1):
            data = await self._get(
                "/v1/bulas/busca",
                {"q": nome, "per_page": POR_PAGINA_BULA, "page": pagina, "tipo": tipo},
            )
            lote = data.get("items", [])
            itens.extend(lote)
            total = data.get("total")
            if len(lote) < POR_PAGINA_BULA or (total is not None and len(itens) >= total):
                break
        return itens

    async def _produtos_por_id(self, produto_ids: list[int]) -> dict[int, dict]:
        """
        Categoria regulatória, laboratório e princípios ativos, numa chamada de batch.

        Uma chamada só (até 100 ids): o PharmaDB tem cota DIÁRIA de requisições.
        Quem chama põe as marcas na frente — é entre elas que está a referência.

        É enriquecimento, não a consulta em si: se falhar, a bula ainda sai, só
        que escolhida pelo nome em vez da categoria. Por isso a falha é logada e
        engolida aqui, em vez de virar "PharmaDB indisponível".
        """
        if not produto_ids:
            return {}
        try:
            resposta = await self._post(
                "/v1/produtos/batch", {"produto_ids": produto_ids[:MAX_IDS_BATCH_PRODUTOS]}
            )
        except Exception as e:
            logger.warning("PharmaDB: batch de produtos falhou (%s: %s) — bula escolhida pelo nome",
                           type(e).__name__, e)
            return {}
        return {p["id"]: p for p in resposta.get("produtos", []) if "id" in p}

    async def _total_genericos(self, produto_ids: list[int]) -> dict[int, int]:
        """
        Quantos genéricos cada produto tem — para achar, entre as marcas de
        referência, a verdadeira. Enriquecimento: falha vira ausência (desempata
        pelo id), não erro.

        Uma por vez, de propósito. Em paralelo, 30 dessas estouraram o limite do
        PharmaDB (429) e ABRIRAM O DISJUNTOR — bula, receita e interações fora
        do ar para todos os médicos por 30s, por causa de um desempate.
        """
        contagem: dict[int, int] = {}
        for pid in produto_ids[:MAX_MARCAS_DESEMPATE]:
            try:
                resposta = await self._get(f"/v1/produtos/{pid}/genericos")
            except Exception as e:
                logger.warning("PharmaDB: genéricos do produto %s indisponíveis (%s) — "
                               "desempate de referência interrompido", pid, type(e).__name__)
                break
            contagem[pid] = int(resposta.get("total_genericos") or 0)
        return contagem

    async def buscar_bula(self, nome: str) -> dict | None:
        """
        Busca a bula de um medicamento por nome (comercial ou princípio ativo).

        Prioriza bula de profissional; sem ela, usa a de paciente e marca
        `apenas_paciente` (o formatador avisa o médico).

        QUAL BULA, ENTRE DEZENAS
        Buscar "nimesulida" devolve bula de 40+ produtos. Antes pegava-se a
        primeira da lista — a de menor id interno, que era a CIMELIDE (Cimed) — e
        ela abria a resposta como título, com o laboratório na linha de baixo. Um
        médico leu isso como produto patrocinado. Agora a escolha tem critério
        (ver `_escolher_bula`): busca por princípio ativo usa o medicamento de
        referência, depois um genérico; busca por marca usa aquela marca.
        """
        cache_key = f"pharmadb:bula:v2:nome:{nome.lower().strip()}"
        cached = await self._cache_get(cache_key)
        if cached:
            return cached

        try:
            items = await self._buscar_itens_de_bula(nome, "profissional")
            apenas_paciente = not items
            if apenas_paciente:
                items = await self._buscar_itens_de_bula(nome, "paciente")
            if not items:
                return None
            if apenas_paciente:
                logger.info(f"Bula profissional não disponível para '{nome}' — usando bula de paciente")

            produtos = await self._produtos_por_id(_ids_para_batch(nome, items))
            escolha = _escolher_bula(nome, items, produtos)
            if escolha["referencias_empatadas"]:
                contagem = await self._total_genericos(escolha["referencias_empatadas"])
                escolha = _escolher_bula(nome, items, produtos, contagem)

            bula = await self._get(f"/v1/bulas/{escolha['item']['id']}")
            produto_bula = bula.get("produto") or {}
            produto_nome = produto_bula.get("nome") or escolha["item"].get("produto_nome") or nome

            result = {
                "bula_id": bula["id"],
                "tipo": bula["tipo"],
                "apenas_paciente": apenas_paciente,
                "titulo": escolha["principio_ativo"] or produto_nome,
                "busca_por_principio_ativo": escolha["principio_ativo"] is not None,
                "categoria_regulatoria": escolha["categoria_regulatoria"],
                "produto_nome": produto_nome,
                "laboratorio": produto_bula.get("laboratorio"),
                "principios_ativos": produto_bula.get("principios_ativos", []),
                "indicacoes": bula.get("texto_indicacoes"),
                "contraindicacoes": bula.get("texto_contraindicacoes"),
                "posologia": bula.get("texto_posologia"),
                "reacoes_adversas": bula.get("texto_reacoes_adversas"),
                "interacoes_texto": bula.get("texto_interacoes"),
            }

            await self._cache_set(cache_key, result, TTL_BULA)
            return result
        except Exception as e:
            return _nao_encontrado_ou_levanta(f"bula de '{nome}'", e)

    # ── Receita / Dispensação ─────────────────────────────────────────────────

    async def buscar_receita(self, nome: str) -> dict | None:
        """
        Retorna regime de dispensação conforme Portaria 344/98.
        Busca produto pelo nome e chama /produtos/{id}/receita.
        """
        cache_key = f"pharmadb:receita:nome:{nome.lower().strip()}"
        cached = await self._cache_get(cache_key)
        if cached:
            return cached

        try:
            produto = await self.buscar_produto(nome)
            if not produto:
                return None

            receita = await self._get(f"/v1/produtos/{produto['produto_id']}/receita")
            result = {
                "produto_nome": receita.get("produto_nome", produto["nome"]),
                "tarja": receita.get("tarja"),
                "tipo": receita.get("tipo"),
                "cor_receita": receita.get("cor_receita"),
                "requer_receita": receita.get("requer_receita"),
                "retencao": receita.get("retencao"),
                "vias": receita.get("vias"),
                "validade_dias": receita.get("validade_dias"),
                "lista_controle": receita.get("lista_controle"),
                "base_legal": receita.get("base_legal"),
                "observacao": receita.get("observacao"),
            }
            await self._cache_set(cache_key, result, TTL_RECEITA)
            return result
        except Exception as e:
            return _nao_encontrado_ou_levanta(f"receituário de '{nome}'", e)

    # ── Genéricos / Intercambiáveis ───────────────────────────────────────────

    async def buscar_genericos(self, nome: str) -> dict | None:
        """
        Lista genéricos e similares intercambiáveis com preço e % de economia.
        """
        cache_key = f"pharmadb:genericos:nome:{nome.lower().strip()}"
        cached = await self._cache_get(cache_key)
        if cached:
            return cached

        try:
            produto = await self.buscar_produto(nome)
            if not produto:
                return None

            data = await self._get(f"/v1/produtos/{produto['produto_id']}/genericos")
            result = {
                "produto_nome": data.get("produto_nome", produto["nome"]),
                "categoria_regulatoria": data.get("categoria_regulatoria"),
                "composicao_resumo": data.get("composicao_resumo", []),
                "pmc_referencia_centavos": data.get("pmc_referencia_centavos"),
                "total_genericos": data.get("total_genericos", 0),
                "total_similares": data.get("total_similares", 0),
                "genericos": data.get("genericos", []),
                "similares_intercambiaveis": data.get("similares_intercambiaveis", []),
            }
            await self._cache_set(cache_key, result, TTL_GENERICOS)
            return result
        except Exception as e:
            return _nao_encontrado_ou_levanta(f"genéricos de '{nome}'", e)

    # ── Histórico de Comercialização ──────────────────────────────────────────

    async def get_historico_comercializacao(self, produto_id: int) -> dict | None:
        cache_key = f"pharmadb:historico:{produto_id}"
        cached = await self._cache_get(cache_key)
        if cached:
            return cached

        try:
            data = await self._get(f"/v1/produtos/{produto_id}/historico-comercializacao")
            await self._cache_set(cache_key, data, TTL_PRODUTO)
            return data
        except Exception as e:
            return _nao_encontrado_ou_levanta(f"histórico do produto {produto_id}", e)

    async def mensagem_nao_encontrado(self, nome: str, contexto: str) -> str:
        """
        Tenta enriquecer a mensagem de "não encontrado" verificando se o produto
        existe na base mas foi descontinuado.
        contexto: 'bula' | 'receita' | 'generico'
        """
        produto = await self.buscar_produto(nome)
        if not produto:
            return f"⚠️ **{nome}** não encontrado na base PharmaDB. Verifique o nome do medicamento."

        historico = await self.get_historico_comercializacao(produto["produto_id"])
        if not historico:
            return f"⚠️ {contexto.capitalize()} de **{produto['nome']}** não disponível na base PharmaDB."

        if not historico.get("atualmente_comercializado", True):
            primeira = historico.get("primeira_deteccao_em", "")
            ultima = historico.get("ultima_deteccao_em", "")
            msg = f"⚠️ **{produto['nome']}** foi descontinuado e não está sendo comercializado."
            if ultima:
                msg += f" Última detecção na base: {ultima}."
            if primeira:
                msg += f" Registrado desde: {primeira}."
            return msg

        return f"⚠️ {contexto.capitalize()} de **{produto['nome']}** não disponível na base PharmaDB."

    # ── Formatadores ──────────────────────────────────────────────────────────

    def formatar_interacoes(self, resultado: dict) -> str:
        if resultado["status"] == "sem_interacao":
            meds = ", ".join(resultado.get("medicamentos_encontrados", []))
            return f"🟢 Nenhuma interação conhecida encontrada entre os fármacos informados ({meds})."

        if resultado["status"] == "insuficiente":
            msg = resultado["message"]
            if resultado.get("nao_encontrados"):
                msg += f"\n\nNão encontrados na base: {', '.join(resultado['nao_encontrados'])}"
            return f"⚠️ {msg}"

        linhas = ["## Checagem Farmacológica\n"]
        meds = ", ".join(resultado["medicamentos_encontrados"])
        linhas.append(f"**Fármacos analisados:** {meds}\n")

        if resultado.get("nao_encontrados"):
            linhas.append(f"⚠️ Não encontrados na base: {', '.join(resultado['nao_encontrados'])}\n")

        linhas.append(f"**Total de interações:** {resultado['total_interacoes']}\n")
        linhas.append("---\n")

        for alerta in resultado["interacoes"]:
            emoji = alerta["semaforo_emoji"]
            grav = alerta["gravidade"].upper()
            linhas.append(f"### {emoji} {alerta['pa_a']} ↔ {alerta['pa_b']} — **{grav}**\n")

            if alerta.get("tipo_interacao"):
                linhas.append(f"**Tipo:** {alerta['tipo_interacao']}\n")
            if alerta.get("efeito_clinico"):
                linhas.append(f"**Efeito clínico:** {alerta['efeito_clinico']}\n")
            if alerta.get("mecanismo"):
                linhas.append(f"**Mecanismo:** {alerta['mecanismo']}\n")
            if alerta.get("manejo_clinico"):
                linhas.append(f"**Manejo clínico:** {alerta['manejo_clinico']}\n")
            if alerta.get("descricao_estendida"):
                linhas.append(f"**Detalhes:** {alerta['descricao_estendida']}\n")

            refs = alerta.get("referencias", [])
            if refs:
                linhas.append("**Referências:**")
                for ref in refs:
                    linhas.append(f"- [{ref.get('text', 'Link')}]({ref.get('url', '')})")

            linhas.append("")

        return "\n".join(linhas)

    async def formatar_bula(self, bula: dict) -> str:
        """
        Busca por princípio ativo: o título é o PA, e a marca e o laboratório de
        onde saiu o texto vão para uma linha de fonte no fim. Busca por marca: o
        título é a marca, com laboratório e PA logo abaixo, porque foi ela que
        o médico pediu.
        """
        produto = bula["produto_nome"]
        nome = bula.get("titulo") or produto
        por_principio_ativo = bool(bula.get("busca_por_principio_ativo"))
        lab = bula.get("laboratorio") or ""
        pas = ", ".join(bula.get("principios_ativos", []))

        secoes_raw = {}
        for campo, titulo in [
            ("indicacoes", "Indicações"),
            ("contraindicacoes", "Contraindicações"),
            ("posologia", "Posologia"),
            ("reacoes_adversas", "Reações Adversas"),
            ("interacoes_texto", "Interações Medicamentosas"),
        ]:
            texto = bula.get(campo)
            if texto and texto.strip():
                secoes_raw[titulo] = texto.strip()

        if not secoes_raw:
            return f"## {nome}\n\n⚠️ Conteúdo da bula não disponível."

        # Limpar via LLM
        secoes_formatadas = await _limpar_secoes_bula(nome, secoes_raw)

        linhas = [f"## {nome}"]
        if not por_principio_ativo:
            if lab:
                linhas.append(f"**Laboratório:** {lab}")
            if pas:
                linhas.append(f"**Princípios ativos:** {pas}")
        if bula.get("apenas_paciente"):
            linhas.append("> ⚠️ Bula de profissional não disponível na base — exibindo bula de paciente.")
        linhas.append("---")
        linhas.append(secoes_formatadas)
        if por_principio_ativo:
            linhas.append("---")
            linhas.append(_linha_de_fonte(bula))

        return "\n\n".join(linhas)

    def formatar_receita(self, receita: dict) -> str:
        nome = receita.get("produto_nome", "Produto")
        linhas = [f"## Receituário — {nome}\n"]

        if not receita.get("requer_receita"):
            linhas.append("🟢 **Não requer receita médica** (venda livre).\n")
        else:
            cor = receita.get("cor_receita", "").capitalize()
            tipo = receita.get("tipo", "")
            linhas.append(f"📋 **Tipo de receita:** {tipo} ({cor})\n")

            if receita.get("retencao"):
                linhas.append("🔒 **Retenção de receita:** Sim\n")

            if receita.get("vias"):
                linhas.append(f"**Vias:** {receita['vias']}\n")

            if receita.get("validade_dias"):
                linhas.append(f"**Validade:** {receita['validade_dias']} dias\n")

            if receita.get("lista_controle"):
                linhas.append(f"**Lista de controle:** {receita['lista_controle']}\n")

        if receita.get("base_legal"):
            linhas.append(f"**Base legal:** {receita['base_legal']}\n")

        if receita.get("observacao"):
            linhas.append(f"\n> {receita['observacao']}\n")

        return "\n".join(linhas)

    def formatar_genericos(self, data: dict) -> str:
        nome = data.get("produto_nome", "Produto")
        linhas = [f"## Genéricos e Similares — {nome}\n"]

        pmc = data.get("pmc_referencia_centavos")
        if pmc:
            linhas.append(f"**Preço de referência (PMC):** R$ {pmc / 100:.2f}\n")

        composicao = data.get("composicao_resumo", [])
        if composicao:
            linhas.append(f"**Composição:** {', '.join(composicao)}\n")

        genericos = data.get("genericos", [])
        similares = data.get("similares_intercambiaveis", [])

        if not genericos and not similares:
            linhas.append("\n⚠️ Nenhum genérico ou similar intercambiável encontrado na base.\n")
            return "\n".join(linhas)

        if genericos:
            linhas.append(f"\n### Genéricos ({len(genericos)})\n")
            for g in genericos[:10]:
                preco = f"R$ {g['pmc_centavos'] / 100:.2f}" if g.get("pmc_centavos") else "—"
                economia = f" *(economia de {g['economia_pct']:.0f}%)*" if g.get("economia_pct") else ""
                linhas.append(f"- **{g['nome']}** ({g.get('laboratorio', '—')}) — {preco}{economia}")

        if similares:
            linhas.append(f"\n### Similares intercambiáveis ({len(similares)})\n")
            for s in similares[:10]:
                preco = f"R$ {s['pmc_centavos'] / 100:.2f}" if s.get("pmc_centavos") else "—"
                economia = f" *(economia de {s['economia_pct']:.0f}%)*" if s.get("economia_pct") else ""
                linhas.append(f"- **{s['nome']}** ({s.get('laboratorio', '—')}) — {preco}{economia}")

        return "\n".join(linhas)


# ── Singleton ────────────────────────────────────────────────────────────────

_pharmadb = PharmaDBService()


def get_pharmadb_service() -> PharmaDBService:
    return _pharmadb
