"""
Médico 360 — Validação Científica via PubMed (Etapa 4 do Orquestrador).

Pipeline (duas trilhas paralelas):
  Trilha A: extrai citações da resposta do Claude → verifica cada uma no PubMed
  Trilha B: busca guidelines publicadas nos últimos 24 meses sobre o mesmo tópico
             → detecta diretrizes pós-cutoff do modelo (outdated_alert)

Confidence score baseado em fatos verificáveis, não em cosine similarity.

Regras atendidas:
  RN-ORC-003: busca PMIDs reais, sinaliza não verificado
  Seção 7: timeout 15s com fallback "sem validação + alerta"
"""

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field

import httpx

from app.core.config import get_settings
from app.core.http_client import get_client
from app.services import cache_service

logger = logging.getLogger(__name__)
settings = get_settings()

PUBMED_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"


class _Cadencia:
    """Espaça as chamadas ao eutils para não estourar a cota da NCBI.

    A NCBI aceita 3 requisições por segundo sem chave e 10 com chave, POR IP — e
    responde ao excesso com 429 e, se insistir, bloqueio do endereço. Cada
    resposta clínica dispara várias consultas (uma por diretriz citada, mais a
    busca de diretrizes novas), então bastavam uma ou duas perguntas por segundo
    para a validação de referências cair PARA TODOS os médicos ao mesmo tempo.

    Reserva o próximo horário livre de forma síncrona (sem `await` entre ler e
    gravar, então não precisa de trava num event loop só) e dorme até ele. Sob
    rajada a fila cresce e quem estoura é o `timeout_s` de `validate_with_pubmed`,
    que já degrada para "sem validação" — muito melhor que o bloqueio do IP.

    O teto é POR PROCESSO. Ao subir workers, dividir a taxa pelo número deles.
    """

    def __init__(self, por_segundo: float):
        self._intervalo = 1.0 / por_segundo
        self._proximo = 0.0

    async def esperar(self) -> None:
        agora = time.monotonic()
        horario = max(agora, self._proximo)
        self._proximo = horario + self._intervalo
        if horario > agora:
            await asyncio.sleep(horario - agora)


# Margem abaixo do teto oficial (10/s e 3/s): o relógio deles não é o nosso.
_cadencia_com_chave = _Cadencia(por_segundo=8)
_cadencia_sem_chave = _Cadencia(por_segundo=2.5)


async def vez_no_pubmed() -> None:
    cadencia = _cadencia_com_chave if settings.pubmed_api_key else _cadencia_sem_chave
    await cadencia.esperar()

CLINICAL_MODES = {"QUICK_SEARCH", "CLINICAL_REASONING"}


# ── Tipos ─────────────────────────────────────────────────────────────────────

@dataclass
class PubMedArticle:
    pmid: str
    article_title: str
    abstract_snippet: str
    relevance_score: float = 0.0


@dataclass
class VerifiedCitation:
    title: str        # como aparece na resposta do Claude
    pmid: str | None  # None se não encontrada no PubMed
    verified: bool


@dataclass
class ValidationResult:
    confidence_score: float
    cited_guidelines_verified: list[VerifiedCitation] = field(default_factory=list)
    newer_guidelines_found: list[PubMedArticle] = field(default_factory=list)
    outdated_alert: bool = False      # True se há guidelines mais novas que o Claude não citou
    low_evidence_alert: bool = False  # True se score < 0.5
    fallback: bool = False
    strict_filter_used: bool = True   # sempre True nesse pipeline


# ── Passo 1: Extrair citações da resposta ────────────────────────────────────

# Teto do texto mandado ao extrator. Era `agent_response[:3000]`, e os prompts
# dos modos clínicos mandam listar as referências NO FIM: numa resposta longa,
# a lista ficava de fora e a validação não achava citação nenhuma (C19).
TETO_TEXTO_EXTRACAO = 6000
_EMENDA = "\n\n[...]\n\n"


def trecho_para_extracao(texto: str, teto: int = TETO_TEXTO_EXTRACAO) -> str:
    """Cabeça (um terço do teto) e cauda (dois terços), onde ficam as referências."""
    if len(texto) <= teto:
        return texto
    cabeca = teto // 3
    return texto[:cabeca] + _EMENDA + texto[-(teto - cabeca):]

async def _extract_citations(client: httpx.AsyncClient, agent_response: str) -> list[str]:
    """
    Pede a um modelo pequeno que extraia as referências de guidelines/diretrizes
    mencionadas na resposta clínica. Retorna lista de strings brutas.

    É a PRIMEIRA etapa do pipeline: se ela falha, `_run_validation` retorna antes
    de qualquer chamada ao eutils e o PubMed nunca chega a ser consultado.
    """
    resp = await client.post(
        "https://api.openai.com/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {settings.openai_api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": "gpt-5.4-nano",
            # `max_completion_tokens`, não `max_tokens`: a família gpt-5 recusa o
            # parâmetro antigo com HTTP 400. Este arquivo escapou da migração
            # gpt-5 (tinha um único commit, o original) e o `except` amplo de
            # `validate_with_pubmed` transformava o 400 em `fallback=True` com as
            # listas vazias — então a seção "Referências verificadas no PubMed"
            # nunca renderizava, em NENHUMA resposta, sem um erro visível.
            #
            # É o mesmo defeito que esvaziou a tabela `semantic_cache`; ver o
            # comentário em `semantic_cache_service.py`. Se um terceiro caller
            # aparecer, vale extrair o payload para um helper comum.
            "max_completion_tokens": 300,
            "temperature": 0,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Extract all references cited in the medical text below. Include: "
                        "(1) clinical guidelines and official recommendations, "
                        "(2) landmark/seminal scientific papers cited with author names. "
                        "Return a JSON array of strings. For guidelines use the title as cited. "
                        "For papers with authors use format 'Author et al. Journal Year' "
                        "(e.g. 'Graus et al. Lancet Neurol 2016'). "
                        "Ignore vague mentions without a specific reference. "
                        'Example: ["2022 AHA/ACC/HFSA Heart Failure Guideline", '
                        '"Graus et al. Lancet Neurol 2016", '
                        '"Diretriz Brasileira de IC 2018"]. '
                        "Return an empty array [] if none are found."
                    ),
                },
                {"role": "user", "content": trecho_para_extracao(agent_response)},
            ],
        },
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"] or "[]"

    # extrai o array JSON mesmo que venha com texto extra
    match = re.search(r"\[.*\]", content, re.DOTALL)
    if not match:
        return []
    try:
        return json.loads(match.group())
    except json.JSONDecodeError:
        return []


# ── Trilha A: Verificar citações no PubMed ───────────────────────────────────

_STOP_WORDS = {
    "the", "for", "of", "and", "in", "on", "with", "a", "an", "to", "from",
    "at", "by", "or", "is", "are", "was", "were", "its", "their", "this",
    "guidelines", "guideline", "practice", "clinical", "management",
    "treatment", "diagnosis", "international", "national", "consensus",
    "recommendations", "statement", "care", "update", "society", "american",
    "european", "brazilian", "heart", "failure",  # muito genérico isolado
}


def _build_keyword_query(citation: str) -> str:
    """Extrai 3-4 termos clínicos significativos da citação para busca fallback."""
    # remove abreviações entre parênteses: "(Sepsis-3)" → ""
    text = re.sub(r"\([^)]+\)", "", citation)
    # remove pontuação e anos
    text = re.sub(r"[\"\',\.\-/]|\b\d{4}\b", " ", text)
    words = [w for w in text.split() if w.lower() not in _STOP_WORDS and len(w) > 3]
    key_terms = words[:4]
    return " AND ".join(key_terms) if key_terms else citation[:80]


async def _verify_citation(
    client: httpx.AsyncClient, citation: str
) -> VerifiedCitation:
    """
    Busca uma citação no PubMed em duas tentativas:
    1. Título exato via [tiab]
    2. Fallback com 3-4 termos-chave + filtro de guideline/consensus
    """
    clean = re.sub(r"[\"']", "", citation)[:200]

    # Cache: a verificação de uma mesma citação é determinística por ~30 dias.
    cache_key = cache_service.make_key("pubmed_cite", clean)
    cached = await cache_service.get_json(cache_key)
    if cached is not None:
        return VerifiedCitation(
            title=cached.get("title", citation),
            pmid=cached.get("pmid"),
            verified=bool(cached.get("verified")),
        )

    base_params = {"db": "pubmed", "retmax": "1", "retmode": "json", "sort": "relevance"}
    if settings.pubmed_api_key:
        base_params["api_key"] = settings.pubmed_api_key

    author_match = re.match(r"^([A-Za-z]+)", clean)
    year_match = re.search(r"\b(19|20)\d{2}\b", clean)

    if author_match and year_match and "et al" in clean.lower():
        # formato "Autor et al. Journal Ano" → autor + ano é suficientemente preciso
        author = author_match.group(1)
        year = year_match.group(0)
        searches = [f"{author}[author] AND {year}[pdat]"]
    else:
        searches = [
            f"{clean}[tiab]",
            f"{_build_keyword_query(citation)} AND "
            f'("guideline"[pt] OR "practice guideline"[pt] OR "consensus"[tiab])',
        ]

    try:
        for term in searches:
            await vez_no_pubmed()
            res = await client.get(
                f"{PUBMED_BASE}/esearch.fcgi",
                params={**base_params, "term": term},
            )
            res.raise_for_status()
            pmids = res.json().get("esearchresult", {}).get("idlist", [])
            if pmids:
                result = VerifiedCitation(title=citation, pmid=pmids[0], verified=True)
                await cache_service.set_json(
                    cache_key,
                    {"title": citation, "pmid": pmids[0], "verified": True},
                    cache_service.TTL_PUBMED,
                )
                return result
    except Exception as exc:
        logger.debug("[PubMed] Erro verificando citação '%s': %s", citation[:60], exc)
        # não cacheia falhas de rede (podem ser transitórias)
        return VerifiedCitation(title=citation, pmid=None, verified=False)

    # citação não encontrada → cacheia por 24h (não 30 dias) para retentar depois
    await cache_service.set_json(
        cache_key,
        {"title": citation, "pmid": None, "verified": False},
        86400,
    )
    return VerifiedCitation(title=citation, pmid=None, verified=False)


async def _verify_all_citations(
    client: httpx.AsyncClient, citations: list[str]
) -> list[VerifiedCitation]:
    """Verifica todas as citações em paralelo."""
    if not citations:
        return []
    results = await asyncio.gather(
        *[_verify_citation(client, c) for c in citations],
        return_exceptions=True,
    )
    return [r for r in results if isinstance(r, VerifiedCitation)]


# ── Trilha B: Buscar guidelines recentes no PubMed ───────────────────────────

async def _fetch_recent_guidelines(
    client: httpx.AsyncClient,
    topic: str,
    verified_pmids: set[str],
) -> list[PubMedArticle]:
    """
    Busca guidelines publicadas nos últimos 24 meses sobre o tópico.
    Filtra as que já foram citadas e verificadas (são novidades reais).
    """
    # traduz tópico PT→EN de forma simples substituindo termos comuns
    # (evita uma chamada LLM extra — o tópico já vem do specialty_detector)
    params = {
        "db": "pubmed",
        "term": (
            f'{topic} AND ("guideline"[pt] OR "practice guideline"[pt]) '
            f'AND "last 2 years"[dp] AND hasabstract[text]'
        ),
        "retmax": "3",
        "retmode": "json",
        "sort": "relevance",
    }
    if settings.pubmed_api_key:
        params["api_key"] = settings.pubmed_api_key

    try:
        await vez_no_pubmed()
        res = await client.get(f"{PUBMED_BASE}/esearch.fcgi", params=params)
        res.raise_for_status()
        pmids = res.json().get("esearchresult", {}).get("idlist", [])

        # remove PMIDs já verificados nas citações do Claude
        new_pmids = [p for p in pmids if p not in verified_pmids]
        if not new_pmids:
            return []

        return await _fetch_article_titles(client, new_pmids)
    except Exception as exc:
        logger.debug("[PubMed] Erro buscando guidelines recentes: %s", exc)
        return []


async def _fetch_article_titles(
    client: httpx.AsyncClient, pmids: list[str]
) -> list[PubMedArticle]:
    """Busca títulos e snippets dos PMIDs via efetch XML."""
    if not pmids:
        return []

    params = {
        "db": "pubmed",
        "id": ",".join(pmids),
        "rettype": "abstract",
        "retmode": "xml",
    }
    if settings.pubmed_api_key:
        params["api_key"] = settings.pubmed_api_key

    await vez_no_pubmed()
    res = await client.get(f"{PUBMED_BASE}/efetch.fcgi", params=params)
    res.raise_for_status()

    articles = []
    for block in res.text.split("<PubmedArticle>")[1:]:
        pmid_m = re.search(r"<PMID[^>]*>(\d+)</PMID>", block)
        title_m = re.search(r"<ArticleTitle>([^<]+)</ArticleTitle>", block)
        abstract_m = re.search(r"<AbstractText[^>]*>([\s\S]*?)</AbstractText>", block)
        if pmid_m:
            abstract = ""
            if abstract_m:
                abstract = re.sub(r"<[^>]+>", "", abstract_m.group(1))[:400]
            articles.append(PubMedArticle(
                pmid=pmid_m.group(1),
                article_title=title_m.group(1) if title_m else "Título não disponível",
                abstract_snippet=abstract,
            ))
    return articles


# ── Passo 3: Calcular confidence_score ───────────────────────────────────────

def _calculate_score(
    verified: list[VerifiedCitation],
    newer: list[PubMedArticle],
) -> float:
    """
    Score baseado em fatos verificáveis. Recompensa verificações, não pune ausências
    (diretrizes brasileiras/regionais são válidas mas não estão no PubMed).

      Sem citações na resposta        → 0.10
      Citações presentes (base)       → 0.60
      +0.10 por citação verificada    → max +0.30
      +0.10 se sem guidelines novas   → resposta atualizada
      -0.15 por guideline mais nova   → modelo desatualizado
    """
    if not verified:
        return 0.10

    n_verified = sum(1 for c in verified if c.verified)
    up_to_date_bonus = 0.10 if not newer else 0.0
    penalty = 0.15 * len(newer)

    score = 0.60 + min(n_verified * 0.10, 0.30) + up_to_date_bonus - penalty
    return round(max(score, 0.10), 2)


# ── Pipeline interno ──────────────────────────────────────────────────────────

async def _run_validation(agent_response: str, topic: str) -> ValidationResult:
    client = get_client()

    # Passo 1: extrai citações da resposta
    citations = await _extract_citations(client, agent_response)
    logger.debug("[PubMed] Citações extraídas: %s", citations)

    if not citations:
        return ValidationResult(
            confidence_score=0.10,
            low_evidence_alert=True,
        )

    # Trilha A + Trilha B em paralelo
    verified, newer = await asyncio.gather(
        _verify_all_citations(client, citations),
        _fetch_recent_guidelines(
            client,
            topic or agent_response[:100],
            verified_pmids=set(),  # placeholder — preenchido abaixo
        ),
    )

    # remove das novidades os PMIDs que já foram verificados
    verified_pmids = {c.pmid for c in verified if c.pmid}
    newer = [a for a in newer if a.pmid not in verified_pmids]

    confidence = _calculate_score(verified, newer)

    return ValidationResult(
        confidence_score=confidence,
        cited_guidelines_verified=verified,
        newer_guidelines_found=newer,
        outdated_alert=len(newer) > 0,
        low_evidence_alert=confidence < 0.5,
        fallback=False,
        strict_filter_used=True,
    )


# ── Entrada pública ───────────────────────────────────────────────────────────

def _result_to_dict(r: ValidationResult) -> dict:
    return {
        "confidence_score": r.confidence_score,
        "cited_guidelines_verified": [
            {"title": c.title, "pmid": c.pmid, "verified": c.verified}
            for c in r.cited_guidelines_verified
        ],
        "newer_guidelines_found": [
            {"pmid": a.pmid, "article_title": a.article_title,
             "abstract_snippet": a.abstract_snippet, "relevance_score": a.relevance_score}
            for a in r.newer_guidelines_found
        ],
        "outdated_alert": r.outdated_alert,
        "low_evidence_alert": r.low_evidence_alert,
        "fallback": r.fallback,
        "strict_filter_used": r.strict_filter_used,
    }


def _dict_to_result(d: dict) -> ValidationResult:
    return ValidationResult(
        confidence_score=d["confidence_score"],
        cited_guidelines_verified=[
            VerifiedCitation(title=c["title"], pmid=c["pmid"], verified=c["verified"])
            for c in d.get("cited_guidelines_verified", [])
        ],
        newer_guidelines_found=[
            PubMedArticle(pmid=a["pmid"], article_title=a["article_title"],
                          abstract_snippet=a["abstract_snippet"], relevance_score=a["relevance_score"])
            for a in d.get("newer_guidelines_found", [])
        ],
        outdated_alert=d.get("outdated_alert", False),
        low_evidence_alert=d.get("low_evidence_alert", False),
        fallback=d.get("fallback", False),
        strict_filter_used=d.get("strict_filter_used", True),
    )


async def validate_with_pubmed(
    agent_response: str,
    mode: str = "",
    topic: str = "",
    timeout_s: float = 15.0,
) -> ValidationResult:
    """
    Valida a resposta clínica via duas trilhas paralelas no PubMed.
    Modos não clínicos (PHARMA_CHECK, PRODUCTIVITY) retornam fallback imediato.
    """
    if mode and mode not in CLINICAL_MODES:
        return ValidationResult(confidence_score=0.0, fallback=True)

    cache_key = cache_service.make_key("pubmed_validate", agent_response, mode)
    cached = await cache_service.get_json(cache_key)
    if cached:
        return _dict_to_result(cached)

    try:
        result = await asyncio.wait_for(
            _run_validation(agent_response, topic),
            timeout=timeout_s,
        )
    except TimeoutError:
        # Timeout é operação normal: a validação tem orçamento de tempo e o
        # PubMed às vezes demora. Não merece ERROR.
        logger.warning("[PubMed] Fallback por timeout (%.1fs)", timeout_s)
        return ValidationResult(confidence_score=0.0, low_evidence_alert=True, fallback=True)
    except Exception as exc:
        # ERROR com stack trace, e o corpo da resposta quando for erro HTTP.
        #
        # Isto era um WARNING sem traceback, junto com o timeout. Foi o que
        # manteve invisível por toda a vida do arquivo um HTTP 400 determinístico
        # (`max_tokens` numa família de modelo que exige `max_completion_tokens`):
        # a validação falhava em 100% das respostas, a seção não renderizava, e o
        # log não dizia o suficiente para alguém desconfiar. Falha determinística
        # e falha intermitente não podem ter o mesmo nível.
        corpo = ""
        resposta = getattr(exc, "response", None)
        if resposta is not None:
            corpo = f" | resposta: {getattr(resposta, 'text', '')[:500]}"
        logger.error("[PubMed] Fallback por erro: %s%s", exc, corpo, exc_info=True)
        # não cacheia falbacks de erro/timeout — deve retentar na próxima requisição
        return ValidationResult(confidence_score=0.0, low_evidence_alert=True, fallback=True)

    if not result.fallback:
        has_verified = any(c.verified for c in result.cited_guidelines_verified)
        ttl = cache_service.TTL_PUBMED if has_verified else 86400
        await cache_service.set_json(cache_key, _result_to_dict(result), ttl)

    return result
