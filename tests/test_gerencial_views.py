"""
Schema `gerencial` — o que o Metabase da diretoria enxerga.

As propriedades travadas aqui são de privacidade, não de formato:
- nenhum texto clínico ou dado pessoal escrito no app aparece em view alguma;
- o role do Metabase lê as views e NÃO lê as tabelas do app;
- contas `admin` e `test` (a equipe testando) ficam fora dos números;
- a única exceção é `usuarios_lista` (018): nome e e-mail, e nada além disso;
- `acesso` (018) conta quem tem acesso pela Waid, abriu a IA e usou a IA;
- só conta quem está em `[Cursos Active]`, `[CFM]` ou `[ONBOARDING]` (019);
- `uso` (022) traz um evento por linha, de todo mundo, com o tipo e as marcas
  `conta` e `equipe` — as decisões Q1 a Q3 do plano-correcoes-2.

O banco de teste é montado por `create_all`, sem migrations; o schema é criado
aqui com o mesmo SQL das migrations 016 a 022, dentro da transação do teste
(a tabela `membros_waid` e as colunas novas de `users` vêm do `create_all`).
"""

import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.models.landing_pages import LandingPage, Submission
from app.models.models import (
    AuditLog,
    EmailForaDoPainel,
    FileExtraction,
    Interaction,
    InteractionResponse,
    MembroWaid,
    PharmaAlert,
)

_VERSIONS = Path(__file__).parent.parent / "alembic" / "versions"


def _carregar(nome_modulo: str, arquivo: str):
    spec = importlib.util.spec_from_file_location(nome_modulo, _VERSIONS / arquivo)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


migration = _carregar("migration_016", "016_schema_gerencial.py")
migration_017 = _carregar("migration_017", "017_gerencial_sem_contas_teste.py")
migration_018 = _carregar("migration_018", "018_canal_e_acesso.py")
migration_019 = _carregar("migration_019", "019_prevent_conta_como_uso.py")
migration_020 = _carregar("migration_020", "020_emails_fora_do_painel.py")
migration_022 = _carregar("migration_022", "022_gerencial_uso_sincronizacao.py")
migration_023 = _carregar("migration_023", "023_custos_ia.py")
CUSTO_IA = migration_023.VIEW_CUSTO_IA
USO = migration_022.VIEW_USO
SINCRONIZACAO = migration_022.VIEW_SINCRONIZACAO
LISTA = migration_018.VIEW_LISTA
ACESSO = migration_018.VIEW_ACESSO

# Marca escrita em todo campo livre e pessoal. Se aparecer em qualquer view,
# alguma coluna vazou.
SEGREDO = "SEGREDO-CLINICO-7f3a"


@pytest_asyncio.fixture
async def gerencial(db_conn):
    for sql in [
        *migration.comandos_upgrade(),
        *migration_017.comandos_upgrade(),
        *migration_018.comandos_upgrade(),
        *migration_019.comandos_upgrade(),
        *migration_020.comandos_upgrade(),
        *migration_022.comandos_upgrade(),
        *migration_023.comandos_upgrade(),
    ]:
        await db_conn.exec_driver_sql(sql)


def _membro_waid(
    uuid: str, *grupos: str, tem_acesso: bool = True, farmaceutica: bool = False, **kw
) -> MembroWaid:
    from app.medicina import canal

    return MembroWaid(
        waid_uuid=uuid, grupos=sorted(grupos), tem_acesso=tem_acesso,
        canal_entrada=canal.canal_de_entrada(grupos, em_andar_de_farmaceutica=farmaceutica),
        profissao=canal.profissao(grupos),
        entrou_em=datetime(2026, 10, 13, tzinfo=UTC), **kw,
    )


@pytest_asyncio.fixture
async def ligar(db):
    """Põe a conta num grupo da Waid que conta — sem isso ela não aparece desde a 019."""
    async def _ligar(user, *grupos, tem_acesso=True, farmaceutica=False):
        user.waid_uuid = f"u-{user.id}"
        db.add(_membro_waid(
            user.waid_uuid, *(grupos or ("[CFM] CARDIOLOGIA",)),
            tem_acesso=tem_acesso, farmaceutica=farmaceutica, email=user.email,
        ))
        await db.commit()
        return user

    return _ligar


@pytest_asyncio.fixture
async def dados(db, user_factory, conversation_factory, ligar):
    """Um médico com uma pergunta completa, anexo, alerta, login e lead."""
    medico = await user_factory(
        email=f"{SEGREDO.lower()}@example.com", name=f"Dr. {SEGREDO}"
    )
    medico.phone_number = "11999990000"
    medico.crm = "123456"
    conversa = await conversation_factory(medico, title=f"Paciente {SEGREDO}")

    pergunta = Interaction(
        conversation_id=conversa.id,
        user_id=medico.id,
        feature="ORQUESTRADOR",
        mode="BIZU",
        prompt_text=f"Gestante com {SEGREDO}",
        topic_detected=f"tema {SEGREDO}",
        status="completed",
    )
    db.add(pergunta)
    await db.flush()
    db.add_all([
        InteractionResponse(
            interaction_id=pergunta.id,
            model_used="modelo-x",
            response_text=f"Resposta sobre {SEGREDO}",
            error_message=f"falhou em {SEGREDO}",
        ),
        FileExtraction(
            user_id=medico.id,
            interaction_id=pergunta.id,
            file_name=f"{SEGREDO}.pdf",
            file_type="pdf",
            extracted_text=f"Laudo {SEGREDO}",
        ),
        PharmaAlert(
            interaction_id=pergunta.id,
            alert_level=3,
            alert_color="vermelho",
            description=f"Interação {SEGREDO}",
            source_api="pharmadb",
            doctor_justification=f"Justificativa {SEGREDO}",
        ),
        AuditLog(
            user_id=medico.id,
            action="auth.embed",
            metadata_={"via": "token", "origin": f"https://{SEGREDO}.example.com"},
            ip_address="203.0.113.42",
            user_agent=f"Navegador {SEGREDO}",
        ),
    ])
    lp = LandingPage(slug="contabil", name="Contábil")
    db.add(lp)
    await db.flush()
    db.add(Submission(
        landing_page_id=lp.id,
        user_id=medico.id,
        name=f"Lead {SEGREDO}",
        email=f"lead-{SEGREDO.lower()}@example.com",
        phone="11988887777",
    ))
    await db.commit()
    return await ligar(medico, "[CFM] CARDIOLOGIA")


async def _linhas(conn, view: str) -> list[dict]:
    res = await conn.execute(text(f"SELECT row_to_json(v)::text FROM gerencial.{view} v"))
    return [json.loads(linha[0]) for linha in res]


@pytest.mark.usefixtures("gerencial")
class TestNadaSensivelSai:
    async def test_nenhuma_view_carrega_texto_livre_nem_dado_pessoal(self, db_conn, dados):
        vazou = {}
        for view in [*migration.VIEWS, ACESSO, USO, SINCRONIZACAO, CUSTO_IA]:
            conteudo = json.dumps(await _linhas(db_conn, view), ensure_ascii=False)
            for marca in (SEGREDO, SEGREDO.lower(), "203.0.113.42", "11999990000",
                          "11988887777", "123456", str(dados.id)):
                if marca in conteudo:
                    vazou.setdefault(view, []).append(marca)

        assert vazou == {}

    async def test_as_views_nao_ficam_vazias_de_proposito(self, db_conn, dados):
        # Sem isto o teste acima passaria com views que não devolvem nada.
        for view in ("usuarios", "perguntas", "respostas_modelo", "acessos", "captacao", USO):
            assert await _linhas(db_conn, view), view

    async def test_usuario_ref_e_o_mesmo_em_todas_as_views(self, db_conn, dados):
        refs = {
            view: {linha["usuario_ref"] for linha in await _linhas(db_conn, view)}
            for view in ("usuarios", "perguntas", "acessos")
        }
        assert refs["usuarios"] == refs["perguntas"] == refs["acessos"]

    async def test_pergunta_marca_anexo_e_alerta(self, db_conn, dados):
        [pergunta] = await _linhas(db_conn, "perguntas")
        assert pergunta["com_anexo"] is True
        assert pergunta["com_alerta_farmaco"] is True


@pytest.mark.usefixtures("gerencial")
class TestAdminFicaFora:
    async def test_pergunta_de_admin_nao_conta(self, db, db_conn, admin, conversation_factory):
        conversa = await conversation_factory(admin)
        db.add(Interaction(
            conversation_id=conversa.id, user_id=admin.id,
            feature="ORQUESTRADOR", prompt_text="teste da equipe",
        ))
        await db.commit()

        assert await _linhas(db_conn, "perguntas") == []
        assert await _linhas(db_conn, "usuarios") == []


@pytest.mark.usefixtures("gerencial")
class TestContaDeTesteFicaFora:
    """Conta marcada com `role = 'test'` some de tudo — custo e captação inclusive."""

    VIEWS_POR_USUARIO = ("usuarios", "perguntas", "respostas_modelo", "acessos", "captacao")

    async def _marcar_como_teste(self, db, medico):
        medico.role = "test"
        await db.commit()

    async def test_some_de_todas_as_views_por_usuario(self, db, db_conn, dados):
        await self._marcar_como_teste(db, dados)

        for view in self.VIEWS_POR_USUARIO:
            assert await _linhas(db_conn, view) == [], view

    async def test_conta_normal_ao_lado_continua_contando(
        self, db, db_conn, dados, user_factory, conversation_factory, ligar
    ):
        medico = await ligar(await user_factory())
        conversa = await conversation_factory(medico)
        db.add(Interaction(
            conversation_id=conversa.id, user_id=medico.id,
            feature="ORQUESTRADOR", prompt_text="pergunta real",
        ))
        await self._marcar_como_teste(db, dados)

        assert len(await _linhas(db_conn, "usuarios")) == 1
        assert len(await _linhas(db_conn, "perguntas")) == 1

    async def test_lead_sem_conta_continua_contando(self, db, db_conn):
        lp = LandingPage(slug="parceiros", name="Parceiros")
        db.add(lp)
        await db.flush()
        db.add(Submission(landing_page_id=lp.id, name="Lead", email="lead@example.com"))
        await db.commit()

        [lead] = await _linhas(db_conn, "captacao")
        assert lead["virou_usuario"] is False

    async def test_downgrade_volta_a_contar(self, db, db_conn, dados):
        await self._marcar_como_teste(db, dados)
        # Na ordem do alembic: a 018 sai antes da 017.
        for sql in [
            *migration_022.comandos_downgrade(),
            *migration_020.comandos_downgrade(),
            *migration_019.comandos_downgrade(),
            *migration_018.comandos_downgrade(),
            *migration_017.comandos_downgrade(),
        ]:
            await db_conn.exec_driver_sql(sql)

        assert len(await _linhas(db_conn, "perguntas")) == 1


@pytest.mark.usefixtures("gerencial")
class TestListaDeUsuarios:
    """`usuarios_lista` diz quem é quem — e só isso: nada clínico, nada de contato além do e-mail."""

    async def test_traz_nome_e_email(self, db_conn, dados):
        [linha] = await _linhas(db_conn, LISTA)
        assert linha["nome"] == dados.name
        assert linha["email"] == dados.email

    async def test_fora_nome_e_email_nada_sensivel_sai(self, db_conn, dados):
        [linha] = await _linhas(db_conn, LISTA)
        del linha["nome"], linha["email"]
        conteudo = json.dumps(linha, ensure_ascii=False)
        for marca in (SEGREDO, SEGREDO.lower(), "203.0.113.42", "11999990000",
                      "11988887777", "123456", str(dados.id)):
            assert marca not in conteudo, marca

    async def test_conta_uso_e_casa_com_as_outras_views(self, db_conn, dados):
        [linha] = await _linhas(db_conn, LISTA)
        [usuario] = await _linhas(db_conn, "usuarios")
        assert linha["usuario_ref"] == usuario["usuario_ref"]
        assert linha["perguntas"] == 1
        assert linha["calculadoras"] == 0
        assert linha["usou_ia"] is True
        assert linha["situacao"] == "Usou a IA"
        assert linha["ultimo_uso_em"] is not None
        assert linha["ultimo_acesso_waid_em"] is not None

    async def test_conta_sem_uso_aparece_com_zero(self, db_conn, user_factory, ligar):
        await ligar(await user_factory())
        [linha] = await _linhas(db_conn, LISTA)
        assert linha["perguntas"] == 0
        assert linha["usou_ia"] is False
        assert linha["situacao"] == "Abriu a IA, não usou"
        assert linha["ultimo_uso_em"] is None

    async def test_so_entrar_pela_waid_e_acesso_nao_uso(self, db, db_conn, user_factory, ligar):
        medico = await ligar(await user_factory())
        db.add(AuditLog(user_id=medico.id, action="auth.embed", metadata_={"via": "token"}))
        await db.commit()

        [linha] = await _linhas(db_conn, LISTA)
        assert linha["ultimo_acesso_waid_em"] is not None
        assert linha["usou_ia"] is False
        assert linha["ultimo_uso_em"] is None

    async def test_admin_e_teste_ficam_fora(self, db, db_conn, dados, admin):
        dados.role = "test"
        await db.commit()
        assert await _linhas(db_conn, LISTA) == []

    async def test_downgrade_remove_as_views_e_o_perfil(self, db_conn, dados):
        for sql in [
            *migration_022.comandos_downgrade(),
            *migration_020.comandos_downgrade(),
            *migration_019.comandos_downgrade(),
            *migration_018.comandos_downgrade(),
        ]:
            await db_conn.exec_driver_sql(sql)
        for view in (LISTA, ACESSO):
            res = await db_conn.exec_driver_sql(f"SELECT to_regclass('gerencial.{view}')")
            assert res.scalar() is None
        [usuario] = await _linhas(db_conn, "usuarios")
        assert "perfil" not in usuario


@pytest.mark.usefixtures("gerencial")
class TestQuemConta:
    """019: só conta quem está em `[Cursos Active]`, `[CFM]` ou `[ONBOARDING]`."""

    async def test_quem_so_tem_acesso_conta_sem_ter_aberto(self, db, db_conn):
        db.add(_membro_waid("u-mayara", "[Cursos Active] Médico(a) - ACLS",
                            nome="Mayara", email="mayara@example.com"))
        await db.commit()

        [linha] = await _linhas(db_conn, ACESSO)
        assert linha["abriu_ia"] is False
        assert linha["usou_ia"] is False
        assert linha["canal_entrada"] == "Cursos Active"
        assert linha["perfil"] == "Médico, estágio não informado"
        assert linha["usuario_ref"] is None

        [nominal] = await _linhas(db_conn, LISTA)
        assert (nominal["nome"], nominal["situacao"]) == ("Mayara", "Só tem acesso")
        assert await _linhas(db_conn, "usuarios") == []

    async def test_membro_com_conta_e_uma_pessoa_so(self, db_conn, dados):
        [linha] = await _linhas(db_conn, ACESSO)
        assert linha["abriu_ia"] is True
        assert linha["usou_ia"] is True
        assert linha["canal_entrada"] == "LP do Médico 360"
        assert linha["perfil"] == "Especialista"
        [usuario] = await _linhas(db_conn, "usuarios")
        assert linha["usuario_ref"] == usuario["usuario_ref"]

    async def test_conta_sem_nenhum_dos_tres_grupos_nao_conta(self, db_conn, user_factory, ligar):
        """Mesmo tendo aberto a IA (regra do Ruben): equipe e login direto antigo."""
        await user_factory()  # sem membro na Waid
        await ligar(await user_factory(), tem_acesso=False)  # saiu dos grupos
        for view in ("usuarios", ACESSO, LISTA):
            assert await _linhas(db_conn, view) == [], view

    async def test_conta_de_login_direto_liga_pelo_email(self, db, db_conn, user_factory):
        """O caso do fabricio@: conta sem id da Waid + membro com o mesmo e-mail."""
        medico = await user_factory(email="Dr.Ana@example.com")
        db.add(_membro_waid("u-ana", "[CFM] PEDIATRIA", email="dr.ana@example.com"))
        await db.commit()

        [linha] = await _linhas(db_conn, ACESSO)
        assert linha["abriu_ia"] is True
        [usuario] = await _linhas(db_conn, "usuarios")
        assert usuario["usuario_ref"] == linha["usuario_ref"]
        assert medico.waid_uuid is None

    @pytest.mark.parametrize("email", [
        "lucas.mendes+11@cursosactive.com.br", "arthur+0710@PACIENTE360.com.br",
        "rodrigo@immerso.com.br", "luciana@waid.io", "jimehad245@slotbeer.com",
        "teste.ruben@teste.com",
    ])
    async def test_email_de_teste_nao_conta(self, db, db_conn, email):
        db.add(_membro_waid("u-teste", "[CFM] CARDIOLOGIA", email=email))
        await db.commit()
        assert await _linhas(db_conn, ACESSO) == []

    async def test_conta_de_teste_sai_mesmo_estando_na_waid(self, db, db_conn, dados):
        dados.role = "test"
        await db.commit()
        assert await _linhas(db_conn, ACESSO) == []

    async def test_quem_perdeu_o_acesso_e_nao_tem_conta_sai(self, db, db_conn):
        db.add(_membro_waid("u-saiu", "[Cursos Active] Médico(a) - ACLS", tem_acesso=False))
        await db.commit()
        assert await _linhas(db_conn, ACESSO) == []

    async def test_acesso_nao_tem_nome_nem_email(self, db, db_conn):
        db.add(_membro_waid("u-x", "[CFM] PEDIATRIA", nome=f"Dr. {SEGREDO}",
                            email=f"{SEGREDO.lower()}@example.com"))
        await db.commit()
        conteudo = json.dumps(await _linhas(db_conn, ACESSO), ensure_ascii=False)
        assert SEGREDO not in conteudo
        assert SEGREDO.lower() not in conteudo


@pytest.mark.usefixtures("gerencial")
class TestCanal:
    @pytest.mark.parametrize(("grupos", "farmaceutica", "rotulo"), [
        (["[Cursos Active] Médico(a) - ACLS"], False, "Cursos Active"),
        (["[CFM] CARDIOLOGIA"], False, "LP do Médico 360"),
        (["[ONBOARDING] - Estudante"], False, "LP do Médico 360"),
        (["[CFM] CARDIOLOGIA"], True, "Usuário Immerso"),
        (["[ONBOARDING] - Médico(a)"], True, "Usuário Immerso"),
    ])
    async def test_rotulo(self, db, db_conn, user_factory, ligar, grupos, farmaceutica, rotulo):
        await ligar(await user_factory(), *grupos, farmaceutica=farmaceutica)

        for view in ("usuarios", ACESSO, LISTA):
            [linha] = await _linhas(db_conn, view)
            assert linha["canal_entrada"] == rotulo, view

    async def test_canal_nulo_nao_vira_lp(self, db, db_conn, user_factory):
        # 022: o nulo é linha antiga ou defeito; somado à LP, inflava a LP.
        medico = await user_factory()
        medico.waid_uuid = f"u-{medico.id}"
        membro = _membro_waid(medico.waid_uuid, "[CFM] CARDIOLOGIA", email=medico.email)
        membro.canal_entrada = None
        db.add(membro)
        await db.commit()

        for view in ("usuarios", ACESSO, LISTA):
            [linha] = await _linhas(db_conn, view)
            assert linha["canal_entrada"] == "Não identificado", view


_CFM = datetime(2026, 9, 1, tzinfo=UTC)
_CARDIO = "[CFM] CARDIOLOGIA"
_GENERALISTA = "[CFM] GENERALISTA"


@pytest.mark.usefixtures("gerencial")
class TestPerfil:
    """Especialista / residente / generalista / estudante / enfermagem."""

    @pytest.mark.parametrize(("campos", "grupos", "perfil", "fonte"), [
        # `[CFM] <especialidade>`
        ({"specialty_slug": "cardiologia", "specialty_source": "waid_grupo", "crm_verified_at": _CFM},
         [_CARDIO], "Especialista", "cfm"),
        # O CFM não separa R1 de especialista; quem declarou residente é residente.
        ({"crm_verified_at": _CFM, "med_status": "residente"}, [_CARDIO], "Residente", "declarado"),
        # `[CFM] GENERALISTA`
        ({"crm_verified_at": _CFM}, [_GENERALISTA], "Generalista", "cfm"),
        ({"crm_verified_at": _CFM, "med_status": "residente"}, [_GENERALISTA], "Residente", "declarado"),
        # Grupo `[CFM]` prova CRM: "graduando" declarado perde.
        ({"med_status": "graduando"}, [_GENERALISTA], "Generalista", "cfm"),
        # `[ONBOARDING]`: o que o grupo diz, e o onboarding completa.
        ({}, ["[ONBOARDING] - Estudante"], "Estudante", "grupo_waid"),
        ({}, ["[ONBOARDING] - Enfermeiro(a)"], "Enfermagem", "grupo_waid"),
        ({"med_status": "especialista"}, ["[ONBOARDING] - Médico(a)"], "Especialista", "declarado"),
        ({}, ["[ONBOARDING] - Médico(a)"], "Médico, estágio não informado", "grupo_waid"),
        # Cursos Active.
        ({"med_status": "especialista"}, ["[Cursos Active] Enfermeiro(a) - PALS"], "Enfermagem", "grupo_waid"),
        ({}, ["[Cursos Active] Estudante 6º Medicina - ACLS"], "Estudante", "grupo_waid"),
        # Estudante pelo grupo, mas já com CRM no CFM: formou-se.
        ({"crm_verified_at": _CFM}, ["[Cursos Active] Estudante 6º Medicina - ACLS", _GENERALISTA],
         "Generalista", "cfm"),
        ({"med_status": "generalista"}, ["[Cursos Active] Médico(a) - ACLS"], "Generalista", "declarado"),
        ({}, ["[Cursos Active] Profissionais de saúde - BLS"], "Outro profissional de saúde", "grupo_waid"),
        # Grupo que não diz a profissão e onboarding em branco.
        ({}, ["[Cursos Active] Turma nova - ACLS"], "Não informado", None),
    ])
    async def test_classifica(self, db, db_conn, user_factory, ligar, campos, grupos, perfil, fonte):
        medico = await user_factory()
        for campo, valor in campos.items():
            setattr(medico, campo, valor)
        await ligar(medico, *grupos)

        for view in ("usuarios", LISTA, ACESSO):
            [linha] = await _linhas(db_conn, view)
            assert (linha["perfil"], linha["perfil_fonte"]) == (perfil, fonte), view


@pytest.mark.usefixtures("gerencial")
class TestRoleDoMetabase:
    """O role lê as views (que rodam com os direitos do dono) e nada além."""

    async def _como_metabase(self, db_conn, sql: str):
        sp = await db_conn.begin_nested()
        try:
            await db_conn.exec_driver_sql(f"SET LOCAL ROLE {migration.ROLE}")
            return (await db_conn.exec_driver_sql(sql)).all()
        finally:
            await sp.rollback()

    async def test_le_as_views(self, db_conn, dados):
        linhas = await self._como_metabase(db_conn, "SELECT count(*) FROM gerencial.perguntas")
        assert linhas[0][0] == 1

    @pytest.mark.parametrize("view", ["usuarios", LISTA, ACESSO, "calculadoras", USO, SINCRONIZACAO, CUSTO_IA])
    async def test_le_as_views_recriadas(self, db_conn, dados, view):
        linhas = await self._como_metabase(db_conn, f"SELECT count(*) FROM gerencial.{view}")
        # `dados` não tem calculadora nem interação com custo.
        assert linhas[0][0] == (0 if view in ("calculadoras", CUSTO_IA) else 1)

    @pytest.mark.parametrize("tabela", [
        "public.users",
        "public.interactions",
        "public.interaction_responses",
        "public.file_extractions",
        "public.audit_logs",
        "calculators.calculator_executions",
        "landing_pages.submissions",
        "public.membros_waid",
    ])
    async def test_nao_le_as_tabelas_do_app(self, db_conn, tabela):
        with pytest.raises(DBAPIError, match="permission denied"):
            await self._como_metabase(db_conn, f"SELECT 1 FROM {tabela} LIMIT 1")


@pytest.mark.usefixtures("gerencial")
class TestPreventContaComoUso:
    """019: o rastro `prevent.calculo` conta como uso de calculadora."""

    async def _usou_prevent(self, db, medico):
        db.add(AuditLog(user_id=medico.id, action=migration_019.ACAO_PREVENT, entity_type="calculadora"))
        await db.commit()

    async def test_entra_no_ranking_de_calculadoras(self, db, db_conn, user_factory):
        await self._usou_prevent(db, await user_factory())

        [linha] = await _linhas(db_conn, "calculadoras")
        assert (linha["calculadora"], linha["especialidade_calculadora"]) == ("PREVENT", "Cardiologia")
        assert linha["pelo_chat"] is False

    async def test_quem_so_usou_a_prevent_usou_a_ia(self, db, db_conn, user_factory, ligar):
        await self._usou_prevent(db, await ligar(await user_factory()))

        [pessoa] = await _linhas(db_conn, ACESSO)
        assert pessoa["usou_ia"] is True
        assert pessoa["ultimo_uso_em"] is not None
        [nominal] = await _linhas(db_conn, LISTA)
        assert nominal["calculadoras"] == 1
        assert nominal["situacao"] == "Usou a IA"

    async def test_outra_acao_de_auditoria_nao_conta(self, db, db_conn, user_factory, ligar):
        medico = await ligar(await user_factory())
        db.add(AuditLog(user_id=medico.id, action="auth.embed", metadata_={"via": "token"}))
        await db.commit()

        assert await _linhas(db_conn, "calculadoras") == []
        [pessoa] = await _linhas(db_conn, ACESSO)
        assert pessoa["usou_ia"] is False

    async def test_conta_de_teste_nao_entra(self, db, db_conn, user_factory):
        await self._usou_prevent(db, await user_factory(role="test"))
        assert await _linhas(db_conn, "calculadoras") == []

    async def test_downgrade_volta_a_018(self, db, db_conn, user_factory):
        await self._usou_prevent(db, await user_factory())
        for sql in [
            *migration_022.comandos_downgrade(),
            *migration_020.comandos_downgrade(),
            *migration_019.comandos_downgrade(),
        ]:
            await db_conn.exec_driver_sql(sql)

        assert await _linhas(db_conn, "calculadoras") == []
        # A 018 contava toda conta do app, com ou sem grupo.
        [pessoa] = await _linhas(db_conn, ACESSO)
        assert pessoa["usou_ia"] is False


@pytest.mark.usefixtures("gerencial")
class TestEmailsForaDoPainel:
    """020: equipe com e-mail pessoal sai por uma linha em `emails_fora_do_painel`."""

    async def test_quem_esta_na_lista_sai_das_views_de_pessoas(self, db, db_conn, dados):
        db.add(EmailForaDoPainel(email=dados.email.lower(), motivo="equipe"))
        await db.commit()

        for view in ("usuarios", ACESSO, LISTA):
            assert await _linhas(db_conn, view) == [], view
        # O uso continua contado: é custo real, de quem for.
        assert len(await _linhas(db_conn, "perguntas")) == 1

    async def test_sai_mesmo_sem_conta_no_app(self, db, db_conn):
        db.add(_membro_waid("u-equipe", "[CFM] CARDIOLOGIA", email="Fulano.Equipe@Gmail.com"))
        db.add(EmailForaDoPainel(email="fulano.equipe@gmail.com"))
        await db.commit()
        assert await _linhas(db_conn, ACESSO) == []

    async def test_quem_nao_esta_na_lista_continua(self, db, db_conn, dados):
        db.add(EmailForaDoPainel(email="outra.pessoa@gmail.com"))
        await db.commit()
        assert len(await _linhas(db_conn, ACESSO)) == 1

    async def test_downgrade_volta_a_contar(self, db, db_conn, dados):
        db.add(EmailForaDoPainel(email=dados.email.lower()))
        await db.commit()
        for sql in [*migration_022.comandos_downgrade(), *migration_020.comandos_downgrade()]:
            await db_conn.exec_driver_sql(sql)
        assert len(await _linhas(db_conn, ACESSO)) == 1


async def _mensagem(db, conversation_factory, medico, *, modo="BIZU", status="completed", custo="0.01"):
    from decimal import Decimal

    conversa = await conversation_factory(medico)
    db.add(Interaction(
        conversation_id=conversa.id, user_id=medico.id, feature="ORQUESTRADOR",
        prompt_text="texto", mode=modo, status=status, token_cost_usd=Decimal(custo),
    ))
    await db.commit()


@pytest.mark.usefixtures("gerencial")
class TestUso:
    """022: um evento por linha, com as decisões Q1 a Q3 do plano-correcoes-2."""

    async def _tipos(self, db_conn) -> list[tuple[str, bool]]:
        return sorted((e["tipo"], e["vale_para_ativo"]) for e in await _linhas(db_conn, USO))

    async def test_cada_mensagem_tem_o_seu_tipo(self, db, db_conn, user_factory, conversation_factory, ligar):
        medico = await ligar(await user_factory())
        await _mensagem(db, conversation_factory, medico)
        await _mensagem(db, conversation_factory, medico, modo="OFF_TOPIC")
        await _mensagem(db, conversation_factory, medico, status="pending_clarification")
        await _mensagem(db, conversation_factory, medico, status="resolved")
        await _mensagem(db, conversation_factory, medico, status="error")

        # Q2: saudação e esclarecimento contam como "usou a IA" (estão aqui),
        # mas não como ativo; a pergunta que falhou ainda foi uma pergunta.
        assert await self._tipos(db_conn) == [
            ("esclarecimento", False), ("esclarecimento", False),
            ("fora_do_tema", False),
            ("pergunta", True), ("pergunta", True),
        ]

    async def test_calculadora_e_noticia_tambem_sao_uso(self, db, db_conn, user_factory, ligar):
        medico = await ligar(await user_factory())
        db.add(AuditLog(user_id=medico.id, action=migration_019.ACAO_PREVENT, entity_type="calculadora"))
        db.add(AuditLog(user_id=medico.id, action="auth.embed"))
        await db.commit()

        assert await self._tipos(db_conn) == [("calculadora", True)]

    async def test_custo_vem_junto(self, db, db_conn, user_factory, conversation_factory, ligar):
        medico = await ligar(await user_factory())
        await _mensagem(db, conversation_factory, medico, custo="0.0425")

        [evento] = await _linhas(db_conn, USO)
        assert float(evento["custo_usd"]) == pytest.approx(0.0425)

    async def test_quem_perdeu_o_acesso_fica_no_historico(
        self, db, db_conn, user_factory, conversation_factory, ligar
    ):
        # Q3: os meses passados não mudam porque alguém saiu do grupo hoje.
        medico = await ligar(await user_factory(), tem_acesso=False)
        await _mensagem(db, conversation_factory, medico)

        [evento] = await _linhas(db_conn, USO)
        assert evento["conta"] is True
        assert evento["canal_entrada"] == "LP do Médico 360"
        assert evento["pessoa_ref"] is not None
        # O retrato de hoje continua sem ele.
        assert await _linhas(db_conn, ACESSO) == []

    async def test_todos_aparecem_e_so_quem_conta_tem_conta(
        self, db, db_conn, user_factory, conversation_factory, ligar, admin
    ):
        # Q1: duas séries. Todo mundo está em `uso`; `conta` separa os usuários.
        medico = await ligar(await user_factory())
        sem_grupo = await user_factory()
        teste = await ligar(await user_factory())
        teste.role = "test"
        dominio = await ligar(await user_factory(email="fulana@cursosactive.com.br"))
        lista = await ligar(await user_factory(email="pessoal@gmail.com"))
        db.add(EmailForaDoPainel(email="pessoal@gmail.com", motivo="equipe"))
        await db.commit()
        for quem in (medico, sem_grupo, teste, dominio, lista, admin):
            await _mensagem(db, conversation_factory, quem)

        eventos = {e["usuario_ref"]: e for e in await _linhas(db_conn, USO)}
        assert len(eventos) == 6
        contam = [e for e in eventos.values() if e["conta"]]
        equipe = [e for e in eventos.values() if e["equipe"]]
        assert len(contam) == 1
        assert len(equipe) == 4  # admin, role test, domínio da equipe, lista de e-mails
        [sem] = [e for e in eventos.values() if not e["conta"] and not e["equipe"]]
        assert sem["pessoa_ref"] is None
        assert sem["canal_entrada"] is None

    async def test_downgrade_remove_uso_e_sincronizacao(self, db_conn):
        for sql in migration_022.comandos_downgrade():
            await db_conn.exec_driver_sql(sql)
        for view in (USO, SINCRONIZACAO):
            res = await db_conn.exec_driver_sql(f"SELECT to_regclass('gerencial.{view}')")
            assert res.scalar() is None


@pytest.mark.usefixtures("gerencial")
class TestSincronizacao:
    async def test_sem_rodada_mostra_uma_linha_vazia(self, db_conn):
        [linha] = await _linhas(db_conn, SINCRONIZACAO)
        assert linha["sincronizado_em"] is None

    async def test_mostra_a_ultima_rodada(self, db, db_conn):
        from datetime import timedelta

        agora = datetime.now(UTC)
        db.add_all([
            AuditLog(action=migration_022.ACAO_SINCRONIZACAO, created_at=agora - timedelta(hours=30),
                     metadata_={"com_acesso": 900, "perderam_acesso": 1}),
            AuditLog(action=migration_022.ACAO_SINCRONIZACAO, created_at=agora - timedelta(hours=5),
                     metadata_={"com_acesso": 950, "perderam_acesso": 3}),
        ])
        await db.commit()

        [linha] = await _linhas(db_conn, SINCRONIZACAO)
        assert linha["com_acesso"] == 950
        assert linha["perderam_acesso"] == 3
        assert 4.9 <= float(linha["horas_desde"]) <= 5.2


@pytest.mark.usefixtures("gerencial")
class TestCustoIA:
    """023 (C28): todo gasto com modelo, sem contar a resposta duas vezes."""

    async def _interacao(self, db, conversation_factory, medico, custo, quando):
        from decimal import Decimal

        conversa = await conversation_factory(medico)
        db.add(Interaction(
            conversation_id=conversa.id, user_id=medico.id, feature="ORQUESTRADOR",
            prompt_text="texto", mode="BIZU", status="completed",
            token_cost_usd=Decimal(custo), created_at=quando,
        ))

    async def test_sem_registro_vale_o_custo_da_resposta(self, db, db_conn, user_factory, conversation_factory):
        medico = await user_factory()
        await self._interacao(db, conversation_factory, medico, "0.01", datetime.now(UTC))
        await self._interacao(db, conversation_factory, medico, "0", datetime.now(UTC))
        await db.commit()

        [linha] = await _linhas(db_conn, CUSTO_IA)
        assert (linha["origem"], linha["historico"], float(linha["custo_usd"])) == ("resposta", True, 0.01)
        assert linha["usuario_ref"] is not None

    async def test_depois_do_registro_a_resposta_nao_conta_duas_vezes(
        self, db, db_conn, user_factory, conversation_factory,
    ):
        from datetime import timedelta
        from decimal import Decimal

        from app.models.models import CustoIA

        medico = await user_factory()
        agora = datetime.now(UTC)
        # Antes do registro existir: só a interação sabe o custo.
        await self._interacao(db, conversation_factory, medico, "0.01", agora - timedelta(days=2))
        # Depois: a interação e a linha em custos_ia têm o MESMO custo da resposta.
        await self._interacao(db, conversation_factory, medico, "0.02", agora)
        db.add_all([
            CustoIA(origem="triagem", modelo="gpt-5.4-nano", tokens_in=300, tokens_out=40,
                    custo_usd=Decimal("0.001"), criado_em=agora - timedelta(days=1)),
            CustoIA(origem="resposta", modelo="claude-sonnet-5", tokens_in=1000, tokens_out=500,
                    cache_leitura=9000, custo_usd=Decimal("0.02"), user_id=medico.id, criado_em=agora),
        ])
        await db.commit()

        linhas = await _linhas(db_conn, CUSTO_IA)
        assert sorted((linha["origem"], linha["historico"]) for linha in linhas) == [
            ("resposta", False), ("resposta", True), ("triagem", False),
        ]
        assert round(sum(float(linha["custo_usd"]) for linha in linhas), 6) == 0.031
        [triagem] = [linha for linha in linhas if linha["origem"] == "triagem"]
        assert triagem["usuario_ref"] is None

    async def test_downgrade_remove_a_view(self, db_conn):
        for sql in migration_023.comandos_downgrade():
            await db_conn.exec_driver_sql(sql)
        res = await db_conn.exec_driver_sql(f"SELECT to_regclass('gerencial.{CUSTO_IA}')")
        assert res.scalar() is None
