"""
C8 (plano-correcoes-2): backup diário cifrado, com ensaio de restore semanal.

O workflow roda fora da suíte (GitHub Actions, contra produção). Aqui ficam o
que dá para provar sem rede: as duas peças de `scripts/conferir_backup.py` e as
regras do workflow que, quebradas, fariam um backup inútil ou perigoso sem que
ninguém notasse (arquivo em claro no bucket, schema faltando, imagem trocada).
"""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scripts.backup_producao import IMAGEM, SCHEMAS_FORA_DO_BACKUP
from scripts.conferir_backup import (
    DIAS_MAXIMOS_SEM_DADO_NOVO,
    TABELAS_CENTRAIS,
    avaliar,
    filtrar_lista,
)

RAIZ = Path(__file__).resolve().parents[1]
WORKFLOW = (RAIZ / ".github" / "workflows" / "backup.yml").read_text(encoding="utf-8")

INDICE = """;
; Archive created at 2026-12-23 06:00:01 UTC
;
3; 3079 16385 EXTENSION - pgaudit
4; 0 0 COMMENT - EXTENSION pgaudit
5; 3079 16400 EXTENSION - pg_stat_statements
6; 0 0 COMMENT - EXTENSION pg_stat_statements
7; 3079 16500 EXTENSION - vector
8; 3079 16600 EXTENSION - pg_cron
9; 3079 16700 EXTENSION - pg_cronista
5012; 0 16800 TABLE DATA public users postgres
"""


# ── lista do restore ─────────────────────────────────────────────────────────


def test_lista_tira_so_as_extensoes_do_railway():
    filtrada = filtrar_lista(INDICE)

    assert "pgaudit" not in filtrada
    assert "EXTENSION - pg_cron\n" not in filtrada
    assert "EXTENSION - pg_cronista" in filtrada, "nome parecido não é o mesmo nome"
    assert "EXTENSION - vector" in filtrada
    assert "EXTENSION - pg_stat_statements" in filtrada
    assert "TABLE DATA public users" in filtrada


def test_lista_nao_mexe_nos_comentarios_do_indice():
    assert filtrar_lista(INDICE).startswith(";\n; Archive created at")


# ── conferência do restaurado ────────────────────────────────────────────────

AGORA = datetime(2026, 12, 27, 6, 10, tzinfo=UTC)
CHEIO = {tabela: 10 for tabela in TABELAS_CENTRAIS}


def test_restaurado_bom_passa():
    assert avaliar("024_news_datas_not_null", CHEIO, AGORA - timedelta(hours=3), AGORA) == []


def test_sem_revisao_do_alembic_reprova():
    assert any("Alembic" in p for p in avaliar(None, CHEIO, AGORA, AGORA))


def test_tabela_central_vazia_reprova():
    problemas = avaliar("x", {**CHEIO, "public.interactions": 0}, AGORA, AGORA)
    assert any("public.interactions" in p for p in problemas)


def test_tabela_central_ausente_reprova():
    contagens = {k: v for k, v in CHEIO.items() if k != "public.users"}
    assert any("public.users" in p for p in avaliar("x", contagens, AGORA, AGORA))


def test_dump_antigo_reprova_mas_feriado_curto_nao():
    """Uma semana de folga: pegar banco errado, não medir movimento."""
    curto = AGORA - timedelta(days=DIAS_MAXIMOS_SEM_DADO_NOVO - 1)
    antigo = AGORA - timedelta(days=DIAS_MAXIMOS_SEM_DADO_NOVO + 1)

    assert avaliar("x", CHEIO, curto, AGORA) == []
    assert any("antigo" in p for p in avaliar("x", CHEIO, antigo, AGORA))


def test_sem_data_nenhuma_reprova():
    assert any("data" in p for p in avaliar("x", CHEIO, None, AGORA))


# ── regras do workflow ───────────────────────────────────────────────────────


def test_roda_todo_dia_e_ensaia_no_domingo():
    assert '- cron: "0 6 * * 1-6"' in WORKFLOW
    assert '- cron: "0 6 * * 0"' in WORKFLOW
    assert "github.event.schedule == '0 6 * * 0'" in WORKFLOW
    assert "workflow_dispatch:" in WORKFLOW


def test_nada_vai_para_o_bucket_sem_cifra():
    """Todo envio ao R2 sai do arquivo `.age`, nunca do dump em claro."""
    envios = [linha for linha in WORKFLOW.splitlines() if re.search(r"aws s3 cp \S+ \"s3://", linha)]
    assert envios, "o workflow deveria enviar ao R2"
    for linha in envios:
        assert linha.split("aws s3 cp ", 1)[1].split()[0] == '"$RUNNER_TEMP/$nome"', linha
    assert re.search(r'nome="medico360-[^"]*\.dump\.age"', WORKFLOW)
    # E o dump em claro some antes do primeiro envio.
    assert WORKFLOW.index('rm -f "$RUNNER_TEMP/medico360.dump"') < WORKFLOW.index("aws s3 cp")


def test_dump_deixa_de_fora_os_mesmos_schemas_do_backup_manual():
    for schema in SCHEMAS_FORA_DO_BACKUP:
        assert f"--exclude-schema={schema}" in WORKFLOW


def test_imagem_e_a_do_backup_manual_e_a_mesma_nos_dois_jobs():
    imagem = IMAGEM.format(maior=18)
    assert f"IMAGEM_PG: {imagem}" in WORKFLOW
    # `services` não lê `env`: a imagem do ensaio é repetida e tem de bater.
    assert f"image: {imagem}" in WORKFLOW
    assert set(re.findall(r"pgvector/pgvector:pg\d+", WORKFLOW)) == {imagem}


def test_chave_privada_so_no_ensaio():
    """O job do backup só cifra: a chave que abre o arquivo não passa por ele."""
    backup, ensaio = WORKFLOW.split("\n  ensaio:\n", 1)
    assert "AGE_PRIVATE_KEY" not in backup
    assert "secrets.AGE_PRIVATE_KEY" in ensaio


def test_restore_do_ensaio_para_no_primeiro_erro():
    assert "--exit-on-error" in WORKFLOW
    assert "python -m scripts.conferir_backup lista" in WORKFLOW
    assert "python -m scripts.conferir_backup conferir" in WORKFLOW


def test_url_do_banco_nao_vai_na_linha_de_comando():
    """`docker run -e NOME` sem valor: a URL com senha não aparece no `ps`."""
    assert "-e BACKUP_DATABASE_URL " in WORKFLOW
    assert "-e BACKUP_DATABASE_URL=" not in WORKFLOW


def test_banco_do_ensaio_sem_senha_no_arquivo():
    """O GitGuardian acusou a senha do Postgres efêmero (PR #44). Sem senha nenhuma
    (`trust`), não há o que acusar: o container só existe dentro do job."""
    assert "POSTGRES_HOST_AUTH_METHOD: trust" in WORKFLOW
    assert "POSTGRES_PASSWORD" not in WORKFLOW
    assert not re.search(r"postgresql://[^/@\s]+:[^/@\s]+@", WORKFLOW)


def test_age_oficial_fixo_e_conferido():
    """A chave é `age1pq1…`: o age do apt não a entende, e um binário baixado
    sem conferência seria o elo mais fraco de um backup cifrado."""
    assert "apt-get install -y -qq age" not in WORKFLOW
    assert re.search(r'AGE_VERSAO: "\d+\.\d+\.\d+"', WORKFLOW)
    assert re.search(r"AGE_SHA256: [0-9a-f]{64}\n", WORKFLOW)
    assert WORKFLOW.count("sha256sum -c -") == 2, "os dois jobs instalam e conferem"


def test_chave_publica_no_repositorio():
    """Só destinatários (públicos); nunca a chave que decifra."""
    destinatarios = (RAIZ / "scripts" / "dados" / "backup-destinatarios.txt").read_text(encoding="utf-8")
    linhas = [linha for linha in destinatarios.splitlines() if linha.strip()]
    assert linhas and all(linha.startswith("age1") for linha in linhas)
    assert "SECRET" not in destinatarios.upper()
