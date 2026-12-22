"""
C48: pool de banco enxuto e arenas do glibc limitadas.

O teto de conexões por processo continua 40, mas só 10 ficam abertas paradas
(eram 30): cada conexão ociosa é um processo do Postgres segurando memória. O
`pool_recycle` renova a conexão a cada 30 min, antes de algum proxy no caminho
derrubá-la por inatividade.

`MALLOC_ARENA_MAX=2` vai no Dockerfile, versionado, e não no painel do Railway:
sem ele o glibc abre até 8 arenas por núcleo, e as threads do DLP (`to_thread`)
espalham memória que não volta ao sistema.
"""

import re
from pathlib import Path

from app.core.database import engine

RAIZ = Path(__file__).resolve().parents[1]


def test_pool_guarda_dez_paradas_e_chega_a_quarenta():
    pool = engine.pool
    assert pool.size() == 10
    assert pool._max_overflow == 30
    assert pool.size() + pool._max_overflow == 40


def test_pool_renova_conexao_a_cada_meia_hora():
    assert engine.pool._recycle == 1800


def test_pool_falha_rapido_e_confere_conexao():
    assert engine.pool._timeout == 5
    assert engine.pool._pre_ping is True


def test_dockerfile_limita_arenas_do_malloc():
    dockerfile = (RAIZ / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^ENV MALLOC_ARENA_MAX=2$", dockerfile, re.M)
