# Plano: Phoenix em instância própria

18/12/2026 · revisado contra o código do repositório

## Resumo

O Phoenix sai do Phoenix Cloud (`app.phoenix.arize.com`) e passa a rodar no
Railway, como um serviço novo no projeto do backend. Os dados dele ficam num
schema `phoenix` **dentro do Postgres que já existe**, acessado por um usuário
próprio que só enxerga esse schema. Login obrigatório e 30 dias de retenção.

A parte de código **já está feita** (etapa 3). O que falta é criar o usuário e
o schema no banco, subir o serviço no Railway, configurar o Phoenix pela
interface, trocar as variáveis do backend e validar.

Premissas, conferidas no código:

- [x] Hospedagem no Railway: backend, Postgres e Redis já estão lá
- [x] Python, com `arize-phoenix-otel` 0.17.1 fixado em `requirements.txt`
- [x] ~~LangChain~~ não se aplica: o projeto chama os provedores por `httpx` e
  escreve os spans à mão (`app/core/telemetry.py`)
- [ ] Volume de equipe pequena, sem alta disponibilidade (a confirmar)

## Arquitetura e decisões

```
backend (FastAPI) ──HTTPS /v1/traces──▶ Phoenix (imagem Docker, sem estado)
                                          │  usuário `phoenix`
                                          ▼
                      Postgres existente: public, calculators, gerencial … + phoenix
                                          ▲
                        equipe (login) ───┘ (pela interface do Phoenix)
```

| Decisão | Escolha | Motivo |
| --- | --- | --- |
| Banco | Schema `phoenix` no Postgres atual | Um serviço a menos para pagar e cuidar. O volume de traces com 30 dias de retenção é pequeno |
| Acesso ao banco | Usuário `phoenix`, dono só do próprio schema | O Phoenix fica exposto na internet. Com o usuário `postgres`, invadi-lo daria acesso aos dados clínicos |
| Backup | Traces fora do `pg_dump` | São descartáveis e levam trechos de perguntas e respostas; no dump ficariam guardados além dos 30 dias |
| Serviço | Imagem `arizephoenix/phoenix:23.0.0`, sem pasta no repositório | Não há código nosso para buildar; atualizar é trocar a tag |
| Envio | HTTPS em `/v1/traces`, protocolo forçado no código | Usa o domínio público do Railway, sem porta extra |
| Retenção | 30 dias | Limita disco e exposição de dados sensíveis (LGPD) |
| Mascaramento | Desligado, com chave liga/desliga pelo painel | Ver etapa 3, item 6 |

Conferido no código do Phoenix 23.0.0: com `PHOENIX_SQL_DATABASE_SCHEMA`, todas
as tabelas **e** a tabela de migrações (`alembic_version`) ficam no schema
configurado (`phoenix/db/models.py`, `MetaData(schema=...)`;
`phoenix/db/migrations/env.py`, `version_table_schema`). Nada vai para `public`.
O Alembic do backend não usa `include_schemas`, então também não enxerga as
tabelas do Phoenix nem tenta apagá-las.

O que se aceita ao dividir o banco:

- **Disco compartilhado.** Se o volume encher, a API cai junto. A retenção de 30
  dias segura isso; acompanhar nas primeiras semanas (etapa 6).
- **Conexões compartilhadas.** O backend abre até 40 por processo
  (`app/core/database.py`), e o Phoenix soma as dele. Conferir a folga uma vez
  (etapa 1).
- **Migrações do Phoenix rodam no banco de produção** a cada atualização de
  versão. Só tocam o schema `phoenix`, mas fazer em horário calmo.

O lote (`batch=True`) continua no código. É ele que torna a instância própria
segura para a API: se o Phoenix cair ou ficar lento, o envio falha numa thread
separada e as respostas não param.

## Etapa 1: usuário e schema no Postgres

No Postgres de produção (Railway → Postgres → **Data → Query**, ou `psql` com a
URL pública), como `postgres`:

```sql
CREATE ROLE phoenix LOGIN PASSWORD 'SENHA-FORTE';
CREATE SCHEMA phoenix AUTHORIZATION phoenix;
GRANT CREATE ON DATABASE railway TO phoenix;
```

O `GRANT` é obrigatório. Toda vez que inicia, o Phoenix roda
`CREATE SCHEMA IF NOT EXISTS phoenix`, e o Postgres confere a permissão de criar
schema no banco **antes** de ver que ele já existe. Sem a permissão, o boot
falha com `permission denied for database railway` (visto em 18/12/2026). Ela
deixa o usuário criar schemas novos, não ler os que já existem.

E, de passagem, a folga de conexões:

```sql
SHOW max_connections;
SELECT count(*) FROM pg_stat_activity;
```

Se o uso atual somado a ~20 do Phoenix chegar perto do limite, avisar antes de
seguir (`scripts/medir_conexoes_presas.py` ajuda a ler o número).

O usuário `phoenix` não recebe permissão em nenhuma outra tabela: elas
pertencem a outro dono, e o Postgres não dá leitura a terceiros por padrão.

**Pronto quando:** conectado como `phoenix`, `SELECT 1 FROM users LIMIT 1`
falha com `permission denied`.

## Etapa 2: serviço do Phoenix no Railway

1. No projeto do backend: **New → Docker Image** → `arizephoenix/phoenix:23.0.0`
   (confira a tag no [Docker Hub](https://hub.docker.com/r/arizephoenix/phoenix)).
   Não use os templates: eles criam um Postgres a mais.
2. Antes do primeiro boot, preencha as variáveis abaixo. A senha inicial e a
   retenção só são lidas nesse momento.
3. **Settings → Healthcheck Path:** `/readyz` (testa também o banco).
4. **Memória:** 2 GB (1 GB é o mínimo; 512 MB derruba consultas grandes).
5. **Networking → Generate Domain**, com porta de destino **6006** (o Phoenix
   não lê a `PORT` do Railway). Não crie proxy TCP para a 4317.
6. Preencha `PHOENIX_ROOT_URL` e `PHOENIX_CSRF_TRUSTED_ORIGINS` com o domínio
   gerado e reimplante.

| Variável (serviço do Phoenix) | Valor | Para quê |
| --- | --- | --- |
| `PHOENIX_SQL_DATABASE_URL` | `postgresql://phoenix:SENHA@${{Postgres.RAILWAY_PRIVATE_DOMAIN}}:5432/railway` | Banco pela rede interna. Confira o nome do serviço (`Postgres`) e do banco (`railway`) no painel |
| `PHOENIX_SQL_DATABASE_SCHEMA` | `phoenix` | Isola as tabelas no schema da etapa 1 |
| `PORT` | `6006` | O health check do Railway bate na `PORT` (padrão 8080); o Phoenix escuta na 6006 |
| `PHOENIX_HOST` | `::` | O health check chega por IPv6 interno; o padrão do Phoenix (`0.0.0.0`) só escuta IPv4 e recusa a conexão. `::` aceita os dois |
| `PHOENIX_ENABLE_AUTH` | `true` | Exige login ou chave em tudo |
| `PHOENIX_SECRET` | 64 caracteres aleatórios | Assina os tokens; trocar depois invalida as credenciais |
| `PHOENIX_DEFAULT_ADMIN_INITIAL_PASSWORD` | senha forte | Evita a senha padrão `admin` |
| `PHOENIX_ENABLE_STRONG_PASSWORD_POLICY` | `true` | Exige 12+ caracteres |
| `PHOENIX_USE_SECURE_COOKIES` | `true` | Cookies só por HTTPS |
| `PHOENIX_DEFAULT_RETENTION_POLICY_DAYS` | `30` | O padrão é guardar para sempre |
| `PHOENIX_ROOT_URL` | `https://SEU-DOMINIO` | Endereço público da interface |
| `PHOENIX_CSRF_TRUSTED_ORIGINS` | `https://SEU-DOMINIO` | Liga a proteção contra CSRF |
| `PHOENIX_TELEMETRY_ENABLED` | `false` | Desliga a telemetria de uso do próprio Phoenix |

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

**Pronto quando:** `https://SEU-DOMINIO/readyz` responde 200, a tela de login
abre, e `\dt phoenix.*` no banco lista as tabelas do Phoenix (e nada novo em
`public`).

## Etapa 3: acesso e segurança

Os spans levam até 2.000 caracteres de cada pergunta e resposta, depois do DLP.
O acesso precisa estar fechado antes do primeiro envio real.

1. Entre com `admin@localhost` e a senha inicial, e troque a senha.
2. Crie os usuários: `Member` para quem desenvolve, `Viewer` para quem só consulta.
3. Em **Settings → API Keys**, crie uma **chave de sistema** por ambiente
   (produção e homologação). Ela sobrevive à saída de quem a criou.
4. Guarde `PHOENIX_SECRET`, a senha do usuário `phoenix` no banco, a senha de
   admin e as chaves no gerenciador de senhas. Não cole nenhuma delas em
   conversa: a chave do Arize vazou assim em 21/09/2026.
5. Confira em **Networking** que não há proxy TCP para a porta 4317.
6. **Mascaramento: recomendação é deixar desligado.** O DLP já tira CPF, RG,
   cartão SUS, contato, endereço e nomes antes de qualquer envio, mas deixa
   passar data de nascimento, idade, CRM, prontuário e convênio
   (`docs/inventario-tratamento-de-dados.md`, seção 3). Com instância própria,
   login obrigatório e 30 dias de retenção, o risco residual é baixo, e sem o
   texto o Phoenix perde o uso principal: ler e avaliar respostas.
   Se a decisão for mascarar, basta definir no **serviço do backend**:

   ```bash
   OPENINFERENCE_HIDE_INPUTS=true
   OPENINFERENCE_HIDE_OUTPUTS=true
   ```

   O código já respeita as duas. Modelo, tokens, custo e duração continuam visíveis.

**Pronto quando:** `https://SEU-DOMINIO/v1/projects` responde 401 sem chave.

## Etapa 4: código — FEITO

| Arquivo | Mudança |
| --- | --- |
| `app/core/telemetry.py` | `register()` recebe endereço com `/v1/traces`, `protocol="http/protobuf"` e `api_key` explícitos. Antes o destino vinha das variáveis de ambiente, e o pacote só acerta isso para `app.phoenix.arize.com`: qualquer outro domínio cai em gRPC na porta 4317, e os spans somem sem erro. |
| `app/core/telemetry.py` | O tracer é envolvido no `OITracer`. Sem isso, `OPENINFERENCE_HIDE_*` não teria efeito: as variáveis só valem dentro dele, e os spans daqui não passam por auto-instrumentor. |
| `app/core/telemetry.py` | Chave definida com `PHOENIX_ENDPOINT` vazio dispara o alarme `phoenix_desligado`, em vez de mandar os traces para um destino adivinhado. |
| `app/core/config.py` | `phoenix_endpoint` perde o valor padrão (era o espaço pessoal no Arize). |
| `scripts/backup_producao.py` | `pg_dump` com `--exclude-schema=phoenix` (constante `SCHEMAS_FORA_DO_BACKUP`). |
| `scripts/verificar_restore.py` | Não cobra no restore os schemas que o backup deixa de fora. |
| `.env.example`, `docs/ARQUITETURA_TECNICA.md` | Variáveis novas; a menção ao Phoenix Cloud saiu. |
| `requirements.txt` | `openinference-instrumentation==0.1.59` fixado, agora que é importado direto. |
| `tests/test_telemetria_batch.py` | Endereço, protocolo, chave, chave sem endereço e mascaramento com span real; o teste do `register()` real confere `Transport: HTTP + protobuf` no banner. |

Variáveis do **serviço do backend** no Railway (troca na virada, etapa 5):

| Variável | Valor |
| --- | --- |
| `PHOENIX_ENDPOINT` | `https://SEU-DOMINIO` (só a base) |
| `PHOENIX_API_KEY` | chave de sistema da etapa 3 |
| `PHOENIX_PROJECT_NAME` | `medico-360` (homologação: outro nome ou outra chave) |
| `PHOENIX_COLLECTOR_ENDPOINT` | **apagar**, se existir. Não é mais lido |

O backend poderia falar com o Phoenix pela rede interna do Railway, mas o
domínio público com HTTPS é o caminho testado e o mesmo para homologação e
máquina local. Fica como está.

## Etapa 5: virada e validação

**Ordem da virada.** Depois do deploy deste código, chave definida sem
`PHOENIX_ENDPOINT` alarma `phoenix_desligado`. Para não alarmar à toa:

1. Etapas 1 a 3 concluídas, chave de sistema em mãos.
2. No serviço do backend, defina `PHOENIX_ENDPOINT` e `PHOENIX_API_KEY` novos.
3. Faça o deploy do código (commit e push).

Valide primeiro em homologação ou na máquina local, depois em produção.

- [ ] O log de inicialização mostra `Transport: HTTP + protobuf`, o seu domínio
  e a linha `Phoenix ativado → ... endpoint='https://SEU-DOMINIO/v1/traces'`
- [ ] Uma pergunta real aparece no projeto `medico-360`: span `medico360.orquestrador`
  com o span do provedor aninhado, modelo, tokens, duração e `llm.cost.total`
- [ ] Se o mascaramento estiver ligado: `input.value` e `output.value` como `__REDACTED__`
- [ ] Com uma chave errada, a API continua respondendo e o log mostra `401`
- [ ] Depois de reimplantar o Phoenix, traces e usuários continuam lá
- [ ] A política de retenção mostra 30 dias
- [ ] Um `python -m scripts.backup_producao` gera o dump sem o schema `phoenix`
  (`pg_restore -l ARQUIVO | grep phoenix` não acha nada)
- [ ] Nenhum serviço ou `.env` aponta mais para `app.phoenix.arize.com`

| Sinal no log | Causa provável | Correção |
| --- | --- | --- |
| `Transport: gRPC` | Código antigo no ar | Conferir o deploy |
| `401 Unauthorized` | Chave ausente, errada ou de outra instância | Conferir `PHOENIX_API_KEY` |
| Alarme `phoenix_desligado` com "PHOENIX_ENDPOINT está vazio" | Variável não definida | Etapa 4, tabela de variáveis |
| Phoenix não sobe, `permission denied for database railway` | Falta permissão de criar schema | `GRANT CREATE ON DATABASE railway TO phoenix;` |
| Phoenix não sobe, `permission denied for schema` | Schema criado sem `AUTHORIZATION phoenix` | `ALTER SCHEMA phoenix OWNER TO phoenix;` |
| Health check `connection refused` na porta 8080 | Falta `PORT=6006` no serviço do Phoenix | Etapa 2, tabela de variáveis |
| Health check `connection refused` na 6006, endereço `fd12:...` | Phoenix escutando só IPv4 | `PHOENIX_HOST=::` |
| Nenhum erro, nenhum trace | Projeto errado ou filtro de data na interface | Conferir `PHOENIX_PROJECT_NAME` |

**Documentos a atualizar no dia da virada** (descrevem o estado em produção,
então só mudam quando ele mudar):

- [ ] `docs/inventario-tratamento-de-dados.md`: a linha do Arize Phoenix vira
  "Phoenix (instância própria, schema `phoenix` no Postgres do Railway)". A
  Arize deixa de ser subprocessador
- [ ] `docs/juridico/RASCUNHO-politica-de-privacidade.md`: mesma troca
- [ ] `docs/pendencias.md` e `docs/ARQUITETURA_TECNICA.md` §12.3: a rotação da
  `PHOENIX_API_KEY` do Arize deixa de ser necessária (a chave antiga morre com
  a conta); marcar como resolvida pela migração
- [ ] `docs/runbook.md`: entrada "Phoenix sem traces" com a tabela acima
- [ ] `docs/ARQUITETURA_TECNICA.md`: diagrama de observabilidade

## Etapa 6: operação

- **Backup:** o schema `phoenix` fica **fora** do `backup_producao.py` de
  propósito. Se o banco for perdido, o que se perde do Phoenix são traces de
  até 30 dias, usuários e chaves, que se recriam em minutos (etapa 3). Se um dia
  houver no Phoenix algo que não se recria (datasets, anotações, avaliadores),
  tirar `phoenix` de `SCHEMAS_FORA_DO_BACKUP`.
- **Disco:** acompanhar o tamanho do schema toda semana no primeiro mês:

  ```sql
  SELECT pg_size_pretty(sum(pg_total_relation_size(format('%I.%I', schemaname, tablename)))::bigint)
  FROM pg_tables WHERE schemaname = 'phoenix';
  ```

- **Retenção:** depois do primeiro boot, muda só pela interface do Phoenix.
- **Falha silenciosa que continua possível:** o alarme `phoenix_desligado` só
  cobre falha na inicialização. Phoenix fora do ar ou chave revogada depois do
  boot aparecem apenas no log do exportador. O health check `/readyz` cobre o
  primeiro caso; para o segundo, vale um alarme sobre os erros de exportação
  (pendência futura, não bloqueia a virada).

Para atualizar a versão do Phoenix:

1. Ler o [guia de migração](https://github.com/Arize-ai/phoenix/blob/main/MIGRATION.md)
   de cada versão principal no caminho.
2. Backup do schema antes (aqui ele não está no backup normal):
   `pg_dump --format=custom --schema=phoenix` com a URL de produção.
3. Trocar a tag da imagem e reimplantar, em horário calmo. O Phoenix migra o
   próprio schema ao iniciar.
4. Repetir a validação da etapa 5.
5. Se falhar: restaurar o schema e voltar a tag, nessa ordem.

Atualizar `arize-phoenix-otel` ou o OpenTelemetry no backend é outra coisa:
seguir o aviso em `requirements.txt` e rodar `tests/test_telemetria_batch.py`.

## Histórico do Phoenix Cloud

Os dados antigos seguem um caminho separado e não bloqueiam a virada.

- [ ] Escrever para o suporte da Arize pedindo prazo de retenção e exportação
- [ ] Sem exportação, decidir se vale manter a conta só como arquivo
- [ ] Recriar à mão prompts, anotações e avaliadores que existiam lá

## Fontes

- [Configuração do Phoenix](https://www.arize.com/docs/phoenix/self-hosting/configuration.md)
- [Autenticação do Phoenix](https://www.arize.com/docs/phoenix/self-hosting/features/authentication.md)
- [Pacote phoenix.otel para Python](https://www.arize.com/docs/phoenix/sdk-api-reference/python/arize-phoenix-otel.md)
- [Mascaramento de atributos](https://www.arize.com/docs/phoenix/tracing/how-to-tracing/advanced/masking-span-attributes)
- Conferido no código: `register()` e escolha de transporte (`phoenix/otel/otel.py`,
  `arize-phoenix-otel` 0.17.1); mascaramento do `OITracer`
  (`openinference/instrumentation/_spans.py`, 0.1.59); schema do banco
  (`phoenix/db/models.py` e `phoenix/db/migrations/env.py`, `arize-phoenix` 23.0.0)
