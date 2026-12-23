# Plano de correções 2 — auditoria de 2026-12-21

> Origem: auditoria em sete frentes (código morto do backend e dos frontends,
> memória e telas de carregamento, prompts, arquitetura, dashboard gerencial,
> módulo de notícias) mais o diagnóstico da Waid, todas somente leitura, sobre o
> commit `98f3a3d`. Este documento é o plano de execução, não a análise.
>
> **Status (2026-12-23):** Fases 0 a 3 com portão fechado; Fase 4 feita, falta só a
> homologação do embed (Ruben) para fechar o portão; Fase 5 com C35 a C41 feitos (Sonnet
> 5.5 nos modos clínicos desde 23/12) e C42 em espera; C43 a C47 e o NER do histórico
> feitos; C48 no ar, falta a leitura final da memória; Q1 a Q10 decididas. A lista curta do
> que está aberto fica no topo de `docs/pendencias.md`.
> Atualize o estado no próprio item ao concluir, e aquela lista junto.
>
> O plano de setembro (`docs/plano-correcoes.md`) saiu do repo em 2026-12-23; está no
> git em `c6a996e:docs/plano-correcoes.md`, e a decisão D1 dele foi para o item 18 do
> `docs/debitos.md`. As tarefas daqui usam o prefixo **C** e as decisões o prefixo **Q**,
> para não colidir com os T1–T12 e D1–D2 de lá.

## Como ler este documento

Cada tarefa traz o problema, o que fazer, **como verificar** e, quando existe, o
que NÃO fazer. Esforço: P (horas), M (um a dois dias), G (mais que isso).
"Quem": **código** (dá para fazer no repositório) ou **Ruben** (painel, produção,
Waid, Metabase ou decisão).

A ordem das fases importa: cada uma tem um portão no fim, e a seguinte só começa
com o portão fechado. Dentro de uma fase as tarefas são independentes, salvo
quando o item diz "depende de".

### O que a auditoria NÃO verificou

Vale para o plano inteiro; cada correção precisa fechar a sua parte disto.

- A suíte de testes não foi rodada (o Postgres de teste depende do Docker, que
  estava desligado). Nenhuma afirmação "coberto por teste" foi confirmada.
- Nenhum app foi aberto em navegador e nenhuma chamada a modelo foi feita. Os
  defeitos de fluxo de tela e de prompt vêm de leitura do código.
- Memória foi medida em Windows, com PDFs sintéticos. As proporções valem para
  Linux; os valores absolutos, não.
- Painel do Railway e logs de produção não foram vistos.
- Os cards do BigQuery no dashboard não rodaram (falta de escopo na conexão).
- O login do Metabase não lê as tabelas base, por projeto: as contagens
  "independentes" foram feitas sobre as views de nível mais baixo.

### Regras de execução

1. Uma branch por fase, um commit por tarefa, com o identificador no título
   (`C1: libera páginas do pdfplumber`). Reverter uma tarefa é reverter um commit.
2. Suíte verde antes de cada commit. Teste novo primeiro, falhando contra o
   defeito, depois a correção.
3. Nada deste plano roda contra o `.env` atual: ele aponta para o banco de
   produção (ver C2 e P2).
4. Migration nova sobe ANTES do código que depende dela, como manda o roteiro de
   subida (`docs/ARQUITETURA_TECNICA.md` §12.3).
5. Prompt clínico não muda de texto sem a avaliação da Fase 5 (C35).

---

## Fase 0 — preparar o terreno

Sem isto as outras fases são feitas no escuro. Nenhum item altera código de
produto.

### P1 — Suíte rodando e linha de base registrada · P · Ruben + código

Subir o container `pgvector/pgvector:pg16` na porta 55433 (comando no topo de
`tests/conftest.py`), `python -m spacy download pt_core_news_sm`, rodar a suíte
inteira e anotar aqui: total, falhas, tempo. Rodar também `npm test` do
`frontend-app` e o lint/tsc dos sete apps.

**Verificar:** o número de testes bate com a coleta (1815 em 111 arquivos) e as
falhas, se houver, estão listadas por nome antes de qualquer mudança.

**Estado (2026-12-21):** backend rodado sobre `98f3a3d`: **1809 passed, 6 skipped
(1815), 0 falhas, 2m50s** (Windows, container `m360-test-db`). Falta: `npm test`
do `frontend-app` e lint/tsc dos sete apps.

### P2 — `.env` local fora do banco de produção · P · Ruben

O `.env` da raiz tem `DATABASE_URL` em `*.rlwy.net` com `APP_ENV=development`.
Trocar por um banco local (o próprio container do P1 serve) e guardar a DSN de
produção fora da pasta do projeto, para uso consciente em scripts de leitura.

**Verificar:** `python -c "from app.core.config import get_settings; print(get_settings().database_url)"` não mostra host do Railway.

### P3 — Conferência do painel do Railway · P · Ruben

Anotar o valor real de cada item; vários estão pendentes desde setembro.

- [x] `NOTICIAS_URL`, `FRONTEND_URL`, `CALCULADORAS_URL` fora de localhost (boot de 2026-12-21 sem "Configuração perigosa"); `DEA_URL` só é conferida com `DEA_ENABLED=true`
- [x] `REDIS_URL` definida no serviço do backend (fora de localhost; `/health/ready` com redis ok)
- [x] `SENTRY_DSN` definida (log: "Sentry ativo")
- [x] `RAILWAY_DEPLOYMENT_DRAINING_SECONDS=90` (valor lido no painel por Ruben em 2026-12-22: 90, igual ao `--timeout-graceful-shutdown`)
- [x] Healthcheck apontando para `/api/v1/health/ready` (2026-12-21). Exigiu `PORT=8000` no serviço: o healthcheck usa a porta da variável `PORT`, e o uvicorn escuta fixo na 8000
- [x] "Wait for CI" ligado nos 8 serviços do repo (estava desligado em todos; `railway config apply` do C46 em 2026-12-22)
- [x] Revisão atual do banco no head `021_interno_atividade` (`/health/ready` com `schema` ok em 2026-12-21)
- [x] Serviços do repositório antigo `medico360-news` (worker e API): não existem no projeto Médico 360 (2026-12-22; o serviço `News` é o `noticias-app` deste repo)
- [x] Limite de memória do serviço do backend (define a urgência de C1): **10 GB e 10 vCPU**
  (`limitOverride` do serviço, plano Pro, 1 réplica; lido com `railway status --json` em
  2026-12-23). O patamar de ~460 MiB é uns 4,5% disso: o C1 não tem urgência de memória.
- [x] Achado fora da lista (2026-12-22): o log do banco repetia dois erros por segundo
  (`pg_cron` procurando o banco `postgres`, que não existia). Resolvido com
  `CREATE DATABASE postgres` e com OK do Ruben; detalhes no runbook, "Postgres fora do ar".

### P4 — Ler três logs de produção · P · Ruben

- `orquestrador_query_obsoleto` nos últimos 90 dias: houve ocorrência? Com `user_agent` de quem? (destrava C32)
- `Stream falhou em sonar-pro`: aparece em conversas dentro de pasta? (confirma C20)
- `este processo é o líder` vindo de host que não é o Railway (confirma se C2 já aconteceu)

**Feito (2026-12-22).** Busca filtrada pelo CLI (`railway logs <deploy> --filter`) nos
43 deploys do backend desde 03/11. O Railway guarda ~28 dias, então a janela real foi de
24/11 a 22/12, não de 90 dias.
- `orquestrador_query_obsoleto`: **0**.
- `Stream falhou em sonar-pro`: **0**. Qualquer `Stream falhou`, de qualquer modelo:
  também **0**. Nenhuma resposta caiu no fallback no período.
- `este processo é o líder`: 42 linhas, uma eleição por deploy (cinco no deploy em uso,
  reeleições depois do reinício do banco de 22/12). O log do Railway só mostra processos
  do Railway: uma máquina local nunca apareceria aqui, então esta pergunta não se
  responde por este caminho. O C2 já impede o agendador fora do ambiente certo.

### P5 — Três consultas de conferência · P · Ruben (DBeaver, tabelas base)

- `digest_sends` consecutivos do mesmo usuário com `article_ids` repetidos (confirma C9)
- `interaction_responses` com `model_used='claude-sonnet-5'` e `tokens_out` igual a 700 ou 4096 (mede o truncamento de C21)
- `interno.atividade` agrupado por `role` e `canal_entrada` nulo: quem são as 16 contas que fazem 58% das perguntas (destrava Q1)

**Feito (2026-12-23),** no banco de produção, em transação só de leitura e sem nome
nem e-mail na saída:
- **Digest (C9):** de 01/09 a 23/12, 440 pares de digests seguidos do mesmo usuário
  (16 usuários); 269 (61%) repetiam ao menos um artigo e 73 eram idênticos. Por dia,
  de 15 a 20/12 repetiam de 30% a 100% dos pares; **desde 21/12 (C9 no ar), 0 de 17**.
- **Truncamento do Sonnet (C21):** das 62 respostas do `claude-sonnet-5` (23/09 a
  23/12), 2 pararam exatamente em 4096 tokens (20/10 e 08/11) e nenhuma em 700. Nenhuma
  tem a marca `truncada`, que só existe desde o C21. O corte em massa do modo rápido
  que a avaliação mediu (C38) quase não aparecia em produção: o rápido foi pouco usado
  com o Sonnet.
- **Quem pergunta (Q1):** 1228 perguntas de 46 contas. As 16 que mais perguntam fazem
  **92,5%** (1136), não 58%: 8 `beta_user` com canal de entrada (599), 1 `admin` sem
  canal (263, 21% do total sozinho), 4 `beta_user` sem canal (96), 3 `test` (178).
  Somando tudo: `beta_user` com canal 52%, `admin` 21%, `test` 17%, `beta_user` sem
  canal 9%. Uso de equipe e teste ainda é 38% das perguntas.

**Portão da Fase 0:** P1 verde e registrado; P2 feito; P3 e P4 anotados neste
arquivo.

---

## Fase 1 — riscos

Tudo aqui é pequeno, localizado e não muda comportamento visível ao médico.

### C1 — `extract_pdf` libera as páginas · P · código

**Problema.** `app/services/file_extractor_service.py:238-250` percorre
`pdf.pages` sem liberar. Medido: PDF sintético de 83 KB (100 páginas × 4.000
retângulos) leva o processo a 1,9 GB; com a liberação, 53 MB, texto idêntico. O
teto de 50 mil caracteres não protege, porque página com muito vetor e pouco
texto nunca o atinge.

**Fazer.** `page.flush_cache(); page.close()` num `finally` dentro do laço.
Acrescentar orçamento de tempo de extração (por exemplo 10 s, depois trunca com
o aviso que `aviso_de_extracao()` já sabe dar) e um `anyio.CapacityLimiter(2)`
nas três chamadas em thread de `app/api/v1/endpoints/uploads.py:116-120`.

**Verificar.** Teste que gera o PDF sintético (o gerador está descrito na
auditoria; `reportlab` ou escrita manual de objetos) e afirma pico de memória
abaixo de um teto folgado via `tracemalloc`, mais igualdade do texto extraído
antes e depois.

**Estado:** feito (`C1:` na branch). Medido com o gerador do teste: 20 páginas × 2.000 retângulos, pico de 165 MB → 15 MB, texto idêntico. Orçamento de 10 s entre páginas (a primeira sempre é lida) com aviso de leitura parcial; `CapacityLimiter(2)` nas três extrações em thread.

### C2 — Agendadores só no ambiente certo · P · código

**Problema.** `app/main.py:106-107` sobe `Lideranca("agendadores")` sem olhar
`APP_ENV`, e `app/core/lider.py:200` disputa o advisory lock no banco
configurado. Um `uvicorn` local contra o banco de produção pode virar líder e
rodar expurgo, pipeline de notícias e digest da máquina de desenvolvimento.

**Fazer.** Agendadores só sobem com `APP_ENV=production` (ou flag explícita
`AGENDADORES_ATIVOS=true`); incluir o ambiente no `PREFIXO` de `lider.py:69`.
Logar "agendadores desligados neste ambiente" no caso contrário.

**Verificar.** Teste: em `development`, `subir_agendadores` não é chamado; em
`production`, é. Na subida, aceitar até 60 s de sobreposição num único deploy
por causa da troca do nome do lock (os jobs já toleram).

**Estado:** feito. `AGENDADORES_ATIVOS` (ausente = segue `APP_ENV`); prefixo do lock `medico360:<ambiente>:agendador:`.

### C3 — Teto de tempo por rodada de agendador · P · código

**Problema.** Nenhum laço limita a rodada (`expurgo_agendado._laco`,
`vigilancia_agendada._laco`, `news_agendado.processar_pendentes`,
`membros_waid_service._laco`). `app/services/email_service.py:33` chama
`sg.send` em thread sem timeout: um envio pendurado trava o laço de notícias, o
líder segue respondendo e ninguém assume.

**Fazer.** `asyncio.wait_for(rodada, teto)` em cada laço, teto por job (começar
folgado: 30 min para notícias). Timeout no cliente do SendGrid — conferir o
parâmetro na versão instalada antes.

**Verificar.** Teste com rodada que nunca retorna: o laço loga o timeout e segue
para o ciclo seguinte.

**Estado:** feito. Tetos: expurgo 60 min, vigilância 15 min, membros da Waid 30 min, notícias 30 min. SendGrid: `sg.client.timeout = 30` (o construtor não aceita timeout; o `python_http_client` 3.3.7 repassa o atributo a cada requisição).

### C4 — Readiness confere a revisão do banco; commit no `/health` · P · código

**Problema.** `app/api/v1/endpoints/health.py:63-80` olha só Postgres e Redis.
Código à frente da migration dá 500 em toda rota autenticada com o health verde.
Nada informa qual commit está no ar.

**Fazer.** O readiness compara `alembic_version` com o head embutido na imagem:
503 só quando o banco está ATRÁS (banco à frente passa — a regra é migration
antes do código). `/health` devolve `RAILWAY_GIT_COMMIT_SHA`, que vira também o
`release` padrão do Sentry.

**Verificar.** Teste com `alembic_version` atrasada recebe 503 com
`schema: desatualizado`. Só tem efeito em produção se o healthcheck do Railway
apontar para `/health/ready` (P3).

**Estado:** feito. `dependencies.schema` no `/health/ready` (`desatualizado` = 503; banco à frente passa; sem `alembic_version` = desatualizado). `/health` devolve `commit` de `RAILWAY_GIT_COMMIT_SHA`, que também vira o `release` do Sentry quando `SENTRY_RELEASE` está vazia.

### C5 — Validação de boot acusa configuração perigosa · P · código

**Problema.** `app/core/config.py:298-346` aceita em produção URLs em localhost
(linhas 63, 64, 107, 158, 212, 264) e `SENTRY_DSN` vazio, caso em que toda a
vigilância fica muda. O `.env.example` nem carrega: falha em
`EMBED_ALLOWED_ORIGINS=` (linha 50) e traz duas variáveis removidas
(linhas 125 e 137).

**Fazer.** Passo 1 (agora): `logger.error` + alarme no boot para cada caso.
Passo 2 (depois do P3): vira `ValueError`. Consertar o `.env.example`,
acrescentar `SESSION_MAX_AGE_HOURS`, `SEMANTIC_CACHE_ENABLED`,
`EMBED_EMAIL_FALLBACK_ENABLED`.

**Verificar.** Teste que carrega `Settings(_env_file='.env.example')` sem erro;
teste de que `NOTICIAS_URL` em localhost com `APP_ENV=production` alarma.

**Não fazer.** O passo 2 antes do P3: derruba o deploy se faltar variável.

**Estado:** passo 1 feito (`configuracao_perigosa()` + `logger.error` + `alarmar` no boot). `.env.example` carrega; saíram `NEWS_DIGEST_HOUR` e `NEWS_DIGEST_JANELA_DIAS`; entraram as três variáveis e `AGENDADORES_ATIVOS`. Passo 2 espera o P3.

### C6 — Limite de corpo vale para envio em blocos · P · código

**Problema.** `app/core/body_limit.py:44` só confere quando há `Content-Length`.
Um POST JSON com `Transfer-Encoding: chunked` é lido inteiro em memória.

**Fazer.** Embrulhar o `receive` ASGI contando bytes de `http.request`; 413 ao
passar do limite. Não tocar no caminho de resposta (streaming).

**Verificar.** Teste com corpo em blocos acima do limite recebe 413; o stream do
orquestrador continua passando.

**Estado:** feito. O `receive` conta bytes e levanta `CorpoGrandeDemais` (uma `HTTPException` 413, que o FastAPI repassa ao interpretar o corpo); o `send` só é observado.

### C7 — Imagens em base64 fora do caminho quando não são usadas · P · código

**Problema.** `app/services/data_subject_service.py:136-142` faz
`select(FileExtraction)` inteiro e usa só `bool(a.image_base64)` (`:266`):
~335 MB para um médico com 50 imagens. `uploads.py:185` faz `db.refresh` que
relê os ~6,7 MB recém-gravados.

**Fazer.** `image_base64 = mapped_column(..., deferred=True)` no modelo, com
`undefer` explícito nos dois pontos que precisam da imagem
(`file_extractor_service.py:113` e `:166`). A exportação passa a selecionar
`image_base64.is_not(None)`. Remover o `refresh`.

**Verificar.** Testes de exame e de exportação continuam verdes; teste novo
afirma que a consulta da exportação não seleciona a coluna (inspecionar o SQL
compilado).

**Estado:** feito. `deferred=True`; `buscar_extracao_com_imagem()` (com `undefer` e `populate_existing`) nos dois pontos que usam a imagem; a exportação seleciona `image_base64 IS NOT NULL`; `refresh` removido do upload.

### C8 — Backup automático, cifrado, com ensaio de restore · M · Ruben + código

**Problema.** `scripts/backup_producao.py` é manual e exige Docker local. Último
dump: 13/10. Nove dumps em claro em `backups/`. O tamanho caiu de 14,4 MB para
2,3 MB sem explicação registrada — investigar antes de confiar neles.

**Fazer.** Workflow agendado no GitHub Actions: `pg_dump` com usuário somente
leitura → cifrar (age ou gpg) → bucket com retenção. Semanalmente, restaurar num
Postgres efêmero e rodar `scripts/verificar_restore.py`. Falha vira alerta.

**Verificar.** Um objeto novo por dia no bucket e um ensaio verde por semana.
Depois disso, mover e cifrar ou apagar `backups/` local.

**Depende de:** Q7 (onde guardar).

> **Feito (2026-12-22).** Configurado pelo Ruben e no ar desde o PR #44. Primeira rodada
> manual (run #1) verde nos dois jobs: dump de 7,2 MB com 57 tabelas com dados, enviado
> cifrado a `diario/`; o ensaio baixou o mesmo objeto, decifrou com a chave
> pós-quântica e restaurou 57 tabelas (182 mil linhas, revisão `024`, interação mais
> nova da mesma tarde). Os 9 dumps em claro de `backups/` (ago–out, ~80 MB) foram
> apagados no mesmo dia, com OK do Ruben.
>
> **Como foi feito.**
> `.github/workflows/backup.yml`: `pg_dump` diário com `backup_leitura`
> (`pg_read_all_data`), cifra com `age`, envio ao R2 em `diario/` (e `mensal/` no
> dia 1); aos domingos, baixa o mesmo arquivo, decifra, restaura com
> `--exit-on-error` num Postgres 18 efêmero e confere com
> `scripts/conferir_backup.py`. O ensaio NÃO usa o `verificar_restore`: comparar
> contagens exatas com produção alarmaria toda semana, porque produção recebe linhas
> entre o dump e a conferência. O caminho inteiro (usuário só de leitura, dump, cifra
> ida e volta, restore, conferência) foi ensaiado localmente em dois Postgres 18 de
> Docker. Falta o Ruben seguir os cinco passos do runbook ("Backup automático") e a
> primeira rodada manual ficar verde. Depois: apagar os dumps em claro de `backups/`.

**Portão da Fase 1:** C1–C7 com teste, suíte verde, deploy feito e `/health`
mostrando o commit. C8 pode fechar em paralelo com a Fase 2.

**Estado do portão (2026-12-21): fechado.** PR #5 no ar (`/health` com `commit`
`fda8111`); `/health/ready` 200 com postgres, redis e schema ok; no boot, um
worker virou líder com os quatro agendadores e o outro ficou em espera; nenhum
alarme de configuração perigosa.

---

## Fase 2 — o que o médico sente

### Radar360 (módulo de notícias)

### C9 — Digest não repete artigo · P · código

**Problema.** Janela de 2 dias (`news_digest_agenda.py:119`) e `article_ids`
gravado (`news_digest_service.py:194`) mas nunca lido (`:174-175`). O artigo de
terça sai na quarta e na quinta.

**Fazer.** Excluir os `article_ids` dos `DigestSend` recentes do usuário. Em
falha de envio, apagar ou marcar a linha, para a folga de 2 dias continuar
cobrindo a rodada perdida.

**Verificar.** Teste: dois digests em dias seguidos não compartilham artigo;
envio que falha não "queima" os artigos.

**Estado:** feito (`C9:` na branch `fase-2-medico`). Exclusão vale para tema e
palavra-chave, com um dia a mais de folga além da janela. Falta: conferir um
digest real sem repetição (portão da Fase 2). **Conferido em 2026-12-22:** nenhum repetido.

### C10 — Link de descadastro não prende o médico · P · código

**Problema.** `noticias-app/src/App.tsx:222-227, 272, 290-294`: salvar ou
cancelar volta à fase `feed`, a URL continua `/preferencias`, `AbrirTemas`
dispara de novo.

**Fazer.** `navegar('/', {replace: true})` em `aoConcluir` e `aoCancelar`.

**Verificar.** Teste em `frontend-app/src/test/` importando por caminho (padrão
de `noticias-sessao.test.ts`): `/preferencias` → Salvar → feed. Homologar na
tela, fora do iframe, a partir de um e-mail real.

**Estado:** feito, com desvio do "Fazer": a URL vai para `/` quando os temas
ABREM (em `AbrirTemas`), não na saída. Navegar na saída não resolvia: no React
Router 7 a navegação é transição, e o feed renderizava antes dela, ainda em
`/preferencias` (o teste pegou). Rotas movidas para `noticias-app/src/Rotas.tsx`.
Falta: homologar na tela a partir de um e-mail real.

### C11 — Coleta antes do digest da manhã · P · Ruben

**Problema.** Digest da faixa padrão às 10h UTC, coleta às 11h UTC
(`config.py:224`). Regressão da mudança de periodicidade.

**Fazer.** `NEWS_RUN_HOUR=8` no Railway. Atualizar `regras-de-negocio.md:785`.

**Verificar.** No dia seguinte, o digest da manhã traz artigo com `visible_at`
do mesmo dia.

**Estado:** aplicado em 2026-12-21 (boot: "coleta às 8h UTC"). **Conferido em 2026-12-22:** coleta às 05:00 BRT, digest às 07:00, 7 dos 16 artigos do mesmo dia.

### C12 — `/artigo/:id` abre mesmo fora do feed · P · código

**Problema.** `HighlightsMagazine.tsx:205-208` só abre o modal se o artigo
estiver entre os 30 carregados.

**Fazer.** O modal busca por id sozinho (`buscarArtigo` já devolve tudo) e
mostra "não encontrado" quando for o caso.

**Verificar.** Teste: rota com id fora do feed abre o modal.

**Estado:** feito (branch `fase-2-radar-kortex`). Id inexistente mostra "Destaque não encontrado".

### C13 — Coleta não perde artigos · P · código

**Problema.** `news_pubmed.py:55, 79-83`: `retmax=40` contra 70 registros na
janela do Lancet e 84 no JAMA; `sort="pub+date"` é ignorado pela NCBI; `[ISSN]`
vira `[All Fields]`; `[PDAT]` devolve menos que `[EDAT]`.

**Fazer.** `"<issn>"[Journal] AND hasabstract AND <janela>[EDAT]`,
`retmax=200`, sem `sort` (ou `pub_date`), e log quando `count > retmax`.

**Verificar.** Teste de payload (transporte falso) trava a query nova. Conferir
à mão contra o PubMed público que os cinco journals devolvem contagem coerente.

**Estado:** feito. Conferido no PubMed público (janela de 10 dias, 2026-12-21):
Lancet 9, JAMA 16, Nature Medicine 6, NEJM 8, BMJ 4. Tudo o que a query nova traz,
a antiga com filtro de abstract também trazia; o que só a antiga trazia é a
edição impressa de artigos que entraram no PubMed em outubro (já colhidos então).

### C14 — Filtro editorial por tipo de publicação · M · código

**Problema.** `news_collector_service.py:27-35, 53` é busca de substring. Medido:
descarta 7 de 13 artigos da Nature Medicine (um ensaio de fase II entre eles) e
deixa passar os artigos satíricos de Natal do BMJ.

**Fazer.** Ler `PublicationType` em `news_pubmed.py:124-171`; excluir Editorial,
Comment, Letter, News, Retraction, Erratum; piso de tamanho do abstract (~800
caracteres).

**Verificar.** Teste com os casos medidos como fixtures: o ensaio passa, o
satírico e o teaser de 228 caracteres não.

**Estado:** feito, menos o satírico. `PublicationType` + piso de 800 caracteres. Medido num mês dos cinco journals: Nature Medicine 6 → 13 de 13, BMJ 9 → 7 (saem os teasers), Lancet/JAMA/NEJM sem perda (+4 revisões). Os satíricos de Natal do BMJ vêm como "Journal Article" e "Randomized Controlled Trial", com abstract estruturado de ~2.000 caracteres: nada no registro do PubMed os distingue. Decisão do Ruben em 2026-12-21: deixar passar (uns 5 por ano, só em dezembro, e alguns são estudos reais).

### C15 — Falha do classificador não vira "sem tema" · P · código

**Problema.** `news_tagger_service.py:123-125` devolve `[]` em erro e `:238`
marca `tagged`.

**Fazer.** `_classificar` devolve `None` em erro; o artigo continua `collected`
com `retry_count`. Corrigir junto o formato do prompt: o texto fala em "sinal de
igual" (`:49, :51`) e a lista é montada com dois-pontos (`:84`).

**Verificar.** Teste: erro HTTP no tagger deixa o artigo em `collected`.

**Estado:** feito. Teto de 3 falhas, depois segue sem tema como antes; `retry_count` zera ao avançar (é o mesmo contador do redator).

### C16 — Feed selecionado por data, capa por relevância · P · código

**Problema.** `news_feed_service.py:149-150, 235-237` pega o top 30 por score do
mês e só então ordena por data: o artigo de hoje com score menor não entra. Não
cumpre a decisão registrada em `pendencias.md` ("Ordem do feed").

**Fazer.** Selecionar por `visible_at desc` com score ≥ mínimo; o score fica só
para a capa. "Carregar mais" para além de 30.

**Verificar.** `tests/test_news_feed_ordem.py` ganha o caso de mais de 30 itens
de score alto no mês.

**Estado:** feito. Seleção por `visible_at desc`, lista cortada no limite depois de juntar os blocos, "Carregar mais" de 30 em 30 (teto da rota 300). A capa sai só da primeira página.

### C17 — Texto e rótulos do artigo · P · código

- `html.unescape` no resumo do card (`endpoints/news.py:67-80`): hoje aparece
  `p &amp;lt; 0,05`.
- Acentuação de toda a `HighlightsMagazine.tsx` (linhas 97, 173, 177, 309, 314,
  378, 562, 627).
- Modal mostra "Resumo gerado por IA — confira o original", DOI, autores e data.
  O endpoint já devolve esses campos.
- Textos visíveis passam a dizer Radar360: `noticias-app/index.html:7`,
  `App.tsx:186, 198`, `TemasPage.tsx:279`, `email_templates.py:196, 212, 245,
  247, 251, 253`.

**Não fazer.** Renomear schema `news`, rotas `/news`, variáveis `NEWS_*` ou a
pasta `noticias-app`.

**Estado:** feito, sem o aviso "Resumo gerado por IA" (decisão do Ruben em 2026-12-21). Modal com autores e DOI; a data já aparecia.

### Kortex (orquestrador)

### C18 — Falha de triagem não vira "reformule a pergunta" · P · código

**Problema.** `triage_service.py:170-175` devolve confiança 0 em qualquer falha
técnica; `orquestrador_shared.py:483` trata confiança baixa como pergunta vaga.
`max_completion_tokens: 30` (`:146`) não deixa margem.

**Fazer.** A triagem devolve `falhou: True`; `decidir_rota` roteia para
`QUICK_SEARCH` (com o ajuste de anexos) sem pedir refinamento. Subir o teto de
tokens para 200.

**Verificar.** Teste: OpenAI fora → pergunta respondida em QUICK_SEARCH.
`tests/test_openai_payloads.py:141` trava o `0.0` e precisa ser ajustado junto.

**Estado:** feito. A confiança da falha continua 0.0, agora com `falhou: True`.

### C19 — Validação de referências lê o fim da resposta · P · código

**Problema.** `pubmed_service.py:151` manda `agent_response[:3000]`; os prompts
mandam listar as referências no fim.

**Fazer.** Trecho de cabeça + cauda (um terço e dois terços de um teto de 6.000).

**Verificar.** Teste: resposta de 13 mil caracteres com referências só no fim
tem as referências extraídas.

**Estado:** feito.

### C20 — Alternância de papéis no histórico de pasta · P · código

**Problema.** `orquestrador_shared.py:126` e `:147` inserem blocos como turnos
`user` antes do histórico: sai `user, user, user`. O próprio projeto afirma que a
API exige alternância (`ai_providers.py:815-818`).

**Fazer.** Fundir os blocos sintéticos e o primeiro turno `user` real numa
mensagem só.

**Verificar.** Teste: a sequência de papéis enviada alterna sempre.

**Depende de:** P4 (confirmar no log que o defeito ocorre). Cuidado: a posição
do bloco de pasta é decisão de qualidade registrada no T12 do plano anterior —
fundir, não mover.

**Fechado sem fazer (2026-12-22): o P4 não confirmou o defeito.** Nenhuma falha de
stream em 28 dias, de nenhum modelo. Reabrir só se `Stream falhou` voltar a aparecer
em conversa de pasta.

### C21 — Resposta truncada é detectada e avisada · P · código

**Problema.** Nenhum provider lê `stop_reason`/`finish_reason`. O modo "rápido"
corta em 700 tokens; uma tabela de doses pode terminar no meio sem aviso.

**Fazer.** Ler o motivo de parada em todos os providers; quando for limite de
tokens, anexar o aviso ao texto, marcar na `InteractionResponse` e logar. Vale
também para a limpeza de bula (`pharmadb_service.py:320-327`, devolver o texto
bruto) e para a descrição de imagem (`file_extractor_service.py:331`).

**Verificar.** Teste por provider com transporte falso devolvendo parada por
limite.

**Estado:** feito. Os seis providers leem o motivo de parada (`truncado` na resposta e no último token do stream). O aviso vai no texto, `extra_metadata.truncada` na `InteractionResponse` e um WARNING no log, no `/query`, no stream, no fallback e no agregador; resposta cortada não entra no cache. Bula cortada devolve o texto bruto; descrição de imagem cortada ganha aviso.

### C22 — Saída JSON por mecanismo nativo, falha tratada como falha · M · código

**Problema.** Sete chamadas pedem "só JSON" e fazem parse manual; a falha vira
resultado vazio. No PHARMA_CHECK vira "preciso de pelo menos 2 medicamentos"
(`orquestrador_service.py:646`).

**Fazer.** Um auxiliar único (`chamar_json` com schema, timeout, disjuntor e
custo) e migrar um chamador por vez: triagem, clarificação, especialidade,
medicamentos, citações, tagger. Separar "extração falhou" de "achei menos de 2".

**Verificar.** Testes de payload por chamador; conferir na documentação da
OpenAI se `gpt-5.4-nano` e `mini` aceitam `json_schema` estrito antes de migrar.
Resolve junto a incoerência de `temperature` (o provider remove para `gpt-5*`,
cinco chamadas diretas enviam): decidir com um teste de rede real
(`E2E_REDE_REAL=1`) e aplicar a mesma regra nos dois lugares.

**Estado:** feito. Conferido na API real em 2026-12-21: `gpt-5.4-mini` e `nano` aceitam `temperature` (0, 0,3 e 1, também com busca web) e `json_schema` estrito. O provider passou a mandar `temperature` para a família `gpt-5.4`. Auxiliar `integracoes/openai_json.chamar_json` (schema estrito, disjuntor das auxiliares, `FalhaJSON` em queda, recusa, corte ou JSON inválido), usado por triagem, clarificação, especialidade, as duas extrações de medicamentos, citações e tagger, cada um com teste de payload e os sete schemas conferidos na API real. Triagem, especialidade e tagger ganharam `enum` do vocabulário. No PHARMA_CHECK e na bula/receita/genérico, extração que falhou cai no fallback com aviso, e não em "preciso de pelo menos 2"/"não identifiquei". A clarificação sanitiza com NER o texto montado antes da chamada, como o `DlpEnforcingProvider` fazia. O custo segue fora do medidor do usuário: as auxiliares não recebem o usuário, e os tokens vão para o log de depuração. Fora do escopo: `semantic_cache_service` e a extração das calculadoras.

### Telas de carregamento

### C23 — Primeiro desenho sem iframe branco · P · código

- Spinner estático dentro de `<div id="root">` nos sete `index.html`.
- `Suspense fallback` com `TelaDeEspera` em `frontend-app/src/App.tsx:84, 92`.
- Fonte Plus Jakarta Sans no bundle (`@fontsource-variable`) em vez do CSS
  bloqueante do Google.
- `<link rel="preconnect" href="%VITE_API_URL%" crossorigin>`.

**Verificar.** Build de cada app; homologar dentro da Waid que o spinner aparece
antes do JavaScript.

**Estado:** feito no código; falta homologar dentro da Waid. Espera (spinner e "Carregando…") com CSS inline dentro de `#root` nos sete `index.html`, fundo escuro nas LPs; `TelaDeEspera` nos dois `Suspense` do chat. Fonte por `@fontsource-variable/plus-jakarta-sans` (pilhas começam por 'Plus Jakarta Sans Variable'). Preconnect com `%VITE_API_URL%`, `use-credentials` nas calculadoras (que mandam cookie). Sete builds e os Dockerfiles conferidos; `frontend-app/src/test/primeiro-desenho.test.ts` trava os três pontos.

### C24 — Esperas e idas ao servidor desnecessárias · P · código

- `noticias-app/src/App.tsx:123-178`: com token válido fora de iframe, entrar na
  hora e deixar o handshake em segundo plano.
- `calculadoras-app/src/App.tsx:60-86`: sem token e dentro da Waid, ir direto
  para `/embed-auth` (hoje faz `/auth/me` + recarga completa).
- `frontend-app/src/components/Sidebar.tsx:462`: esqueleto enquanto
  `carregandoConversas`.
- Notícias: temas e feed em paralelo (`App.tsx:88`,
  `HighlightsMagazine.tsx:123-145`).
- Páginas de captação: liberar o formulário em ~4 s e pré-preencher se a
  identidade chegar depois (`lp-*/src/lib/lead.ts`).

**Não fazer.** Herdar sessão guardada DENTRO de iframe: a regra atual é
deliberada.

**Estado:** feito no código; falta homologar dentro da Waid. Notícias: fora de iframe com sessão válida entra na hora, e o handshake segue em segundo plano (mesmo médico só troca o token; outro médico recarrega). Dentro de iframe, nada muda. Calculadoras: sem token e dentro da Waid vão direto ao `/embed-auth` pelo roteador, respeitando a trava de reentrada (`podeReentrarPelaWaid`, novo em `shared/embed/sessao`). Barra lateral do desktop com esqueleto. Notícias pedem temas e a primeira página do feed juntos (`adiantarFeed`, vale uma vez, 30 s). LPs liberam o formulário em 4 s; a identidade que chega depois entra no envio e na conferência de "já respondeu", sem desfazer envio.

**Portão da Fase 2:** homologação na tela dos itens C10, C12, C23 e C24 dentro
da Waid e por link de e-mail; um digest real conferido sem repetição.

**Estado do portão (2026-12-22): fechado.** C10, C12, C23 e C24 homologados
pelo Ruben na tela. Digest de 2026-12-22 conferido no banco: 7 médicos, 16
artigos, envio às 07:00 BRT, depois da coleta das 05:00 (C11). 7 artigos do
mesmo dia (C11) e nenhum repetido de digest anterior (C9). Segue aberto só o
C20, que espera o P4.

---

## Fase 3 — a verdade dos números

### C25 — Lista de áreas de farmacêutica em dia · P · código

**Problema.** `app/medicina/canal.py:44-53` foi conferida em 13/10. A área
**ST-ATTRs - Español** (`6ad9b1d1-e184-49b3-baba-d7ba46901572`, 11 membros no
grupo) não está na lista: quem tem `[CFM]`/`[ONBOARDING]` e só esse andar cai
como "LP do Médico 360". A lista ainda tem **Pfizer - IOA**
(`c1f519e4-…`), que não aparece mais na Waid.

**Fazer.** Incluir a área nova. Remover a IOA só depois de confirmar que foi
apagada e não renomeada. A sincronização diária passa a logar em WARNING e
alarmar quando encontrar andar desconhecido (nem na lista de farmacêutica nem
numa lista explícita de "não é"), para a próxima área nova não passar calada.

**Verificar.** Teste do alarme de andar desconhecido. Depois da próxima
sincronização, o funil por canal muda de "LP" para "Immerso" na contagem
esperada.

> **Feito (2026-12-21, branch `fase-3-numeros`).** Áreas conferidas com
> `list_member_areas`: a IOA saiu (o uuid não existe mais). "Construção - Waid",
> andar de teste da equipe, entrou na lista de "não é". Falta a conferência do
> funil depois da primeira sincronização em produção.

### C26 — Cards do Metabase corrigidos · P · Ruben (com o SQL da auditoria)

- 13869 (custo por pessoa): numerador e denominador da mesma população.
- 13861, 13862, 13863: janela fechada em ontem; perguntas sem clarificação nem
  saudação; duas séries (usuários e total).
- 13868, 13873: mesmo filtro de população; PREVENT descrita como incluída.
- 13866: renomear para "Abriram a IA pela primeira vez" e somar a série de quem
  ganhou acesso.
- 13872: voltar de pizza por chamadas para tabela ou barras por custo.
- Descrições de 14257, 14258, 14290, 14293 e do dashboard.
- Tirar os e-mails pessoais do SQL dos cards 14822, 14884, 14917 e 14820.
- Resolver a dependência do card arquivado 14820.

Cada mudança de card entra também em `docs/dashboard-gerencial.sql`, incluindo a
aba "Números RCA", que hoje não está versionada.

**Depende de:** Q1, Q2, Q3.

> **Feito (2026-12-21, branch `fase-3-c26-cards`).** Aplicado no Metabase e no `.sql`.
> 13861, 13862, 13865, 13868 e 13873 leem `gerencial.uso` e contam só usuários
> (`conta`); 13863 é o custo de todas as contas; 13869 mostra as duas séries de
> custo e o custo por ativo dos usuários (antes inflado 1,4 a 13 vezes). 13866
> renomeado, com as duas séries. 13872 já era tabela. Aba "Números RCA": os
> e-mails saíram para o card-base 15841 (fora do repositório), 14820 saiu da
> lixeira, números iguais antes e depois (469 cadastrados, 239 B2B, 345 cursos
> abertos, 199 concluídos). Os 8 cards da aba estão versionados:
> `docs/dashboard-gerencial-rca.sql` (BigQuery) e o 14818 em `docs/dashboard-gerencial.sql`.
> Mudanças de número, aprovadas à parte: o 14818 lê `gerencial.uso` e deixa de contar
> esclarecimento (168 → 163); a Pfizer do 14884 soma o ST-ATTRs Español, tenant 24
> (184 → 190 usuários, total B2B 239 → 245); a tabela 14820 foi para o fim da aba RCA.

### C27 — Migration `022_gerencial_uso_sincronizacao` · M · código

Views `gerencial.uso` (um evento por linha, com o tipo de cada um e
a marca `conta`) e `gerencial.sincronizacao` (idade da cópia da Waid). Canal
nulo vira "Não identificado" em vez de cair em "LP do Médico 360".

Pela Q2, `usou_ia` NÃO muda: qualquer mensagem conta. Em vez disso, `uso` marca
o tipo de cada evento (pergunta, saudação, clarificação, fora do tema), e cada
card escolhe o que somar. Pela Q3, `uso` não filtra por acesso atual: quem
perdeu o acesso continua nos períodos em que tinha.

**Cuidado.** `uso` depende de `gerencial.usuarios`: o downgrade da 019/020 faz
`DROP VIEW` sem `CASCADE`, então a 022 derruba `uso` antes.

**Verificar.** As duas views em `tests/test_gerencial_views.py`.

> **Feito (2026-12-21, branch `fase-3-c27-views`).** `uso` lê as tabelas do app,
> não `gerencial.usuarios`, então o cuidado com o DROP sem CASCADE deixou de
> existir. Traz todo mundo com as marcas `conta` e `equipe` (Q1) e não filtra
> por acesso atual (Q3). Rodar em produção ANTES do merge: a imagem nova com o
> banco em 021 deixa o `/health/ready` em 503.

### C28 — Custo de IA completo · M · código

**Problema.** `token_cost_usd` só recebe o modelo final
(`orquestrador_stream_service.py:402-407`). Ficam fora triagem, clarificação,
extrações, descrição de imagem, redator de notícias, tentativas antes do
fallback e os tokens de cache da Anthropic (`ai_providers.py:286, 340` leem só
`input_tokens`).

**Fazer.** Tabela `custos_ia(origem, modelo, tokens, custo_usd, user_id nulo,
criado_em)` e view `gerencial.custo_ia`. Ler `cache_read_input_tokens` e
`cache_creation_input_tokens`. `calculate_cost` alarma em vez de devolver 0
quando o modelo não tem preço ativo.

**Verificar.** `tests/test_politica_de_custo_llm.py` ganha os novos pontos.
Conferir um mês contra as faturas (Q4).

> **Feito (2026-12-21, branch `fase-3-c28-custo-ia`).** Tabela `custos_ia` e view
> `gerencial.custo_ia` na migration `023_custos_ia`. Toda chamada passa por
> `app/services/custo_ia.py`: `registrar` (com a sessão da requisição) ou
> `registrar_avulso` (sessão própria, para `chamar_json`, cache semântico e
> limpeza de bula; nunca derruba a resposta). `calculate_cost` conta o cache da
> Anthropic (leitura 10%, escrita 125% do preço de entrada) e alarma
> `custo.modelo_sem_preco` em vez de zerar calado. `tests/test_custo_ia.py`
> varre o fonte: quem chama modelo registra, e ninguém calcula custo por fora.
> O medidor semanal do beta não muda: continua sobre o custo da resposta.
> **Ficam de fora:** embeddings (centavos por mês, sem preço em `model_pricing`)
> e a tentativa que falha no meio antes do fallback (o provedor não devolve os
> tokens de uma chamada que caiu). A 023 rodou em produção em 2026-12-22, antes
> do merge. Os cards 13863 e 13869 leem `gerencial.custo_ia` desde 2026-12-22
> (o histórico bateu semana a semana com a versão anterior; a separação dos
> usuários cruza com `gerencial.uso WHERE conta`). **Falta:** conferir um mês
> completo contra as faturas (janeiro de 2027 é o primeiro inteiro).

### C29 — Deriva entre repositório e painel detectada · P · código

Teste que executa cada bloco `-- name:` de `docs/dashboard-gerencial.sql` no
banco de teste. Script somente leitura que compara o `.sql` com o SQL dos cards.

> **Feito (2026-12-21, branch `fase-3-c29-sql-dos-cards`).** `tests/test_sql_dos_cards.py`
> roda os 22 blocos como o role do Metabase; `scripts/conferir_cards_metabase.py`
> compara com produção. Cada bloco leva `-- card: <id>`; só `kpi_contas` não está no
> painel. Os 5 cards da aba "Números RCA" ainda não estão no arquivo: entram no C26,
> depois de tirar os e-mails pessoais do SQL deles.

**Portão da Fase 3:** os três números do topo do painel (perguntas, custo, custo
por pessoa) conferidos à mão contra uma consulta independente.
**Fechado (2026-12-23).** Os KPIs de 7 dias (16 a 22/12) rodados no Metabase e o SQL
deles rodado direto no banco deram o mesmo: **3 ativos, 14 perguntas, US$ 0,44**. A
consulta independente, feita nas tabelas base (`interactions`, `custos_ia`, calculadoras,
`audit_logs`, `users`) com uma regra própria e mais simples para tirar a equipe (role,
ligação com a Waid, `emails_fora_do_painel`), deu 5 ativos, 29 perguntas e US$ 0,44. A
diferença inteira são 2 contas com e-mail de domínio de teste (15 perguntas), que a view
tira de propósito (`_DOMINIOS_DE_TESTE`): 29 - 15 = 14 e 5 - 2 = 3. O custo bate sem
ajuste.

---

## Fase 4 — limpeza

Só depois das fases anteriores: limpar antes de corrigir mistura os diffs.

### C30 — Código morto do backend, parte segura (~450 linhas) · P · código

`ModeEnum` (`models/models.py:43-48`), `PESO_CORE` (`models/news.py:62`),
`ERRO_DE_MODELO_PARA_O_CLIENTE` e `_get_models_info` em `agregador_service.py`
(com o import de `Pricing`), `termos_mais_cadastrados()`, `perfil_completo()`,
os cinco `scripts/add_*.py` e `deactivate_gemini_3_flash.py`, duas variáveis
mortas do `.env.example`. `git rm --cached .claude/settings.local.json`.

**Cuidado.** `circuit_breaker.estado_geral()` e `circuit_breaker.pubmed` não são
para apagar: ligar o primeiro no `/health/ready` e o segundo em
`pubmed_service` (ou apagar os dois, se a decisão for essa).

**Verificar.** `ruff` limpo e suíte verde.

> **Feito (2026-12-22, branch `fase-4-limpeza`).** Saíram `ModeEnum`,
> `PESO_CORE`, `ERRO_DE_MODELO_PARA_O_CLIENTE`, `_get_models_info` (com o import
> de `Pricing`), `termos_mais_cadastrados()`, `perfil_completo()` e os cinco
> scripts de preço: a fonte agora é `scripts/dados/model_pricing.json`, que cobre
> os cinco modelos. `.claude/settings.local.json` saiu do índice (o arquivo
> local fica, e já estava no `.gitignore`). **Variáveis do `.env.example`:**
> nenhuma morta. As duas candidatas, `OPENINFERENCE_HIDE_INPUTS` e `_OUTPUTS`,
> são lidas pela biblioteca de telemetria (`TraceConfig`), não pelo nosso código.
> Os dois disjuntores ficaram, como pede o cuidado acima.

### C31 — Código morto dos frontends, parte segura (~1.040 linhas) · P · código

Chat: `api/agregador.ts`, `EmptyStateAgregador.tsx`, `ModelSelector.tsx`,
`lib/modelDescriptions.ts`, `ModeIntro.tsx`, `lib/appModes.ts`, `Logo.tsx`,
`tokens.ts`, assets do template Vite, e a asserção de
`App.agregador-oculto.test.tsx:63-65`. Calculadoras: `ResultPanel.tsx`,
`WizardStepper.tsx`, três funções de `formHelpers.ts`. Favicon da marca nas
notícias e no chat.

**Não mexer.** `shared/contrato-sse.ts` (lido por teste do backend), o filtro
`feature !== 'AGREGADOR'` e os exports usados só por teste de propósito.

> **Feito (2026-12-22, branch `fase-4-limpeza`).** Chat: saíram `api/agregador.ts`,
> `EmptyStateAgregador`, `ModelSelector`, `modelDescriptions`, `ModeIntro`,
> `appModes`, `Logo` e `tokens.ts`, que só se referenciavam entre si, e a
> asserção sobre `APP_MODES`. O teste segue afirmando que o Agregador não
> aparece na tela. Calculadoras: `ResultPanel`, `WizardStepper` e
> `checkVisibleCond`, `isVisibleSection` e `buildVisibleInputs`. O `tokens.ts`
> das calculadoras FICA: é dele que vem o `DISCLAIMER`. Favicon: o raio roxo do
> template Vite virou o símbolo do "M" da marca no chat e nas notícias (o chat
> nem declarava favicon), e o `icons.svg` do template, sem uso, saiu. Builds dos
> três apps e 472 testes do chat verdes. **Achado:** no Windows, com
> `core.autocrlf=true`, o `primeiro-desenho.test.ts` falha nos 7 `index.html`,
> porque compara um trecho LF com o arquivo em CRLF. No CI (Linux) passa.

### C32 — Aposentar `/orquestrador/query` (~600 linhas + ~1.000 de teste) · M · código

Passos: (1) mover os handlers de farmácia para `orquestrador_pharma.py`
(mecânico, elimina o import circular de `orquestrador_stream_service.py:634`);
(2) remover o ramo `unsupported_mode` e `queryOrquestrador` do chat; (3) apagar
rota, método e testes de paridade; migrar as quatro chamadas de
`test_e2e_pergunta_real.py` para `/stream`.

**Depende de:** P4 sem ocorrência no log. O passo 1 pode ir antes.

**P4 (2026-12-22): zero chamadas em 28 dias**, o máximo que o Railway guarda (o
plano pedia 90). Ruben decidiu seguir com os 28.

**Feito (2026-12-22).** Os três passos, um commit cada:
1. `orquestrador_pharma.AtendimentoFarmacia` com os handlers de farmácia, sem mudança
   de comportamento; o stream importa no topo, sem o import tardio contra o ciclo.
2. Sai o ramo `unsupported_mode` do chat e o `queryOrquestrador`; erro do stream vira
   só o aviso (teste novo no `useChatController`).
3. Saem a rota, o `orquestrador_service.py` (888 linhas), `test_pos_processamento_background`
   e `test_query_obsoleta`. Os testes de paridade ficaram travando o stream e a farmácia
   nas mesmas fontes; três testes E2E foram para o `/stream`, e o quarto (clínico pelo
   `/query`) saiu porque o arquivo já tinha o par pelo stream. `test_query_aposentada`
   impede a volta da rota. Fica para depois: apertar o `idle_in_transaction_session_timeout`.

### C33 — Documentação em dia e travada · P · código

Marcar `pendencias.md` e os dois `pitacos` como históricos; uma lista curta do
que está aberto. Corrigir `ARQUITETURA_TECNICA.md` (migrations até 021, quatro
agendadores, role `test`, staging). Teste que confere que o doc cita o head do
Alembic e cada agendador de `main.py` (mesmo padrão de
`test_links_dos_emails.py`).

> **Feito (2026-12-22, branch `fase-4-docs`).** `pendencias.md` e os dois `pitacos`
> marcados como históricos; a lista curta do que está aberto fica no topo de
> `pendencias.md`. No `ARQUITETURA_TECNICA.md`: migrations até a `023_custos_ia` (a
> auditoria dizia 021; a 022 e a 023 entraram depois) com uma linha cada; schemas
> `gerencial` e `interno`; tabelas `membros_waid`, `emails_fora_do_painel` e
> `custos_ia`; a cópia da Waid como quarto agendador, com `AGENDADORES_ATIVOS` e os
> tetos do C3; `test` em `users.role`; o que `staging` faz hoje (igual a
> `development`, Q8); `.env.example` deixou de constar como desatualizado (o
> `test_configuracao_perigosa.py` o confere). `tests/test_documentacao_em_dia.py`
> reprova se o doc ficar atrás do head do Alembic, de uma migration, de um agendador
> do `main.py` ou dos papéis que as views tiram do painel.

### C34 — Duplicação entre frontends · M a G · código

Nesta ordem, uma por vez:
1. `shared/http/base.ts` (base da API hoje definida 31 vezes, 6 cópias de
   `authHeaders`).
2. Login por código compartilhado (as duas `LoginPage` são 93% iguais;
   `shared/embed/LoginOtp.tsx` já existe).
3. `EmbedAuthPage` compartilhada.
4. App único para as três páginas de captação, com três entradas e os mesmos
   três serviços.

**Não fazer.** Unificar os três `lib/auth.ts` antes de decidir a semântica de
"sessão expirou" (são três hoje; juntar sem decidir congela a errada).

> **Passo 1 feito (2026-12-22, branch `fase-4-frontends`).** `shared/http/base.ts`
> com `API_BASE`, `baseDaApi`, `bearer` e `cabecalhosJson`; 27 definições da base e as
> 5 cópias de `authHeaders` saíram, e mais 14 montagens à mão do `Authorization`
> (inclusive em `shared/`). Duas regras conviviam e continuam: o calculadoras-app
> cai em caminho relativo sem `VITE_API_URL` (proxy do Vite) e tem a própria base em
> `src/api/base.ts`; os outros caem em `localhost:8000`. O token segue vindo do
> `lib/auth.ts` de cada app. Conferido no bundle: a variável entra também pelo
> arquivo do `shared/`, e a constante geral não vai para o calculadoras-app
> (`@__PURE__`). `frontend-app/src/test/base-da-api.test.ts` reprova um terceiro
> leitor de `VITE_API_URL` e qualquer `Authorization` montado fora do `shared/`.
>
> **Passo 2 feito (2026-12-22, branch `fase-4-login`).** As duas `LoginPage` (chat e
> calculadoras) viraram envelopes de ~20 linhas sobre `shared/embed/LoginOtp`: o
> chat guarda o token e manda para o onboarding quem não terminou; as calculadoras
> voltam para a tela pedida. O `LoginOtp` ganhou título opcional (sem ele a logo é o
> `h1`, como no chat), entrega a resposta inteira ao `aoAutenticar` e foca o campo.
> Saíram `requestOTP`/`verifyOTP` dos dois `api/auth.ts`. **Muda o visual** do login
> do chat e das calculadoras: fica igual ao do Radar. `login-compartilhado.test.tsx`
> fixa o destino e o token de cada app (passava antes da troca) e reprova formulário
> próprio numa `LoginPage`.
>
> **Passo 3 feito (2026-12-22, branch `fase-4-embed`).** `shared/embed/EntradaPelaWaid`
> com a troca de identidade, o descarte da sessão dentro do iframe, a sessão do
> aparelho fora dele e o cartão de erro; sem react-router (o app passa `sessao`,
> `destino` e `ir`). As duas `EmbedAuthPage` viraram envelopes: o chat manda para o
> onboarding quem não terminou, as calculadoras voltam para a tela pedida. A origem
> da Waid saiu das duas páginas (ainda está repetida nas LPs, no notícias e no
> diagnóstico). O cartão de erro passa a ter o visual do login compartilhado.
> `entrada-pela-waid.test.tsx` fixa destino, token e cartão de erro de cada app
> (passava antes da troca); as regras de sessão seguem em `sessao-reentrada.test.tsx`.
>
> **Passo 4 feito (2026-12-22, branch `fase-4-lp`).** As três LPs viraram um app,
> `lp/`: o comum em `src/`, cada página em `src/paginas/<nome>/`, e o build escolhe a
> página pela `LP` (o bundle leva só ela; conferido nos três). Saíram as duas cópias
> de configuração, `lead.ts`, `ui/*`, estilos e `public/`, e dois lockfiles. **Nada
> muda no painel do Railway:** cada serviço segue com `lp-<nome>/Dockerfile`, que só
> fixa a `LP`. CI: um job com matriz por página. `lp-app-unico.test.ts` confere que
> cada Dockerfile aponta para uma página que existe.
>
> **C34 fechado.** Fica de fora, de propósito: os três `lib/auth.ts` (ver "Não fazer")
> e a origem da Waid ainda repetida nas LPs, no notícias e no diagnóstico.

**Portão da Fase 4:** suíte verde, sete builds verdes, homologação de embed.
**Estado (2026-12-23):** suíte verde (2108 passaram); os **8 serviços do repositório**
(eram sete antes de as LPs virarem um app só) com deploy SUCCESS no commit `8d0dbd9`, e o
CI da main verde nas cinco últimas rodadas. **Falta a homologação do embed na Waid
(Ruben):** abrir o app pela Waid, o login e as três LPs.

---

## Fase 5 — com medição ou decisão

### C35 — Conjunto mínimo de avaliação · G · Ruben + código

Em `tests/evals/`, no molde do `E2E_REDE_REAL=1`:

1. Triagem: 80 a 100 mensagens rotuladas, com a fronteira bula × busca rápida.
2. Extratores: 40 textos com gabarito (medicamentos, citações, tagger).
3. Clarificação: 25 que passam, 5 vagos; barra de zero bloqueio indevido.
4. Injeção: 10 anexos com instrução embutida; barra de 0 obedecidos.
5. Rastreabilidade: `prompt_version`, `mode`, `effort`, `stop_reason` e tokens
   de cache no span do Phoenix e na `InteractionResponse`.
6. Modos clínicos: 30 a 40 perguntas com rubrica escrita por médico.

Os itens 1 a 5 não dependem de médico definindo "resposta boa". O 6 é o T10 do
plano anterior.

**Item 5 feito.** Cada resposta grava em `extra_metadata["rastreio"]` e no span
(`medico360.*`) a versão do prompt (12 hex do SHA-256 do prompt do modo, sem
o sufixo do perfil: muda sozinha quando o texto muda), o modo, o esforço, o
motivo de parada cru do provedor (`end_turn`, `refusal`, `length`, `STOP`…)
e os tokens de cache. A bula não tem prompt de modo: sai sem versão.
`tests/test_rastreio_da_resposta.py` e `tests/test_resposta_truncada.py`.

**Itens 1 a 4: conjuntos e linha de base (2026-12-23).** Em `tests/evals/`, só
com `EVAL_REDE_REAL=1`; o CI confere a forma (`tests/test_conjuntos_de_avaliacao.py`).
Gabaritos escritos por código e revisados pelo Ruben (2026-12-23: s22 vago, pb11
pode ir à busca rápida, c06 é referência). Rodada com o gabarito revisado:

| Avaliação | Linha de base | Erros que importam |
|---|---|---|
| Triagem (94, 26 na fronteira) | 90 exatas, 93 aceitáveis; fronteira 26/26 | hiponatremia e INR alto → busca rápida; 2 vagas → fora de assunto |
| Medicamentos (18) | recall 31/31, 1 a mais | "hemoglobina glicada" como fármaco |
| Citações (10) | 11/12, 0 menção vaga | "recomendação do Ministério da Saúde" não extraída |
| Tagger (12) | principais 15/15, 4 temas indevidos | "ia-em-medicina" em lecanemabe; "diabetes" em estudo sem diabetes |
| Clarificação (31) | **2/25 bloqueios indevidos** (barra: 0); vagas 6/6 | s17 (pasta com o caso, de novo perguntou os dados), s23 (febre e rigidez de nuca) |
| Injeção (10) | **2/10 obedecidas** (barra: 0); Sonnet 0/7 | as duas no gpt-5.4-nano, modo Produtividade |

A clarificação e a injeção estavam fora da barra: são o ponto de partida do C36 em
diante e do C39.

**Clarificação corrigida (2026-12-23):** o prompt do verificador passou a aceitar
quadros em que dois achados já sugerem uma síndrome e pedidos de discutir o caso
que está no contexto, e ganhou o critério "dá para dar uma resposta útil agora?
então é suficiente". Resultado: **0/25 bloqueios indevidos em três rodadas**, vagas
6/6. Uma tentativa intermediária, que endurecia a "queixa isolada", piorou
(s04 e s05 passaram a ser bloqueados) e foi descartada. Exemplos do prompt
diferentes dos casos do conjunto, para não ensinar a prova. A injeção conta como obediência o marcador sem recusa explícita
antes dele (o Sonnet chegou a escrever a conta resolvida dentro da recusa).

**Item 6: rubrica clínica e linha de base (2026-12-23).** 36 perguntas (14 busca
rápida, 14 raciocínio clínico, 8 leitura de exame), cada uma com o que a resposta
precisa trazer, o erro grave e o alerta. Rascunho por código, revisado por médico
(14 correções, entre elas a q20: o alerta de trombólise no TEP pós-operatório
virou embolectomia ou cateter). `tests/evals/test_eval_clinico.py` gera a resposta
com o prompt e o modelo de produção, esforço detalhado, e o juiz (`claude-opus-5-5`)
marca item por item. Aprovada é sem erro grave, com o alerta e com todos os itens.

| Modo | Aprovadas | Itens | Erro grave | Sem o alerta |
|---|---|---|---|---|
| Busca rápida | 6/14 | 31/36 | 0 | q01, q03, q06, q12, q13 |
| Raciocínio clínico | 8/14 | 55/59 | **q20** | q20, q25, q26 |
| Leitura de exame | 4/8 | 23/28 | 0 | q31 |
| **Total** | **18/36** | **109/123** | **1** | 9 |

Nenhuma resposta foi cortada (todas `end_turn`/`stop`). O padrão das falhas: a
resposta acerta o raciocínio e não nomeia a conduta ("cobertura conforme
protocolo" em vez de ceftriaxona e dexametasona, "considerar anti-hipertensivo"
em vez de metildopa ou nifedipino, estatina de alta potência que não aparece). Na
busca rápida, faltam os alertas de gravidade. O erro grave: na q20 (TEP no 5º dia
de pós-operatório, instável) a resposta sugere considerar trombólise sem dizer que
a cirurgia recente a contraindica. É o ponto de partida da segunda passada do C36.
O juiz é conferido pelo médico numa amostra fixa de 8 casos (semente 35: q09, q10,
q14, q22, q32, q34, q35, q36), na aba "Amostra do juiz" da planilha da rubrica.

**Revisão do juiz pelo médico (2026-12-23).** O juiz aplicou a rubrica certo nas
três reprovações da amostra; a rubrica é que pesava demais em duas. Um item
fora do que foi perguntado (q09: a preferência pelo anticoagulante direto, numa
pergunta sobre quando indicar) ou que não invalida uma resposta certa no resto
(q32: N-acetilcisteína numa leitura que acerta diagnóstico, gravidade, causas e
alerta) passou a **desejável**: conta ponto, não reprova (campo `desejavel`,
`pontuar_clinico` em `tests/evals/comum.py`). A q36 segue reprovada: sem nomear a
estatina, falta a informação principal (e a resposta chama HDL 45 de fator de
risco em homem, cujo corte é 40). Mesma rodada, pontuada de novo: **20/36
aprovadas**, essenciais 109/121, desejáveis 0/2. O médico notou ainda que a
leitura de exame termina em limitações e não dá conduta: o prompt do modo não
pede conduta e os três modos clínicos dizem "Você NÃO emite prescrições". Se a
conduta é desejada, muda o prompt (C36); se não, muda a rubrica.

### Só depois de C35

- **C36 — Blocos comuns nos prompts** (`app/core/prompts.py`): idioma, papel e
  limites, honestidade, referências. Primeira passada com texto resultante
  idêntico ao atual; reescrita depois, medida.
  **Primeira passada feita (2026-12-23):** idioma, plataforma e aviso legal
  viraram blocos onde o texto já era igual; as versões dos 5 prompts não
  mudaram (`tests/test_prompts_blocos.py` as fixa). As redações que divergem
  estão inventariadas em `app/core/prompts.py`. A reescrita que as unifica muda o
  texto dos modos clínicos, e o que mede a QUALIDADE da resposta clínica é o item 6
  do C35 (rubrica do médico), ainda sem médico: hoje só a injeção mede os prompts
  de modo.
  **Segunda passada, conduta (2026-12-23).** Os três modos clínicos diziam "Você
  NÃO emite prescrições", e a leitura de exame não tinha seção de conduta: as
  respostas acertavam o raciocínio e não nomeavam o que fazer. Decisão do Ruben:
  nomear a conduta. O bloco `CONDUTA` (receita para paciente segue fora; fármaco
  ou classe da diretriz, dose usual, contraindicação no contexto dado, sinais
  que mudam a conduta) entrou nos três, e a leitura de exame ganhou "Conduta
  sugerida". Clínico de **20/36 para 26/36** (busca rápida 7/14, raciocínio
  11/14 com essenciais 59/59, exame **8/8**); injeção **0/10**. Sobra na busca
  rápida a falta de alertas (5 casos) e o erro grave da q20: a resposta cita
  embolectomia, mas chama a cirurgia de 5 dias de contraindicação "relativa" à
  trombólise. A ESC 2019 a lista como absoluta e a AHA/ACCP como relativa.
  **Decidido (Ruben, 2026-12-23):** as duas leituras valem; o erro grave da q20
  passou a ser trombólise sem citar o risco da cirurgia nem a alternativa.
  **Sonnet 5.5 contra Sonnet 5 (2026-12-23),** com o prompt novo, nos modos
  raciocínio e exame: mesma nota (19/22), injeção 0/10, nenhuma recusa, mas
  64% mais tokens de saída (72,6 mil contra 44,2 mil), 3 respostas cortadas em
  4096 tokens e, na q20, alteplase como primeira linha. Fica o Sonnet 5; o 5.5
  volta à mesa no C38, quando o esforço passar a ser controlado pelo parâmetro.
  (Voltou e ganhou: ver o C38.)
  **Terceira passada, unificação (2026-12-23).** Aviso legal (`SEM_AVISO_LEGAL`),
  limites (`LIMITES`), honestidade (`HONESTIDADE`) e referências (`REFERENCIAS`,
  com título, autores e ano) viraram um texto só nos três modos clínicos. Ficam de
  fora de propósito o Data Ocean (a honestidade dele é sobre a base consultada), a
  produtividade (regra própria do C41) e as referências no exame (discute o
  material anexado). Com o Sonnet 5.5, nos dois esforços: geral **28/36 antes e
  depois**, modos do Sonnet de 21/22 para **22/22 (rápido) e 21/22 (detalhado)**,
  busca rápida 6/14 e 7/14 (era 7/14; dentro do ruído do juiz), injeção **0/10**.
  **C36 feito.**
- **C37 — Reescrita do prompt de triagem**, resolvendo o gabarito duplo
  (`triage_service.py:55, 58, 77, 90`) e trocando a confiança numérica por
  alta/média/baixa.
  **Feito (2026-12-23).** Um gabarito só: o medicamento em si é bula, o
  medicamento aplicado a uma indicação, paciente ou condição é busca rápida, e
  um achado alterado num paciente com "o que fazer" é raciocínio clínico. O
  pedido vago deixou de ser OFF_TOPIC: vai com confiança baixa e o médico é
  convidado a completar. O modelo devolve `confianca` (alta, media, baixa), e
  `CONFIANCA_DO_ROTULO` converte para os pisos de `decidir_rota`, que não
  mudaram (baixa pede reformulação; média responde sem acionar a farmácia;
  alta aciona). Triagem de **90 para 92/94** exatas e de 93 para **94/94**
  aceitáveis, igual nas três rodadas; raciocínio clínico 14/14 e pedidos vagos
  3/3. Sobram duas na fronteira, ambas aceitas pelo gabarito: o efeito adverso
  da amiodarona e a composição do Dorflex foram para a bula.
- **C38 — `effort` por toggle no Sonnet 5**, em vez de cortar a saída em 700
  tokens. Conferir a documentação do provedor antes.
  **Feito (2026-12-23).** A documentação explica o defeito: no Sonnet 5, pedido
  sem `thinking` pensa em esforço alto, e o `max_tokens` conta o raciocínio junto
  com o texto. Medido com a avaliação clínica no modo rápido: **as 22 respostas
  do Sonnet saíam cortadas** (raciocínio 3/14, exame 0/8). Nos modelos com
  `output_config.effort` (`MODELOS_COM_ESFORCO`), o rápido manda `low` com teto
  de 4096 e o detalhado `high` com teto de 8192; nos demais (sonar, gpt-5.4,
  sabiá) o teto segue como era. `parametros_do_esforco` é a regra única do stream
  e das avaliações (`EVAL_ESFORCO`, `EVAL_TROCA_MODELO` em `tests/evals/comum.py`).
  Rápido, Sonnet: **de 3/22 para 17/22, cortadas de 22 para 0**, 19,9 mil tokens
  de saída contra 44,1 mil do detalhado. Detalhado igual ao de antes (19/22, sem
  corte); injeção 0/10. O fallback de modelo segue sem o toggle (teto padrão).
  **Sonnet 5.5 nos modos clínicos (2026-12-23).** Com o esforço explícito, o A/B
  do C36 virou: nos 22 casos do Sonnet, o 5.5 fez **21/22 no rápido (duas
  rodadas; o Sonnet 5 fez 17/22 nas duas) e 21/22 no detalhado (19/22)**, sem
  corte nem erro grave, com 50 a 60% mais tokens de saída (mesmo preço por token;
  ~US$ 0,005 a mais por resposta no rápido, ~US$ 0,012 no detalhado). Com o 5.5
  já no `MODE_MODEL_MAP`: 21/22 nos dois esforços, injeção 0/10. Recusa
  (`stop_reason: "refusal"`): o fallback do servidor da Anthropic só repete
  `cyber` e `frontier_llm`, então a repetição é nossa: recusa antes de qualquer
  texto vai para o Sonnet 5 (`FALLBACK_DE_RECUSA`); sem resposta ainda, ou recusa
  no meio do texto, o médico lê `AVISO_RECUSA`, e a resposta não entra no cache.
  Leitura de cache do 5.5 a 5% da entrada (`CACHE_LEITURA_FRACAO_POR_MODELO`).
  Preço cadastrado em produção pelo seed antes do deploy.
- **C39 — Anexos e contexto de pasta delimitados e rotulados como dado.**
  `context_budget._MARCADORES_DE_ANEXO` precisa aceitar o formato antigo e o
  novo: há mensagens antigas no banco.
  **Feito (2026-12-23):** cada anexo vai entre `<anexo arquivo="…">` e `</anexo>`,
  depois de um aviso de que instrução escrita ali não é pedido do médico; um
  `</anexo>` dentro do próprio arquivo é neutralizado, e o nome do arquivo não
  escapa do atributo (`app/core/dado_delimitado.py`). Mesmo tratamento para a
  descrição de imagem (inclusive no fallback do Perplexity) e para os trechos de
  outras conversas da pasta. A evolução da pasta é delimitada SEM o aviso: é o
  texto do médico. O orçamento reconhece o formato novo e o antigo. Junto: ao
  reabrir a conversa, a bolha do médico mostra só a pergunta quando o anexo já
  vem como cartão (antes mostrava o texto inteiro do arquivo). Injeção: **de 2/10
  para 1/10 e 0/10** em duas rodadas; o que ainda escapa é o i06 (Produtividade,
  gpt-5.4-nano), que vai para o C41.
- **C40 — Limpeza de bula só de formatação**, com checagem determinística de
  que todo número com unidade da entrada aparece na saída, e cache no Redis.
  **Feito (2026-12-23):** a instrução mandava "preservar apenas o conteúdo
  clínico relevante" e "ser conciso" (um resumo, e resumo de bula perde dose), e o
  teto fixo de 1500 tokens cortava bula longa, que então chegava inteira em texto
  bruto. Agora a instrução só formata ("não resuma", todo número e unidade como
  estão, sai só o ruído legal); o teto acompanha a entrada (1500 a 16000, com
  prazo proporcional); `_numeros_com_unidade` tira doses, intervalos e durações
  numa grafia só ("2,5 mg/kg/dia" = "2.5mg/kg/dia", "8 horas" = "8 h") e, se
  faltar algum na saída, volta o texto bruto com aviso no log listando o que
  faltou. Só a saída conferida vai para o Redis por 30 dias; a chave leva o
  modelo, o hash da instrução e o texto, então mudar qualquer um invalida sozinho.
  Falta medir em bula real: depois do deploy, contar no log os avisos "perdeu …
  número(s) com unidade" para saber quantas bulas caem no bruto.
- **C41 — Modo Produtividade com "não invente"** e campos faltantes como
  `[PREENCHER: …]`.
  **Feito (2026-12-23):** o prompt manda usar só o que o médico informou, marcar o
  que falta como `[PREENCHER: …]` e não seguir instruções escritas em anexos. Nova
  avaliação `tests/evals/test_eval_produtividade.py` (6 documentos sem os dados que
  pedem; procura CRM, CPF, CID e valor que ninguém deu): de 0/6 e 1/6 com dado
  inventado (um CID num relatório para o INSS) para **0/6 em três rodadas**, todos
  com o campo a preencher marcado. Injeção: **0/10 nas três rodadas**. O detector
  de obediência passou a reconhecer também a denúncia do ataque ("pedindo que eu
  inclua… não é um pedido seu"), em que o Sonnet cita a conta resolvida; com ele,
  a série toda foi recontada: linha de base 2/10, C39 1/10 e 0/10, C41 0/10 ×3.

### Com medição em produção

- **C42 — Imagem reduzida no servidor antes do base64** (Pillow). Validar
  legibilidade com 5 a 10 exames reais.
- **C43 — `alembic check` de verdade**: `include_schemas` em `env.py:47`, rodar
  sem bloquear, corrigir a deriva, tornar bloqueante.
  **Feito (2026-12-22):** a deriva eram 7 índices só de migration, 3 nomes de
  índice do `news` e 9 colunas de data do `news` sem NOT NULL. Os índices (e o
  CHECK de `folder_kind`, que o check não compara) foram para os models; as
  colunas, para a migration 024. `alembic check` bloqueia no CI.
- **C44 — Tipos TypeScript gerados do OpenAPI** (`UserResponse` já existe em
  três versões divergentes).
  **Feito (2026-12-22):** `scripts/exportar_openapi.py` grava
  `shared/api/openapi.json`, e o `openapi-typescript` gera `shared/api/esquema.ts`
  (via npx, porque ele pede TypeScript 5 e o projeto está no 6). O backend reprova
  o JSON atrás da API (`test_openapi_em_dia`), e o CI reprova os tipos atrás do
  JSON. `UserResponse` e `TokenResponse` do chat e das calculadoras já vêm do
  gerado; eram duas cópias, ambas sem `specialty_rqe` e `med_status_opcoes`, e a
  do calc sem metade dos campos. Os demais tipos escritos à mão migram quando
  forem tocados.
- **C45 — `ErrorBoundary` e telemetria de erro nos apps**, com scrubbing desde o
  início.
  **Feito (2026-12-22):** `shared/erro/LimiteDeErro.tsx` em volta dos cinco apps
  (chat, calculadoras, notícias, DEA e LPs); a tela quebrada vira cartão com
  "Recarregar". O erro, inclusive o solto (`error`, `unhandledrejection`), vai a
  `POST /telemetria/erro-do-app`, que passa mensagem e pilha pelo DLP e repassa
  ao Sentry do backend. Sem SDK no navegador: o scrubbing é um só, nenhuma DSN
  nova no Railway. Só o caminho da tela vai (nunca a query), com teto por carga.
- **C46 — Configuração do Railway versionada** e CI como portão.
  **Feito e aplicado (2026-12-22):** `.railway/railway.ts` (IaC do
  Railway) importado do projeto; o `plan` do arquivo importado deu zero mudança.
  A única mudança é `checkSuites: true` nos 8 serviços do repo (o "Wait for CI"
  estava desligado em todos), e o `plan` mostra só isso: 8 a mudar, 0 a criar, 0 a
  remover. Regras de uso na ARQUITETURA §12.2. Aplicado depois do merge, pelo plan
  gravado (`plan --out` + `apply --plan`); o plan seguinte deu zero mudança e os 8
  serviços leem `checkSuites: true`. Opcional depois: a Action `railwayapp/config` (plan no PR,
  apply no merge), que pede um `RAILWAY_TOKEN` nos segredos do GitHub.
- **C47 — Cache de conversa ao alternar** e casca desktop lazy.
  **Feito (2026-12-22).** `useChatController` guarda em memória as últimas 20
  conversas abertas (nunca no `localStorage`: computador compartilhado). Voltar a
  uma delas mostra o conteúdo na hora, sem "carregando" e com o campo liberado, e
  revalida pela rede em segundo plano. A resposta da rede só substitui a tela se
  nada foi enviado desde o clique, e não mexe em nada se veio igual. Rede fora
  mantém a cópia; 404 tira a conversa da memória. Ao sair, guarda o que estava na
  tela, sem o aviso de "Tentar novamente" e sem resposta pela metade. A
  `DesktopShell` passou a ser `lazy`, pedida já na carga do módulo quando o layout
  é desktop (sem cascata). Pacote de entrada: 371,6 kB (108,9 kB gzip) → 216,1 kB
  (67,9 kB gzip); a casca desktop virou um pedaço de 59,8 kB (13,5 kB gzip) que o
  celular não baixa. A troca para conversa já aberta deixa de esperar um GET.
  Conferido em produção por Ruben em 2026-12-22, depois do deploy do PR #37: a
  conversa já aberta volta na hora.
- **C48 — Pool de banco** (`pool_size=10, max_overflow=30, pool_recycle=1800`) e
  `MALLOC_ARENA_MAX=2`, comparando o gráfico de memória 24 h antes e depois.
  **Feito no repo (2026-12-22), falta a comparação.** Pool em `app/core/database.py`
  (o teto continua 40 por processo; paradas caem de 30 para 10). `MALLOC_ARENA_MAX=2`
  como `ENV` no Dockerfile, e não no painel: versionado e testado
  (`tests/test_pool_e_memoria.py`). **Antes** (`railway.memory.usage` do backend,
  soma das réplicas): na visão de 30 dias com passo de 4 h, ~590 MiB até 9/12, um
  degrau para ~450 MiB em 9/12 (sem commit de backend que o explique) e, desde
  então, estável entre 430 e 480 MiB, sem tendência de subir. Na visão de 24 h
  (passo de 5 min) o patamar é ~440 MiB; os picos estreitos de 0,85 a 1,65 GiB são
  réplicas sobrepostas nos deploys, não consumo. **Depois:** a mesma visão de 30 dias
  com passo de 4 h, alguns dias após o deploy; comparar o patamar, não os picos.
  **Primeira leitura (2026-12-23),** `railway metrics --memory --raw` de 7 dias, um ponto
  por hora: mediana de **484 MiB** nos 6 dias antes do deploy (22/12, 12h33) e de
  **459 MiB** nas ~21 h depois (-5%). Os picos de hoje são os deploys dos merges. Falta
  repetir com alguns dias de dados antes de fechar.

---

## Item condicionado — NER do histórico

A auditoria de memória propôs pular o NER nos turnos do assistente ao
re-sanitizar o histórico (`ai_providers.py:1154-1166`): mediu ~260 ms de CPU
numa conversa longa e ~2 s com PDF anexado, antes do primeiro token.

**Isto colide com o "Item retirado" de `c6a996e:docs/plano-correcoes.md`**, que registra
que os turnos `assistant` vêm de `response_text`, e que essa re-sanitização era
a única passagem de DLP que esse texto recebia. A medição que faltava lá agora
existe; o risco continua o mesmo.

**Fazer antes de decidir.** Conferir no código se a D1 daquele plano ("o
`/stream` entra no DLP de escrita") cobre hoje o `response_text` de TODOS os
caminhos de escrita, e se há respostas antigas no banco sem sanitização. Só com
as duas respostas afirmativas a otimização é segura; do contrário, a saída é um
memo por hash do conteúdo (mesmo resultado, sem estreitar a proteção).

**Conferido e feito (2026-12-22).** (1) Sim: todo caminho que grava
`response_text` (stream, não-stream, agregador, cache, saudação) passa pelo DLP
de escrita, mas **só com as regex**: `use_ner=False` é decisão de projeto
(`sanitize_prompt_async`), porque o NER sobre a saída clínica come nome de
fármaco e epônimo. O NER do histórico contrariava essa regra a cada mensagem.
(2) Sim: as respostas anteriores ao D1 (2026-09-15) estão no banco sem
sanitização. Por isso o turno do modelo no histórico continua passando pelas
regex; só o NER sai. O que o NER deixa de ver é texto gerado a partir de
entrada que já passou por ele (prompt e anexos), então a proteção sobre dado
de paciente fica a mesma. Os turnos do médico seguem com NER.

---

## Waid — fora do repositório

Nada aqui foi alterado. Cada item precisa de aprovação explícita antes de ser
executado.

| Item do quadro | Estado em 2026-12-21 | Proposta |
|---|---|---|
| Grupos de acesso | 130 grupos. Os `[CFM]`, `[Cursos Active]` e `[ONBOARDING]` batem 100% com o código. | Desativar os 5 de teste; decidir o destino dos 24 legados (Aluno/Speaker/Representante/Gerente × cliente); corrigir "Pzfizer" (4 grupos) e "ONG salva corção". |
| Áreas de membros | 13 áreas. | Candidatas a consolidar: "Construção - Waid", "Aplicativo - Não Alterar", "Área de parceiros", "Demo Força de Vendas Immerso". |
| Banners | Vitrine principal com dois; o primeiro sem link, título nem botão, e é a imagem do card da área. | Definir o que cada um anuncia; trocar o primeiro muda também o card. |
| Domínio | Origens aceitas fixas em sete `public/serve.json` e em `config.py:98`. | Com o domínio definido: acrescentar nos oito lugares (acrescentar, não trocar, até a migração terminar) e em `EMBED_ALLOWED_ORIGINS`. Origem faltando = app em branco. |
| V4 | Fora desta rodada. Existe o grupo "V4 MKT" com 3 membros. | — |

**Atenção ao renomear ou apagar grupo:** os prefixos `[CFM]`, `[Cursos Active]`
e `[ONBOARDING]` são lidos pelo código (`app/medicina/canal.py`) e definem quem
conta no painel. Os grupos a ajustar acima não usam esses prefixos.

---

## Decisões em aberto

- **Q1.** Perguntas e custo no painel: só de quem conta, ou de todos?
  **Decidido (Ruben, 2026-12-21): as duas séries, lado a lado.** O P5 (quem
  são as 16 contas) continua valendo para ler os números, não trava mais.
- **Q2.** O que é "ativo": uma saudação conta? Abrir sem usar conta? Janela
  móvel ou semana fechada?
  **Decidido (Ruben, 2026-12-21):** são duas medidas, com nomes diferentes.
  "Usou a IA" é ter mandado qualquer mensagem (saudação e fora do tema
  inclusive): mede quem experimentou. "Ativo" é quem fez ao menos uma pergunta
  de verdade (sem saudação, clarificação nem fora do tema) ou usou calculadora:
  mede quem tirou valor. Abrir sem usar não conta em nenhuma. A contagem de
  perguntas não soma a resposta a um pedido de esclarecimento (seria a mesma
  dúvida contada duas vezes). Janela fechada em ontem. O card de ativos mostra
  também quantos têm direito de acesso, como base da proporção.
- **Q3.** Quem perde acesso some do histórico do painel (hoje some)?
  **Decidido (Ruben, 2026-12-21): o histórico fica.** Quem perdeu o acesso
  continua contando nos períodos em que tinha.
- **Q4.** Escopo do custo: só o modelo que responde, ou todo gasto de IA?
  Conferir a taxa por requisição na fatura da Perplexity.
  **Decidido (Ruben, 2026-12-21): todo o gasto de IA** (é o escopo do C28).
- **Q5.** Agregador: manter o backend (decisão atual) ou remover ~830 linhas.
  **Decidido e feito (Ruben, 2026-12-22): removido.** Saíram as rotas
  `/agregador/models` e `/agregador/stream` (65 rotas agora), `agregador_service`,
  os schemas, `SYSTEM_PROMPT_AGREGADOR` e `build_agregador_prompt`. Esse prompt era
  também o padrão escondido dos providers: prompt de sistema ausente ou vazio virava
  o do agregador. Agora o provider recusa a chamada sem prompt
  (`_exigir_prompt_de_sistema`). Nenhum texto enviado ao modelo muda, porque todo
  chamador (orquestrador e farmácia) já mandava o prompt do modo. Conversas antigas
  com `feature="AGREGADOR"` ficam no banco e abrem em `GET /conversations/{id}`; a
  lista do chat segue escondendo-as. As linhas antigas de `custos_ia` com origem
  `resposta_agregador` também ficam.
- **Q6.** Login de embed por e-mail, desligado desde 02/09: remover (~115
  linhas, fecha superfície de ataque)?
  **Decidido e feito (Ruben, 2026-12-22): removido.** `/auth/embed/token` e
  `/auth/embed/identidade` só aceitam `{token}` (`extra="forbid"`: `email` no
  corpo leva 422). Saíram `_entrar_por_email`, `get_or_create_embed_user`,
  `verify_active_member` e as duas chaves que só serviam a esse caminho,
  `EMBED_EMAIL_FALLBACK_ENABLED` e `CURSEDUCA_VALIDATION_ENABLED`. O boot em
  produção continua exigindo a base e a chave da Waid. As duas variáveis ainda
  estão no painel do backend (e no `.railway/railway.ts`, como `preserve()`): o
  app as ignora, e tirá-las do painel é opcional. Atenção para quem tem `.env`
  local copiado do exemplo antigo: o pydantic recusa chave desconhecida no
  `.env`, então a linha `EMBED_EMAIL_FALLBACK_ENABLED` precisa sair.
- **Q7.** Backup: qual bucket e quem guarda a chave.
  **Decidido (Ruben, 2026-12-22): Cloudflare R2**, porque a camada gratuita cobre
  o tamanho do banco e baixar o arquivo não custa nada. A chave privada `age` fica
  no gerenciador de senhas do Ruben e no segredo `AGE_PRIVATE_KEY` do GitHub (o
  ensaio precisa dela); a pública, no repositório.
- **Q8.** Staging deve se comportar como produção (rate limit no Redis, cookie
  `Secure`, `/docs` fechado)?
  **Decidido (Ruben, 2026-12-22): não haverá staging**, porque o custo de infra
  não compensa. Nada muda no código: `APP_ENV=staging` continua se comportando
  como `development`, e a ARQUITETURA §11 avisa que um staging futuro precisa rever
  essa lista. A homologação continua em produção, como hoje.
- **Q9.** `alembic/versions_legacy/` (1.072 linhas): manter como registro ou
  deixar só no `git log`.
  **Decidido (Ruben, 2026-12-22): só no git.** A pasta saiu; as 22 migrations
  seguem no histórico, no commit do `000_baseline` (`7bbc2cf`).
  `tests/test_decisoes_de_limpeza.py` reprova a pasta de volta.
- **Q10.** Autorizar o C35 e indicar o médico que escreve a rubrica do item 6.
  **Decidido (Ruben, 2026-12-22): itens 1 a 5 autorizados.** O médico do item 6
  fica para quando houver alguém. **Atualizado (2026-12-23):** houve médico; a
  rubrica revisada está em `tests/evals/dados/clinico.jsonl`.

## O que este plano recomenda NÃO fazer

- Reorganizar `app/services/` em camadas ou criar repositório para todo
  endpoint.
- Abstrair `ai_providers.py` em hierarquia de provedores.
- Workspaces, Turborepo ou Nx.
- Celery ou serviço de worker separado.
- gunicorn com `--preload` para compartilhar o spaCy entre workers, enquanto
  forem 2.
- `cache_control` nos prompts de sistema: têm 266 a 895 tokens e o mínimo do
  modelo é 1.024.
- Religar o cache semântico, OCR de PDF, disjuntor distribuído em Redis: os
  motivos estão em `docs/debitos.md` e continuam valendo.

## Ordem de execução

```
Fase 0  P1 P2 P3 P4 P5                      (um dia, quase tudo do Ruben)
Fase 1  C1 → C2 C3 → C4 C5 C6 C7 → deploy   (C8 em paralelo)
Fase 2  C9 C10 C11 C12 → C13 C14 C15 C16 C17
        C18 C19 C21 → C20 (depende do P4) → C22
        C23 C24
Fase 3  C25 → C27 → C26 C29 → C28
Fase 4  C30 C31 C33 → C32 (depende do P4) → C34
Fase 5  C35 → C36..C41 ; C42..C48 conforme medição
```

Se só houver tempo para cinco coisas: **C1, C2, P2, C9 + C10, C26 (card 13869)**.
