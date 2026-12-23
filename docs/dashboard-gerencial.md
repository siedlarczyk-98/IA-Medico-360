# Dashboard gerencial — Metabase

Preparado em 2026-09-28. Público do dashboard: diretoria e líderes de área. Público
deste documento: quem vai ligar o Metabase ao banco e montar os painéis.

**A regra:** o Metabase lê o schema `gerencial` e nada mais. O banco guarda texto
clínico (pergunta, resposta, anexo extraído, embeddings) e dados pessoais (e-mail,
telefone, CRM, IP). Com o MCP do Metabase, o resultado de toda consulta passa por
um LLM. Então o que sai do banco já sai agregável e sem conteúdo.

Criado pela migration `016_schema_gerencial`. As garantias estão travadas em
`tests/test_gerencial_views.py`: uma marca escrita em todo campo livre e pessoal
não pode aparecer em view nenhuma, e o role não pode ler as tabelas do app.

---

## Subir

A ordem é a mesma de `docs/ARQUITETURA_TECNICA.md` §12.3: **backup → migration → resto**.
A 016 só cria coisas novas e não altera tabela, então o código em produção não
depende dela.

1. **Backup** (dump manual, igual às outras subidas).
2. **Migration:** `alembic upgrade head` com `DATABASE_URL` apontando para produção.
   Ela cria o schema, as 10 views e o role `gerencial_leitura` (sem login).
3. **Login do Metabase**, à mão, fora do repositório:

   ```sql
   CREATE ROLE metabase LOGIN PASSWORD '<gerar, guardar no cofre>' IN ROLE gerencial_leitura;
   ```

   Conferir que ele não enxerga as tabelas do app. As duas linhas abaixo têm que
   dar `permission denied`:

   ```sql
   SET ROLE metabase;
   SELECT 1 FROM public.users LIMIT 1;
   SELECT 1 FROM public.interactions LIMIT 1;
   RESET ROLE;
   ```

4. **Conexão no Metabase** (Admin → Databases → Add):
   - usuário `metabase`, SSL ligado;
   - em *Schemas*, escolher **Only these…** → `gerencial`;
   - host: se o Metabase roda no mesmo projeto Railway, usar o endereço da rede
     privada (`*.railway.internal`). Se roda fora, é preciso o proxy TCP público do
     Postgres. Nesse caso a senha forte e o role restrito são a única barreira.
5. **MCP:** a chave de API do Metabase usada pelo MCP deve pertencer a um grupo que
   só tem acesso a essa conexão.

**Reverter:** `DROP SCHEMA gerencial CASCADE` resolve, ou basta revogar o login
(`DROP ROLE metabase`). Não é preciso `alembic downgrade`.

---

## As views

Nenhuma view expõe texto livre, telefone, CRM, IP ou user-agent. Nome e e-mail só
aparecem em `usuarios_lista` (migration 018, pedido do Ruben em 2026-10-13: a
diretoria quer saber quem usa). As outras views não têm nada pessoal.
`usuario_ref` é um pseudônimo estável: o mesmo médico tem o mesmo valor em todas
as views, o que permite contar usuários distintos e montar coortes.

`dia` é a data em horário de Brasília. `criado_em` fica em UTC.

| View | Uma linha por | Serve para |
|---|---|---|
| `usuarios` | conta | base cadastrada, especialidade, origem (Waid ou direto), onboarding |
| `perguntas` | pergunta ao assistente | volume, modo, status, tempo de resposta, custo, anexo, alerta de fármaco |
| `respostas_modelo` | chamada de modelo | custo e erro por modelo/provedor, fallback |
| `acessos` | entrada pela Waid | quem abriu o produto (inclui quem não perguntou nada) |
| `calculadoras` | execução | calculadoras mais usadas, por especialidade |
| `noticias_artigos` | artigo | fila do redator: coletado → publicado, tentativas |
| `noticias_digest` | e-mail de digest | envios e artigos por envio |
| `noticias_favoritos` | favorito | engajamento com o feed |
| `dea_dispositivos` | DEA cadastrado | cobertura por cidade/UF, status, verificações |
| `captacao` | envio de landing page | leads por página, conversão em usuário |
| `acesso` | pessoa com acesso | os três níveis (com acesso, abriu a IA, usou a IA), canal de entrada, profissão e perfil. Inclui quem nunca abriu o app |
| `usuarios_lista` | pessoa com acesso | **nominal**: as colunas de `acesso` mais nome, e-mail, situação, especialidade, UF, contagens de uso e grupos da Waid |
| `uso` | evento de uso | perguntas, ativos e custo ao longo do tempo (022). **Todo mundo**, equipe inclusive: filtre por `conta` (usuários do Médico 360) ou não filtre (todos). Quem perdeu o acesso continua nos períodos em que usou. `tipo`: `pergunta`, `fora_do_tema` (saudação inclusive), `esclarecimento` (a IA pediu detalhes; a pergunta completa vem em outra linha), `calculadora`, `noticia_favoritada`. `vale_para_ativo` marca pergunta e calculadora |
| `sincronizacao` | uma linha | idade da cópia diária da Waid: última rodada, horas desde ela, quantos com acesso |
| `custo_ia` | chamada a modelo que custou | **todo** o gasto com IA, como na fatura (023, Q4): `origem` diz de onde veio (`resposta`, `resposta_agregador`, `triagem`, `clarificacao`, `especialidade`, `citacoes`, `extracao_medicamentos`, `tagger`, `redator_noticias`, `cache_semantico`, `descricao_imagem`, `extracao_calculadora`, `limpeza_bula`...). Antes do registro existir (`historico = true`) só a resposta final tinha custo, então os meses antigos ficam abaixo da fatura. `usuario_ref` nulo: chamada sem médico (agendador e chamadas auxiliares, que não recebem o usuário). Para separar os usuários do Médico 360, cruze com `uso` (`usuario_ref IN (SELECT usuario_ref FROM gerencial.uso WHERE conta)`) |

## Painéis sugeridos para a diretoria

1. **Adoção**
   - Pessoas que usaram, por semana: `usuario_ref` distintos em `perguntas`,
     `calculadoras` ou `noticias_favoritos` (`acessos` é acesso, não uso).
   - Contas novas por semana (`usuarios.dia_cadastro`).
   - Base por especialidade.
2. **Uso**
   - Perguntas por dia, empilhadas por `modo`.
   - Perguntas por usuário ativo.
   - Percentual de perguntas feitas dentro de pasta ou com anexo.
3. **Custo**
   - Custo semanal em USD (`custo_ia`: todo o gasto, como na fatura; cards 13863 e 13869).
   - Custo por usuário ativo.
   - Custo por provedor (`respostas_modelo`).
4. **Qualidade**
   - Tempo de resposta p50/p90.
   - Respostas que não terminaram (`status = 'em_andamento'` com mais de 10 minutos).
   - Taxa de erro e de fallback por modelo.
5. **Módulos**
   - Top calculadoras.
   - Artigos publicados por semana.
   - DEAs ativos por UF.
   - Leads por landing page.

## Ressalvas que mudam o número

- **Quem conta como usuário** (regras do Ruben, migration 019, 2026-10-13): só quem está
  num grupo `[Cursos Active]`, `[CFM]` ou `[ONBOARDING]` da Waid. Quem não está em nenhum
  deles **nunca conta**, nem se tiver aberto a IA (na prática: equipe e contas antigas de
  login direto). Também ficam fora: `role` admin/test e e-mails de domínio de teste
  (`_DOMINIOS_DE_TESTE` na 019: equipe e e-mails descartáveis), com ou sem conta no app.
- **Equipe com e-mail pessoal** (gmail, outlook) o domínio não pega. Desde a migration 020,
  sai por uma linha em `emails_fora_do_painel`, com ou sem conta no app, sem migration nova:
  ```sql
  INSERT INTO emails_fora_do_painel (email, motivo) VALUES ('fulano@gmail.com', 'equipe');
  ```
  Sempre em minúsculas (a tabela recusa maiúsculas). Os e-mails não ficam no repositório.
  Quem está na lista sai de `usuarios`, `acesso` e `usuarios_lista`; o uso e o custo dela
  continuam em `perguntas` e `calculadoras`.
- **Três níveis**, em `acesso`: *com acesso* (está num dos três grupos) > *abriu a IA*
  (tem conta no app) > *usou a IA* (pergunta, calculadora — PREVENT inclusive, desde a
  019 — ou notícia favoritada).
- **Canal de entrada**, decidido pela cópia diária (`membros_waid_service`):
  *Cursos Active* (`[Cursos Active]`, integração do site dos cursos presenciais);
  *LP do Médico 360* (`[CFM]`/`[ONBOARDING]`, sem andar de farmacêutica);
  *Usuário Immerso* (`[CFM]`/`[ONBOARDING]` **e** acesso a um andar de farmacêutica —
  a consulta ao CRM roda também no cadastro dos programas das farmacêuticas). Os andares
  de farmacêutica estão em `ANDARES_FARMACEUTICA` (`app/medicina/canal.py`) e os que não
  são, em `ANDARES_QUE_NAO_SAO_FARMACEUTICA`. Andar novo precisa entrar numa das duas: a
  cópia diária loga em WARNING e alarma (`membros_waid.andar_desconhecido`) enquanto ele
  estiver fora. O canal também é gravado em `users.canal_entrada`.
- **Membro e conta são ligados** pelo id da Waid ou, para conta criada por login direto,
  pelo e-mail.
- **A cópia diária** usa `GET /reports/groups` (grupos, andares e contagem) e
  `GET /groups/{id}/members`; pula grupo vazio, tenta cada chamada 3 vezes e, se a rodada
  falhar, não grava nada e tenta de novo em 1 hora (alarme no Sentry). Rodada fica em
  `audit_logs` (`membros_waid.sincronizacao`).
- **Perfil:** Especialista, Residente, Generalista, Médico com estágio não informado,
  Estudante, Enfermagem, Outro profissional de saúde ou Não informado. A regra completa,
  com a ordem, está em `_perfil` na migration 018. Em resumo: o que o CFM verificou vem
  antes do que o médico declarou, menos residente (o CFM não separa R1 de especialista).
  O grupo da Cursos Active separa enfermagem e estudante, que o onboarding não separa.
  `perfil_fonte` = `cfm`, `grupo_waid` (`[Cursos Active]`/`[ONBOARDING]`) ou `declarado`.
- **Admins da Waid sem conta no app** só saem se o e-mail for de domínio de teste: se
  estiverem num dos três grupos com e-mail pessoal, contam como "com acesso".
- **Perguntas, custo e calculadoras** (`perguntas`, `respostas_modelo`, `calculadoras`)
  continuam contando todo mundo menos admin/test: são o uso e o dinheiro gasto, de quem for.

- **Contas `admin` e `test` estão fora** de todas as views, custo e captação inclusive
  (migration 017). Conta de teste é marcada à mão:
  `UPDATE users SET role = 'test' WHERE email IN (...)`. Ela continua entrando e usando
  o produto, sem o teto semanal, que só vale para `beta_user`. Para voltar a contar:
  `role = 'beta_user'`. Conta de teste ainda não marcada continua contando.
- **`perguntas.custo_usd` já é o total da pergunta.** `respostas_modelo.custo_usd`
  serve para quebrar esse total por modelo. Não somar as duas.
- **A PREVENT não aparece em `calculadoras`**: ela calcula sem gravar execução.
- **`acessos` mede só a entrada pela Waid.** O login por código de e-mail não grava
  auditoria.
- **`cache_hit` é sempre falso** enquanto o cache semântico estiver desligado.
- **Não há histórico de `user_weekly_usage`**: a tabela guarda só a semana corrente
  de cada usuário. O custo ao longo do tempo vem de `perguntas`.
- **O pseudônimo não torna o uso anônimo.** Com poucos médicos por especialidade e
  UF, `usuario_ref` + especialidade identifica a pessoa. O que as views protegem é
  o conteúdo clínico e os dados de contato, não o fato de alguém ter usado o
  produto. Não publicar painel com recorte por usuário fora da diretoria.

## Adicionar uma view

Criar numa migration nova (`CREATE VIEW gerencial.<nome> AS …`). O
`ALTER DEFAULT PRIVILEGES` da 016 já dá leitura ao role. Incluir a view nos dados do
teste e confirmar que a marca `SEGREDO` não aparece nela.

## SQL dos cards

Os cards (KPIs de 7 dias, tendências semanais, custo por modelo, qualidade e módulos)
estão em `docs/dashboard-gerencial.sql`, um bloco `-- name:` por pergunta, com o id do
card logo abaixo (`-- card: 13861`). Todos foram validados em produção com o role
`gerencial_leitura` em 2026-09-28.

O arquivo e o painel não se descolam calados (C29):

- `tests/test_sql_dos_cards.py` roda cada bloco no banco de teste, como o role do Metabase,
  contra as views que as migrations montam. Migration que renomeia ou tira coluna usada por
  card quebra o teste, não o painel.
- `scripts/conferir_cards_metabase.py` compara o arquivo com o SQL salvo nos cards de
  produção (só leitura; ignora comentários e espaços) e aponta card do painel que não está no
  arquivo. Precisa de `METABASE_URL` e `METABASE_API_KEY`.

Os cards da aba "Números RCA" leem o BigQuery da Waid (banco "Data Sheets", id 100), não o
Postgres: ficam em `docs/dashboard-gerencial-rca.sql`, que o script confere e o teste não roda
(só verifica que todo bloco tem card e que o arquivo não tem e-mail). A equipe sai desses
números pelo card-base 15841, "Base RCA: membros reais (sem equipe)", fora do painel: é o
único lugar com os e-mails pessoais da equipe, e por isso ele não é versionado. Pessoa nova
na equipe entra lá, uma vez, e vale para todos os cards da aba.

Mudou um card no Metabase: mude o bloco aqui no mesmo dia, e vice-versa.

## Onde está o painel

- Instância: `metabase-pro.paciente360.com.br`, banco "Médico 360 - Railway" (id 331),
  conectado com o login `metabase`.
- Coleção "Médico 360 — Gerencial" (id 1783), perguntas 13861 a 13875, 14257
  (Com acesso), 14258 (Usaram a IA), 14290 (funil), 14291 (Abriram a IA), 14292 (Base por
  perfil), 14293 (Funil por canal) e 14294 (Lista de usuários, nominal). Aba "Números RCA":
  14818 (Postgres) e 14820, 14821, 14822, 14851, 14884, 14885, 14917 (BigQuery), mais o
  card-base 15841.
- Dashboard "Médico 360 — Painel Gerencial":
  <https://metabase-pro.paciente360.com.br/dashboard/1651>.

Ao mudar um card no Metabase, atualizar o bloco correspondente no `.sql`: o arquivo é a
fonte para recriar o painel.
