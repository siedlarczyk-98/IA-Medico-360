"""
O id de cada migration cabe em `alembic_version.version_num` (varchar 32).

A 022 nasceu com 33 caracteres. Todos os testes passaram, porque o banco de
teste é montado por `create_all` e nunca grava a versão; em produção, o
`alembic upgrade` executou o SQL inteiro e só falhou no UPDATE da versão, no
fim (o Postgres desfez tudo).
"""

from alembic.config import Config
from alembic.script import ScriptDirectory

LIMITE_DO_ALEMBIC = 32


def test_todo_id_de_revisao_cabe_na_coluna():
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    longos = {
        r.revision: len(r.revision)
        for r in script.walk_revisions()
        if len(r.revision) > LIMITE_DO_ALEMBIC
    }
    assert longos == {}
