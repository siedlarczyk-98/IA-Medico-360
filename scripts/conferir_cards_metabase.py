"""
Compara `docs/dashboard-gerencial.sql` e `docs/dashboard-gerencial-rca.sql`
com o SQL salvo nos cards do Metabase.

C29 do docs/plano-correcoes-2.md. O arquivo é a cópia versionada do painel; o
card editado direto no Metabase descola dele sem ninguém ver. Este script só
LÊ: não altera card nenhum.

Cada bloco do arquivo diz o seu card:

    -- name: kpi_ativos_7d
    -- card: 13861

O segundo arquivo guarda os cards da aba "Números RCA", que leem o BigQuery da
Waid e por isso não rodam no Postgres do teste (tests/test_sql_dos_cards.py).

A comparação ignora comentários, espaços e o `;` final: o card costuma ter
comentários que o arquivo não tem, e isso não é deriva.

Uso (chave de API do Metabase: Admin > Settings > Authentication > API keys,
num grupo que só lê a coleção do painel):

    METABASE_URL=https://... METABASE_API_KEY=... python scripts/conferir_cards_metabase.py [--painel 1651]

Saída 0 quando tudo bate; 1 quando há deriva ou card do painel fora do arquivo.
"""

import argparse
import difflib
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

_DOCS = Path(__file__).resolve().parent.parent / "docs"
ARQUIVO = _DOCS / "dashboard-gerencial.sql"
ARQUIVO_RCA = _DOCS / "dashboard-gerencial-rca.sql"
PAINEL_PADRAO = 1651

_NOME = re.compile(r"^-- name:\s*(\S+)\s*$", re.M)
_CARD = re.compile(r"^-- card:\s*(\d+)\s*$", re.M)


def texto_dos_arquivos() -> str:
    """Os dois arquivos num texto só: um nome de bloco repetido entre eles dá erro."""
    return "\n".join(a.read_text(encoding="utf-8") for a in (ARQUIVO, ARQUIVO_RCA))


def _trechos(texto: str):
    marcas = list(_NOME.finditer(texto))
    for i, marca in enumerate(marcas):
        fim = marcas[i + 1].start() if i + 1 < len(marcas) else len(texto)
        yield marca.group(1), texto[marca.end():fim]


def blocos(texto: str) -> dict[str, str]:
    """`{nome: sql}`, sem as linhas só de comentário e sem o `;` final."""
    saida: dict[str, str] = {}
    for nome, trecho in _trechos(texto):
        if nome in saida:
            raise ValueError(f"bloco repetido: {nome}")
        linhas = [
            linha for linha in trecho.splitlines()
            if linha.strip() and not linha.lstrip().startswith("--")
        ]
        saida[nome] = "\n".join(linhas).strip().rstrip(";").strip()
    return saida


def cards(texto: str) -> dict[str, int]:
    """`{nome: id do card}` dos blocos que dizem o seu card."""
    saida: dict[str, int] = {}
    for nome, trecho in _trechos(texto):
        achado = _CARD.search(trecho)
        if achado:
            saida[nome] = int(achado.group(1))
    return saida


def _sem_comentarios(sql: str) -> list[str]:
    """Linhas do SQL sem comentário `--`, sem espaço sobrando e sem o `;` final."""
    linhas = []
    for linha in sql.splitlines():
        linha = re.sub(r"--.*$", "", linha)
        linha = " ".join(linha.split())
        if linha:
            linhas.append(linha)
    if linhas:
        linhas[-1] = linhas[-1].rstrip(";").rstrip()
    return [linha for linha in linhas if linha]


def normalizar(sql: str) -> str:
    return " ".join(" ".join(_sem_comentarios(sql)).split())


def diferenca(arquivo: str, card: str) -> str:
    """Vazio quando batem; senão, o diff das linhas sem comentários."""
    if normalizar(arquivo) == normalizar(card):
        return ""
    return "\n".join(difflib.unified_diff(
        _sem_comentarios(arquivo), _sem_comentarios(card),
        fromfile="arquivo", tofile="card", lineterm="",
    ))


def sql_do_card(card: dict) -> str | None:
    """O SQL nativo do card, nos dois formatos que a API devolve."""
    consulta = card.get("dataset_query") or {}
    nativo = consulta.get("native")
    if isinstance(nativo, dict) and isinstance(nativo.get("query"), str):
        return nativo["query"]
    for etapa in consulta.get("stages") or ():
        if isinstance(etapa, dict) and isinstance(etapa.get("native"), str):
            return etapa["native"]
    return None


def _get(url: str, chave: str, caminho: str) -> dict:
    pedido = urllib.request.Request(
        f"{url.rstrip('/')}/api/{caminho}", headers={"x-api-key": chave}
    )
    with urllib.request.urlopen(pedido, timeout=30) as resposta:  # noqa: S310 (URL vem do operador)
        return json.load(resposta)


def conferir(texto: str, buscar_card, cards_do_painel: set[int] | None) -> tuple[list[str], bool]:
    """Linhas do relatório e se está tudo em dia. `buscar_card(id) -> dict`."""
    sqls, ids = blocos(texto), cards(texto)
    relatorio: list[str] = []
    em_dia = True
    for nome, card_id in sorted(ids.items()):
        card = buscar_card(card_id)
        if card.get("archived"):
            relatorio.append(f"ARQUIVADO  {nome} (card {card_id})")
            em_dia = False
            continue
        diff = diferenca(sqls[nome], sql_do_card(card) or "")
        if diff:
            relatorio.append(f"DIFERENTE  {nome} (card {card_id}, {card.get('name')})\n{diff}")
            em_dia = False
        else:
            relatorio.append(f"ok         {nome} (card {card_id})")
    for nome in sorted(set(sqls) - set(ids)):
        relatorio.append(f"sem card   {nome}")
    for card_id in sorted((cards_do_painel or set()) - set(ids.values())):
        relatorio.append(f"FORA       card {card_id} está no painel e não no arquivo")
        em_dia = False
    return relatorio, em_dia


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--painel", type=int, default=PAINEL_PADRAO,
                        help="id do dashboard, para achar card que não está no arquivo")
    args = parser.parse_args()
    url, chave = os.environ.get("METABASE_URL"), os.environ.get("METABASE_API_KEY")
    if not url or not chave:
        print("Defina METABASE_URL e METABASE_API_KEY.", file=sys.stderr)
        return 2

    painel = _get(url, chave, f"dashboard/{args.painel}")
    do_painel = {d["card_id"] for d in painel.get("dashcards", []) if d.get("card_id")}
    relatorio, em_dia = conferir(
        texto_dos_arquivos(),
        lambda card_id: _get(url, chave, f"card/{card_id}"),
        do_painel,
    )
    print("\n".join(relatorio))
    return 0 if em_dia else 1


if __name__ == "__main__":
    sys.exit(main())
