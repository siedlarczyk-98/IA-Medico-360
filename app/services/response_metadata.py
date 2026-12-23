"""
Metadados de referência da resposta: fontes citadas e validação PubMed.

Vive em `InteractionResponse.extra_metadata` (JSONB que já existe e já é usado
assim pelo agregador), e não em colunas novas — não precisa de migration.

Por que o PubMed também vem para cá, se existe a tabela `pubmed_validations`:
aquela tabela não distingue de forma confiável uma citação *verificada* de uma
*diretriz mais recente*. As duas são gravadas com `relevance_score=0.0` quando
a citação não foi verificada, e `abstract_snippet` pode ser nulo nos dois
casos. Ou seja, ela serve para análise, mas não permite reconstruir as duas
listas que a interface mostra separadamente. O JSONB guarda a forma exata que
a tela consome.

As funções ficam num módulo só porque `/query` e `/stream` precisam das duas —
e todo o resto que os dois compartilham já divergiu por ter sido copiado.
"""

from typing import Any

from app.core.citacoes_fonte import Citacao, para_json
from app.core.citacoes_fonte import normalizar as normalizar_citacoes


def build_response_metadata(
    *,
    pubmed: Any = None,
    citations: list[Citacao] | None = None,
    tool_usage: dict | None = None,
    truncada: bool = False,
    rastreio: dict | None = None,
) -> dict | None:
    """
    Monta o `extra_metadata` de uma InteractionResponse.

    Devolve None quando não há nada a guardar, para não encher o banco de
    objetos vazios — a coluna é nullable e o leitor trata a ausência.

    `pubmed` é o resultado de `validate_with_pubmed` (duck-typed de propósito:
    o módulo não deve importar o serviço de PubMed só para uma anotação).
    """
    meta: dict = {}

    if citations:
        # Grava `[{"url", "title"}]`. O JSONB já gravado antes desta mudança tem
        # `["url"]` e continua assim — a normalização é na LEITURA, e vale para
        # sempre: ver `read_response_metadata` e `app/core/citacoes_fonte.py`.
        meta["citations"] = para_json(citations)

    # Consumo de ferramentas integradas (hoje só o Data Ocean/Maritaca).
    #
    # Guardado CRU — GB processados, páginas lidas, minutos de execução — e não
    # convertido em dólar. A tabela de preços dessas ferramentas ainda não está
    # no projeto, e um custo calculado com preço chutado é pior que custo
    # nenhum: ele parece certo nos relatórios. Com o dado bruto gravado desde o
    # primeiro dia, a conversão pode ser feita depois, retroativamente.
    if tool_usage:
        meta["tool_usage"] = dict(tool_usage)

    # Resposta cortada pelo limite de tokens (C21). Marcada para dar para contar
    # quantas são e em que modo, e decidir se o limite está baixo.
    if truncada:
        meta["truncada"] = True

    # Com que prompt, modo e esforço a resposta saiu, e por que parou (C35,
    # item 5). É o que liga um número da avaliação a uma versão de prompt.
    if rastreio:
        meta["rastreio"] = dict(rastreio)

    if pubmed is not None:
        cited = [
            {"title": c.title, "pmid": c.pmid, "verified": c.verified}
            for c in getattr(pubmed, "cited_guidelines_verified", [])
        ]
        newer = [
            {
                "pmid": a.pmid,
                "article_title": a.article_title,
                "abstract_snippet": a.abstract_snippet or None,
            }
            for a in getattr(pubmed, "newer_guidelines_found", [])
        ]
        # Só grava se houver conteúdo: um bloco "Referências verificadas" vazio
        # na tela é pior que bloco nenhum.
        if cited or newer:
            meta["pubmed_validation"] = {
                "cited_verified": cited,
                "newer_guidelines": newer,
            }

    return meta or None


def build_metadata_from_cached(payload: dict) -> dict | None:
    """
    Mesma coisa, a partir do payload guardado no cache semântico.

    O payload é o `done_payload` já serializado, então as listas do PubMed
    chegam como dicts (`cited_guidelines_verified`/`newer_guidelines_found`) e
    não como objetos — daí não dar para reusar `build_response_metadata`.

    Existe para que uma resposta servida do cache entre no histórico com as
    mesmas referências que a original: sem isto, quem recebesse o cache veria
    uma resposta sem fontes.
    """
    if not isinstance(payload, dict):
        return None

    meta: dict = {}

    citations = normalizar_citacoes(payload.get("citations"))
    if citations:
        meta["citations"] = citations

    cited = [
        {"title": c.get("title"), "pmid": c.get("pmid"), "verified": bool(c.get("verified"))}
        for c in payload.get("cited_guidelines_verified") or []
        if isinstance(c, dict)
    ]
    newer = [
        {
            "pmid": a.get("pmid"),
            # O payload do cache grava a chave como `title`; a UI espera
            # `article_title`. Aceita as duas para não depender da versão do
            # payload que foi gravada.
            "article_title": a.get("article_title") or a.get("title"),
            "abstract_snippet": a.get("abstract_snippet") or None,
        }
        for a in payload.get("newer_guidelines_found") or []
        if isinstance(a, dict)
    ]
    if cited or newer:
        meta["pubmed_validation"] = {"cited_verified": cited, "newer_guidelines": newer}

    return meta or None


def read_response_metadata(extra_metadata: Any) -> tuple[list[dict], dict | None]:
    """
    Lê `extra_metadata` de volta como (citations, pubmed_validation).

    Tolerante de propósito: conversas anteriores a esta mudança têm a coluna
    nula, e as do agregador têm só `citations`. Nenhum dos dois casos é erro —
    são respostas legítimas que simplesmente não têm referências guardadas.
    Não há backfill, então este caminho é permanente, não transitório.
    """
    if not isinstance(extra_metadata, dict):
        return [], None

    # Converte o legado `["url"]` e o atual `[{"url","title"}]` numa forma só.
    citations = normalizar_citacoes(extra_metadata.get("citations"))

    pubmed = extra_metadata.get("pubmed_validation")
    if not isinstance(pubmed, dict):
        pubmed = None

    return citations, pubmed
