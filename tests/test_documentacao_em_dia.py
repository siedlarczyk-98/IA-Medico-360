"""
O documento de arquitetura acompanha o código no que mais envelhece.

POR QUE ESTE ARQUIVO EXISTE
A auditoria de 2026-12-21 achou o `docs/ARQUITETURA_TECNICA.md` parado em
setembro: mandava conferir se produção estava na migration 015 (estava na 021)
e listava três agendadores (eram quatro). Quem sobe para produção segue esse
documento. Ler "015" ali faz achar que o banco está adiantado, e a tabela sem a
cópia da Waid esconde um dos quatro suspeitos quando um agendador se comporta mal.

O teste confere só o que dá para conferir mecanicamente: o head do Alembic,
uma linha por migration, cada agendador que o `main.py` liga e os papéis que as
views tiram do painel. A prosa continua sendo responsabilidade de quem muda o código.
"""

import re
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

RAIZ = Path(__file__).resolve().parents[1]
DOC = (RAIZ / "docs" / "ARQUITETURA_TECNICA.md").read_text(encoding="utf-8")


def _secao(titulo: str) -> str:
    """Do título `### x.y ...` até o próximo título de mesmo nível ou maior."""
    inicio = DOC.index(titulo)
    fim = re.search(r"\n#{2,3} ", DOC[inicio + len(titulo):])
    return DOC[inicio: inicio + len(titulo) + (fim.start() if fim else len(DOC))]


def _script() -> ScriptDirectory:
    return ScriptDirectory.from_config(Config(str(RAIZ / "alembic.ini")))


# ── migrations ───────────────────────────────────────────────────────────────

def test_o_doc_manda_conferir_o_head_atual():
    head = _script().get_current_head()
    linhas = [linha for linha in DOC.splitlines() if "Produção deve estar em" in linha]
    assert linhas, "sumiu a frase que diz em que revisão produção deve estar (§10.4)"
    assert all(f"`{head}`" in linha for linha in linhas), (head, linhas)


def test_a_arvore_do_repositorio_termina_no_head():
    head = _script().get_current_head()
    linha = next(linha for linha in DOC.splitlines() if "cadeia ativa:" in linha)
    assert linha.rstrip().endswith(head), linha


def test_cada_migration_tem_linha_na_tabela():
    """As oito `000a`–`000h` dividem uma linha; as demais têm a sua."""
    tabela = _secao("### 10.4 Migrations")
    faltando = [
        rev.revision
        for rev in _script().walk_revisions()
        if not rev.revision.startswith("000")
        and f"| `{rev.revision}` |" not in tabela
    ]
    assert not faltando, f"migrations sem linha no §10.4: {sorted(faltando)}"


# ── agendadores ──────────────────────────────────────────────────────────────

def _agendadores_do_main() -> list[str]:
    main = (RAIZ / "app" / "main.py").read_text(encoding="utf-8")
    return re.findall(r'agendadores\["\w+"\]\s*=\s*(\w+)\.iniciar\(\)', main)


def test_cada_agendador_do_main_esta_na_tabela_do_boot():
    modulos = _agendadores_do_main()
    assert len(modulos) >= 4, f"o padrão não achou os agendadores em main.py: {modulos}"

    secao = _secao("### 3.3 Boot, middlewares e tarefas de fundo")
    faltando = [m for m in modulos if f"`{m}.py`" not in secao]
    assert not faltando, f"agendadores ligados em main.py e ausentes do §3.3: {faltando}"


def test_a_contagem_de_agendadores_bate():
    """O texto fala em "quatro agendadores" em mais de um lugar; se um quinto
    entrar, a palavra tem de mudar junto com a tabela."""
    por_extenso = {3: "três", 4: "quatro", 5: "cinco", 6: "seis"}
    n = len(_agendadores_do_main())
    assert f"{por_extenso[n]} agendadores" in DOC


# ── papéis ───────────────────────────────────────────────────────────────────

def test_os_papeis_que_saem_do_painel_estao_no_dicionario():
    """As views do `gerencial` tiram `admin` e `test` dos números (017). Um papel
    que só existe no SQL das views é um papel que ninguém sabe que pode usar."""
    migration = (RAIZ / "alembic" / "versions" / "017_gerencial_sem_contas_teste.py").read_text(
        encoding="utf-8"
    )
    papeis = re.findall(r"'(\w+)'", re.search(r"NOT IN \(([^)]*)\)", migration).group(1))
    assert papeis, "o padrão não achou a lista de papéis fora do painel na 017"

    linha = next(linha for linha in DOC.splitlines() if linha.startswith("| `users.role` |"))
    faltando = [p for p in papeis if f"`{p}`" not in linha]
    assert not faltando, f"papéis fora do §10.5: {faltando}"
