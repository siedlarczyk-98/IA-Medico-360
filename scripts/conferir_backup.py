"""
Peças do backup automático (C8 do plano-correcoes-2), usadas pelo workflow
`.github/workflows/backup.yml`. Dois comandos:

    python -m scripts.conferir_backup lista < indice.txt > lista.txt
    python -m scripts.conferir_backup conferir --dsn "postgresql://..."

`lista` recebe o índice do dump (`pg_restore -l`) e tira as extensões que só
existem no Postgres do Railway (`pgaudit`, `pg_cron`). Sem isso, o restore no
Postgres do ensaio para na primeira delas. O resto do dump entra inteiro, e o
restore roda com `--exit-on-error`: qualquer outra falha derruba o ensaio.

`conferir` olha o banco RESTAURADO, e só ele. Não compara com produção de
propósito: produção recebe linhas novas entre o dump e a conferência, e uma
comparação exata alarmaria toda semana sem motivo (é o que
`scripts/verificar_restore.py` faz, para o ensaio manual). Aqui a pergunta é
outra: o arquivo virou um banco de verdade, com a revisão do Alembic, as
tabelas centrais com dados e dados recentes?

Não importa nada de `app/`: o job do ensaio instala só o `asyncpg`.
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime, timedelta

# Extensões do Postgres do Railway que a imagem do ensaio não tem. São de
# operação (auditoria e agendamento do próprio Postgres), não guardam dado do
# produto: ficar sem elas no ensaio não muda o que está sendo provado.
EXTENSOES_SO_NO_RAILWAY = frozenset({"pgaudit", "pg_cron"})

# Tabelas que, vazias, provam que o restore não trouxe o produto.
TABELAS_CENTRAIS = ("public.users", "public.conversations", "public.interactions")

# O dado mais novo do restaurado precisa ser mais novo que isto. Uma semana, e
# não um dia: o ponto é pegar dump de banco errado ou antigo, não medir o
# movimento (feriado com pouco uso não pode virar alarme).
DIAS_MAXIMOS_SEM_DADO_NOVO = 7


def filtrar_lista(indice: str, sem: frozenset[str] = EXTENSOES_SO_NO_RAILWAY) -> str:
    """O índice do `pg_restore -l` sem as linhas das extensões em `sem`.

    As linhas que interessam têm a forma:
        `4; 3079 16385 EXTENSION - pgaudit`
        `5; 0 0 COMMENT - EXTENSION pgaudit`
    O nome é a última palavra; a comparação é exata, para não tirar por engano
    uma extensão cujo nome contenha outro.
    """
    saida = []
    for linha in indice.splitlines():
        partes = linha.split()
        e_extensao = " EXTENSION - " in linha or " COMMENT - EXTENSION " in linha
        if e_extensao and not linha.lstrip().startswith(";") and partes and partes[-1] in sem:
            continue
        saida.append(linha)
    return "\n".join(saida) + "\n"


def avaliar(
    revisao: str | None,
    contagens: dict[str, int],
    mais_recente: datetime | None,
    agora: datetime,
    dias_max: int = DIAS_MAXIMOS_SEM_DADO_NOVO,
) -> list[str]:
    """Os problemas do banco restaurado; lista vazia quando ele serve."""
    problemas: list[str] = []
    if not revisao:
        problemas.append("sem revisão do Alembic: o restore não trouxe o schema do app")
    if not contagens:
        problemas.append("nenhuma tabela no banco restaurado")
    for tabela in TABELAS_CENTRAIS:
        if contagens.get(tabela, 0) == 0:
            problemas.append(f"{tabela} vazia ou ausente")
    if mais_recente is None:
        problemas.append("nenhuma interação com data: não dá para saber de quando é o dump")
    elif agora - mais_recente > timedelta(days=dias_max):
        problemas.append(
            f"a interação mais nova é de {mais_recente.isoformat(timespec='minutes')}, "
            f"mais de {dias_max} dias atrás: o dump parece de um banco antigo ou errado"
        )
    return problemas


async def _fotografar(dsn: str) -> tuple[str | None, dict[str, int], datetime | None]:
    import asyncpg

    con = await asyncpg.connect(dsn)
    try:
        try:
            revisao = await con.fetchval("SELECT version_num FROM alembic_version")
        except asyncpg.PostgresError:
            revisao = None
        tabelas = await con.fetch(
            """
            SELECT schemaname, tablename FROM pg_tables
            WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
            ORDER BY schemaname, tablename
            """
        )
        contagens = {}
        for linha in tabelas:
            nome = f"{linha['schemaname']}.{linha['tablename']}"
            alvo = f'"{linha["schemaname"]}"."{linha["tablename"]}"'
            contagens[nome] = await con.fetchval(f"SELECT count(*) FROM {alvo}")
        mais_recente = None
        if "public.interactions" in contagens:
            mais_recente = await con.fetchval("SELECT max(created_at) FROM public.interactions")
        return revisao, contagens, mais_recente
    finally:
        await con.close()


def _conferir(dsn: str) -> int:
    revisao, contagens, mais_recente = asyncio.run(_fotografar(dsn))
    agora = datetime.now(UTC)
    if mais_recente is not None and mais_recente.tzinfo is None:
        mais_recente = mais_recente.replace(tzinfo=UTC)

    # Só números e nomes de tabela: este texto vai para o log do GitHub.
    print(f"revisão do Alembic: {revisao or '(nenhuma)'}")
    print(f"tabelas: {len(contagens)}, linhas: {sum(contagens.values())}")
    for tabela in TABELAS_CENTRAIS:
        print(f"  {tabela}: {contagens.get(tabela, 0)}")
    if mais_recente is not None:
        print(f"interação mais nova: {mais_recente.isoformat(timespec='minutes')}")

    problemas = avaliar(revisao, contagens, mais_recente, agora)
    if problemas:
        print("ENSAIO FALHOU:")
        for problema in problemas:
            print(f"  - {problema}")
        return 1
    print("OK: o backup restaura num banco com o produto inteiro.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    comandos = parser.add_subparsers(dest="comando", required=True)
    comandos.add_parser("lista", help="filtra o índice do pg_restore -l (stdin → stdout)")
    conferir = comandos.add_parser("conferir", help="confere o banco restaurado")
    conferir.add_argument("--dsn", required=True)
    args = parser.parse_args()

    if args.comando == "lista":
        sys.stdout.write(filtrar_lista(sys.stdin.read()))
        return 0
    return _conferir(args.dsn)


if __name__ == "__main__":
    sys.exit(main())
