# Débitos técnicos conhecidos

Registro do que sabemos estar pendente, com o motivo de ter sido deixado assim.
Escrito em 2026-08-27, ao fim da Fase 5 do trabalho de reposicionamento do
Orquestrador.

Um débito listado aqui é uma decisão consciente, não um esquecimento. O que
falta em cada um é o critério para resolvê-lo — quase sempre uma decisão de
produto, não de código.

---

## 1. ~~Retenção em `file_extractions`~~ — RESOLVIDO em 2026-08-27

**A política sempre existiu e estava correta** — imagem 30 dias, texto extraído
180, cache 30, em `data_subject_service`. A versão anterior deste item dizia que
"não há expiração, não há rotina de limpeza", o que era **falso**, escrito sem
ler o serviço.

**O problema era o agendamento**, que vivia no painel do Railway. Ele parou e
ficou 39 dias sem ninguém saber: 14 imagens além do prazo, 8 já expurgadas — a
assinatura de um job que rodou uma vez e nunca mais. Causa provável: com o
*Cron Schedule* no serviço do backend, o Railway executa o `uvicorn`, que nunca
encerra, e pula toda execução seguinte porque "a anterior ainda está rodando".

**O que foi feito:**
1. Passivo limpo — 14 imagens e 18 entradas de cache.
2. O expurgo passou a rodar **dentro do backend**, a cada 24h
   (`app/services/expurgo_agendado.py`). Não há mais cron a configurar.
3. Alarme no Sentry (`alarme=expurgo_lgpd`) quando o atraso passa de 2 dias.
4. `scripts/verificar_expurgo.py` responde "está em dia?" à mão, sem apagar nada.

**Por que dentro do processo e não outro cron.** Trocar um cron por outro
consertaria a instância, não o problema: agendamento em painel é invisível a
testes, ao CI e a code review. Como código, ele aparece no diff, tem teste, e só
some se o backend sumir junto — caso em que a falta de expurgo é o menor dos
problemas.

**Quem roda:** desde 2026-09-21, só o processo líder (`app/core/lider.py`), porque
com 2 workers a vigilância alarmava em dobro. A primeira versão da eleição decidia
só no boot e deixou produção sem agendadores a cada deploy (incidente de
2026-09-24, item 59 de `c6a996e:docs/pitacos-do-fable-2.md`); agora a liderança é
disputada a cada 60 s.

**Pendente para você:** se ainda houver um *Cron Schedule* apontando para o
expurgo em algum serviço do Railway, ele pode ser removido.

**A decisão de apagar anexos junto com a conversa continua sem onde ser
aplicada:** não existe exclusão de conversa no produto. `Conversation.status` é
lido como filtro em três lugares e nunca definido como `False`.

---

## 2. PDF escaneado sem OCR — MITIGADO em 2026-08-27

**O que é.** `extract_pdf` usa `pdfplumber`, que só lê texto embutido. Um laudo
escaneado — imagem dentro de um PDF — não rende texto nenhum.

**O que mudou.** O upload agora devolve `warning` quando a extração não rende
conteúdo, e a interface mostra o aviso **visível** (não só em tooltip) antes do
envio, dizendo o que fazer: mandar a página como imagem, que passa por leitura
visual. O anexo continua sendo aceito — o médico pode ter motivo para enviar
assim mesmo, e bloquear seria decidir por ele.

Antes, o arquivo era aceito em silêncio: o médico enviava, recebia uma resposta
pobre sobre um exame que nunca chegou ao modelo, e não tinha como saber por quê.

**O que continua faltando: OCR de verdade.** É projeto próprio, com custo e
dependência nova (Tesseract ou API paga). Só vale a pena se o aviso mostrar que
PDF digitalizado é comum no uso real — o caminho de imagem pode bastar.

**Onde está:** `aviso_de_extracao()` em `app/services/file_extractor_service.py`,
consumido por `POST /uploads/extract`.

---

## 3. ~~Contagem de tokens não medida~~ — MEDIDO em 2026-08-27

**Resultado.** 54 interações com `tokens_in` gravado, isolando as que não tinham
histórico, anexo nem busca web somados à contagem. Medianas de chars/token:

| Modelo | n | Mediana | Mínimo |
|---|---|---|---|
| `claude-sonnet-4-6` (raciocínio clínico) | 19 | **3.17** | 2.55 |
| `claude-sonnet-4-20250514` | 20 | 4.13 | 2.75 |
| `gpt-5.4-nano` | 15 | 4.40 | 3.32 |
| global | 54 | 3.55 | 2.55 |

`CHARS_PER_TOKEN` passou de 3.5 para **3.2**, seguindo a mediana do modelo que
carrega o uso clínico. Há teste travando o valor dentro do intervalo medido.

**Duas correções de raciocínio que valem mais que o número:**

1. O 3.5 estava documentado como "conservador". Não era — é a mediana global, e
   mediana erra metade das vezes para cada lado (46% de subestimativa na
   medição). O número estava razoável; a justificativa escrita é que era falsa.

2. Subestimar aqui é **inofensivo**. O orçamento de 6000 tokens está muito
   abaixo da janela dos modelos (200k no Sonnet); errar 30% para menos manda
   7800 em vez de 6000 e nada estoura. O orçamento é controle de custo e ruído,
   não proteção contra limite técnico — o que inverte a intuição usual e
   justifica calibrar pela mediana em vez de por percentil pessimista.

**Armadilhas da medição, registradas para quem repetir:** o `prompt_tokens` do
Perplexity inclui o conteúdo buscado na web (razões absurdas, excluído da
amostra); e a partir de 2026-08-27 o histórico e o contexto de pasta viajam como
mensagens separadas, entrando no `tokens_in` sem estar no `prompt_text` —
amostras a partir dessa data não servem para calibrar.

**O que ainda falta:** uma razão por modelo em vez de uma global. Hoje a
estimativa fica folgada no GPT e no Sonnet antigo, o que só faz enviar um pouco
menos de contexto do que caberia.

---

## 4. ~~Orçamento de contexto não calibrado~~ — REMOVIDO: não é dívida

Saiu da lista em 2026-08-27. `DEFAULT_HISTORY_TOKEN_BUDGET = 6000` não é um
número a ser descoberto por medição — é decisão de produto sobre quanto se
aceita pagar, por mensagem, para o modelo lembrar da conversa.

A medição do item #3 fechou a única pergunta técnica que existia aqui: 6000
está muito abaixo da janela dos modelos, então o valor não protege contra
limite nenhum. Subir custa dinheiro e arrisca afogar a pergunta atual; descer
faz o médico sentir que o assistente esqueceu o que ele disse. Nenhum dos dois
é bug.

O compromisso está documentado junto da constante em
`app/services/context_budget.py`, que é onde quem for mexer vai olhar.

---

## 5. ~~O campo `history` da API é inerte~~ — RESOLVIDO em 2026-08-27

O frontend parou de enviar e o campo saiu do schema do orquestrador, junto com
o parâmetro `history` dos dois serviços e a `messagesRef` que existia só para
alimentá-lo.

Clientes antigos que ainda mandem `history` continuam funcionando — o FastAPI
descarta campo desconhecido —, e há teste travando essa compatibilidade em
`tests/test_contexto_seguranca.py`.

**O agregador não foi tocado:** ele ainda lê `history` do corpo, e o frontend
segue enviando por lá. Se o agregador voltar à interface um dia, essa dívida
existe lá também.

---

## 6. Mapa de prompts e mapa de modos vivem em arquivos diferentes

**O que é.** `MODE_SYSTEM_PROMPTS` está em `app/core/prompts.py` e
`MODE_MODEL_MAP` em `app/services/orquestrador_modes.py`. Adicionar um modo
exige tocar os dois.

**Por que não foi unificado.** Juntar exigiria `orquestrador_modes` importar
`core/prompts`, invertendo a direção da dependência entre camada de serviço e
camada de configuração.

**Mitigação:** existe teste (`test_todo_modo_com_llm_tem_prompt_de_sistema`) que
falha se divergirem. O risco de um modo responder com prompt vazio está coberto.

---

## 7. Teste intermitente de consentimento — causa NÃO identificada

**Estado.** A ordenação foi endurecida em 2026-08-27, mas **a causa da
intermitência continua desconhecida**.

**Correção do que estava escrito aqui.** A versão anterior afirmava que a causa
era empate de `created_at` porque "as duas escritas caem na mesma transação e
recebem o mesmo timestamp de `now()`". Isso era hipótese apresentada como
diagnóstico, e o código a desmente: `created_at`, `accepted_at` e `revoked_at`
são todos `utcnow()` do Python, com microssegundos — duas chamadas separadas
não empatam.

**Tentativa de reprodução:** 5 execuções da suíte completa e 6 do arquivo
isolado, todas verdes. Não reproduziu.

**O que foi feito mesmo assim.** `historico()` passou a desempatar por
`revoked_at DESC NULLS LAST`. Justifica-se por mérito próprio, independente da
intermitência: `created_at` sozinho não define ordem total, e num histórico com
valor probatório "aceitou e depois revogou" e "revogou e depois aceitou" são
fatos opostos. Há teste que força o empate e falha sem o desempate.

**Não foi desempate por `id`:** é `uuid4()`, aleatório — daria ordem estável
porém sem relação com o que aconteceu.

**O que continua aberto:** se a intermitência reincidir, ela tem outra causa, e
esta mudança não a terá resolvido. Registrar aqui a execução que falhar.

---

## 8. Anexos sem backfill no histórico

**O que é.** Mensagens anteriores à migration `001_file_interaction` não têm
vínculo com seus anexos e sempre voltam com `attachments: []`.

**Por que não há backfill.** Não existe informação para inferir qual arquivo
pertencia a qual mensagem: o texto era injetado no prompt e o vínculo nunca foi
gravado. Qualquer heurística (por usuário e proximidade de horário) erraria em
silêncio, e errar aqui significa mostrar ao médico um exame que não era daquela
conversa.

---

## 9. ~~Vulnerabilidades no `npm audit`~~ — RESOLVIDO, mas por acidente

`npm audit` agora reporta **zero vulnerabilidades**. As seis (em `react-router`,
`postcss`, `nanoid`, `brace-expansion`, `fast-uri` e `serve`) sumiram como
efeito colateral da regeneração do `package-lock.json` feita para destravar o
deploy — não como decisão deliberada.

**O que isso significa na prática.** A resolução limpa trouxe **80 pacotes** para
versões mais novas, todas dentro dos ranges `^` já declarados no
`package.json` — é o que qualquer `npm install` limpo faria. As mais relevantes:

| Pacote | Antes | Depois |
|---|---|---|
| `react-router` / `react-router-dom` | 7.18.1 | 7.18.2 |
| `react` | 19.2.7 | 19.2.8 |
| `vite` | 8.1.2 | 8.2.2 |
| `postcss` | 8.5.16 | 8.5.26 |

**Correção do que estava escrito aqui.** A versão anterior dizia que corrigir
"arrasta bump de `react-router`, que é dependência de roteamento de todo o app"
e que merecia PR próprio com regressão visual. O alarme era exagerado: as
correções estavam disponíveis como **patch**, não major. O que eu tratava como
mudança arriscada era uma atualização de manutenção.

**O que continua verdadeiro.** 80 pacotes mudaram de versão e foram para
produção sem teste de regressão visual — os 58 testes, o typecheck e o build
passam, no Windows e no Linux, mas nenhum deles olha pixel. Vale uma passada de
olho na interface em produção, com atenção a navegação entre rotas (login,
convite, onboarding, embed), que é onde o `react-router` atua.

---

## 10. Calibração da busca em pasta — parcialmente medida

**Estado.** O limiar original (0.72) estava errado e foi corrigido na
homologação de 2026-08-27. Hoje é um **piso contra lixo** de 0.25, não um
critério de relevância: quem filtra relevância é a PASTA, e a similaridade só
ranqueia o que cabe no orçamento.

**O erro que motivou a correção, registrado para não se repetir.** O 0.72 foi
ancorado no 0.88 do cache semântico, com o raciocínio "mais frouxo, então
serve". Os dois números medem regimes incomparáveis: o cache compara dois
prompts CURTOS quase idênticos; a busca em pasta compara uma pergunta curta com
um documento clínico longo. Medição real: a pergunta *"existe alguma
contraindicação para o paciente Jorge?"* pontuou **0.516** contra a evolução que
diz *"Jorge, 58 anos, HAS em acompanhamento"* — o documento mais pertinente
possível. Com limiar 0.72, a busca voltava vazia para toda pergunta, sempre.
Cosseno absoluto não é comparável entre usos diferentes.

**O que ainda não foi medido:** `MAX_TRECHOS = 4` e o valor do piso em pastas
grandes e heterogêneas. Com piso baixo, uma pasta com assuntos misturados pode
injetar trecho pouco pertinente — o teto de 4 e o rótulo de "material de apoio"
limitam o estrago, mas o ajuste fino depende de uso real.

**Observabilidade:** `recuperar_trechos` agora loga as similaridades de cada
busca. Sem isso, "não veio contexto" e "veio contexto ruim" eram
indistinguíveis de fora — foi essa cegueira que deixou o limiar errado passar
por 20 testes verdes.

---

## 11. Sem índice ivfflat em `message_embeddings`

**O que é.** `semantic_cache` tem índice ivfflat; `message_embeddings` não.

**Por quê.** ivfflat é aproximado e precisa de volume para ser treinado bem.
Aqui a busca é sempre dentro de UMA pasta de UM usuário — o conjunto filtrado é
pequeno e a varredura exata é mais correta.

**Quando revisitar.** Se aparecer pasta com centenas de conversas e a latência
da primeira resposta subir de forma perceptível.

---

## 12. Indexação preguiçosa cobra a conta na primeira pergunta

**O que é.** `indexar_pasta` roda no caminho quente: a primeira pergunta feita
numa pasta que já tinha conversas paga a indexação de até 60 trechos (uma
chamada de embedding em lote) antes de a resposta começar.

**Por que assim.** Indexar na escrita de cada mensagem cobraria embedding de
toda conversa, inclusive as que nunca entram em pasta. E não resolveria conversa
MOVIDA para dentro de uma pasta depois de pronta, que nunca teria sido indexada.

**Alternativa se incomodar:** disparar a indexação em background ao mover
conversa para pasta, mantendo a preguiçosa como rede.

---

## 13. Embeddings não são reindexados quando a mensagem muda

**O que é.** `message_embeddings.content` é uma cópia do texto no momento da
indexação. Não há caminho que edite mensagem hoje, então não há divergência —
mas se um dia houver, o índice ficará apontando para texto antigo.

**Mitigação atual:** nenhuma necessária. Registrado para que quem for
implementar edição de mensagem saiba que precisa invalidar o índice.

---

## 14. Sem cobertura end-to-end do fluxo de exames

**O que é.** Os testes de exame cobrem as peças (resolução de anexos, posse,
vínculo, roteamento de modo) mas nenhum exercita o caminho completo com o app
rodando: subir imagem real → visão → resposta → recarregar → anexo ainda lá.

**Por que.** O e2e existente (`calculadoras-app`, Playwright) cobre outro app, e
o fluxo de exames depende de chamada real a provedor de visão — o que o guard de
rede dos testes bloqueia por bom motivo.

**Mitigação atual:** validação manual. Está no roteiro de teste do dia seguinte.

---

## 15. Câmbio fixo no custo da Maritaca (Data Ocean)

**O que é.** `app/services/pricing.py` converte os preços da Maritaca — que são
cobrados em REAIS — para o dólar em que o resto do sistema calcula custo, usando
uma taxa **fixa** de R$ 5,20 (`BRL_POR_USD`).

**Por quê.** O dólar flutua, então todo custo gravado para esse provider carrega
o erro entre a taxa fixa e a do dia: a R$ 5,60 fica ~7% subestimado, a R$ 4,80
~8% superestimado.

A alternativa seria consultar cotação a cada chamada, o que acrescenta uma
dependência externa e um modo de falha novo no caminho de resposta ao médico —
para corrigir poucos por cento sobre um custo que é de centavos por consulta. A
ordem de grandeza, que é o que decide se o modo está caro, não muda.

**O que resolve.** Passar a converter por cotação do dia (o Banco Central publica
a PTAX, e o próprio Data Ocean a consulta) e gravar a taxa usada junto do custo.

**Quando revisar.** Se o dólar sair da faixa de R$ 4,80 a R$ 5,60, ou se o custo
do modo DATA_OCEAN passar a ser material no total da plataforma.

**Mitigação.** O consumo bruto de ferramentas fica gravado em
`InteractionResponse.extra_metadata` (`tool_usage`), em unidades, não em dinheiro.
Recalcular o histórico inteiro com outra taxa é possível a qualquer momento —
nenhum dado se perde por causa desta aproximação.

---

## 16. Cache semântico desligado — o produto ainda não tem volume para ele

**O que é.** `semantic_cache_enabled` é `False` (`app/core/config.py`). O código
do cache continua inteiro, com as correções de segurança de 2026-09-08.

**Por quê.** Medição em produção (2026-09-08, janela de 90 dias): **0 acertos em
240 interações**, com 6 entradas gravadas.

A causa não é threshold nem índice — nada chegou a ser comparado. É que **o que
se repete não pode ser cacheado, e o que pode não se repete**:

- As perguntas repetidas são casos clínicos com dado de paciente — *"mulher 34a,
  cefaleia thunderclap + fotofobia"* apareceu 6× entre 3 médicos. O guardrail as
  recusa **corretamente**: cachear isso entre médicos é exatamente o vazamento
  que `contexto_tem_dado_de_paciente` veio fechar.
- As 6 entradas gravadas são perguntas genéricas, cada uma sobre um assunto
  diferente (aftas, transplante cardíaco, semaglutida). Nenhuma se repetiu.

Com 18 usuários ativos, a chance de dois médicos fazerem a mesma pergunta
genérica é baixa por construção. Enquanto isso o cache cobrava ~500-1150ms por
pergunta, em duas chamadas sequenciais à OpenAI (normalização + embedding),
**antes do primeiro token**.

**O que resolve.** Volume. Não há conserto de código pendente.

**Quando revisitar.** Algumas centenas de médicos ativos — aí a probabilidade de
coincidência muda de patamar. `scripts/medir_cache_semantico.py` responde se já
vale: ele mede taxa de acerto real e a distribuição das entradas.

**Cuidado ao religar.** A decisão de cacheabilidade vive em
`orquestrador_shared.pode_usar_cache`, que junta três condições (flag, modo
cacheável, **nenhum contexto montado**).

O gate foi corrigido em 2026-09-15 (T9 de `c6a996e:docs/plano-correcoes.md`) e hoje é
**allowlist**: cacheável apenas quando `not mensagens`. Antes era denylist —
cacheava quando `contexto_tem_dado_de_paciente` não reconhecia bloco de
paciente. O furo: aquele detector enxerga os dois blocos sintéticos (evolução
da pasta, similaridade entre conversas), que começam com `[`, e **não enxerga
os turnos comuns do histórico**, que são texto sem prefixo e rotineiramente
carregam o quadro do paciente. Como a chave é `(modo, embedding do prompt
normalizado)` — sem usuário e sem conversa — um follow-up curto ("e qual a
dose?") respondido a partir do caso do Dr. A podia ser servido ao Dr. B.

Travado por `tests/test_cache_paridade.py::test_gate_do_cache_e_allowlist`.

O custo da allowlist é menor do que parece: pela medição desta mesma seção,
todas as entradas que o cache chegou a gravar eram pergunta genérica isolada —
exatamente o caso que continua cacheável.

> Versões anteriores deste parágrafo diziam "Religar é mudar a flag — não mexer
> nas outras duas". Isso estava errado: a terceira condição precisava mudar
> primeiro, e mudou.

---

## 17. Imagem crua do exame vai íntegra para o provider

**O que é.** No modo `EXAM_REVIEW`, a imagem enviada pelo médico é repassada ao
provider **sem nenhuma transformação**. O wrapper de DLP
(`DlpEnforcingProvider`, `app/services/integracoes/ai_providers.py`) sanitiza
`prompt` e `history`, mas passa `image_content` adiante intacto — por desenho,
não por esquecimento.

**Por quê.** Mascarar dado identificável dentro de uma imagem exige OCR, decisão
sobre o que fazer com a região detectada, e um caminho de falha novo (OCR que
erra apaga achado clínico, ou deixa passar o nome). É outro projeto, não um
parâmetro.

**A exposição concreta.** A foto de um laudo ou exame costuma trazer nome do
paciente, e às vezes CPF e data de nascimento, impressos no cabeçalho. Essa
imagem sai do país: Anthropic, OpenAI ou Google, conforme o provider do modo.
O texto que a acompanha vai mascarado; a imagem, não.

**O que resolve.** Nada de engenharia, isoladamente. É decisão de **base legal**:
ou a transferência internacional dessa imagem está coberta no que se declara ao
titular e no registro de operações de tratamento, ou o modo precisa de outro
desenho (OCR + máscara, ou processamento local).

**Quando revisar.** Na próxima revisão de base legal / registro de transferência
internacional, e antes de qualquer expansão do `EXAM_REVIEW` para volume maior.

**Registro.** Levantado na análise externa de 2026-09-11 e mantido fora do escopo
de correção técnica por decisão explícita (D2 de `c6a996e:docs/plano-correcoes.md`).
Está documentado aqui para que a resposta a uma auditoria seja "sabemos e
decidimos", não "não sabíamos".

## 18. D1 — O `/stream` entra no DLP de escrita? **SIM — decidido em 2026-09-15**

**Regra:** o histórico é registro e tem de ser gravado. Ao reabrir a conversa o
médico encontra a versão **mascarada, consistente** — não é exigido que seja
idêntica ao que passou na tela durante o streaming.

Consequências (T2 do plano de correções de 2026-09):

- `/stream` entra (item 5 de T2). O médico lê o original token a token por SSE e
  encontra o mascarado ao reabrir. Aceito.
- `/query` e agregador entram, sanitizados **na origem**, de modo que resposta
  devolvida e resposta gravada sejam o mesmo valor.
- **`use_ner=False` em toda resposta de modelo**, para não quebrar a retomada
  clínica nem a extração de medicamentos. Travado pelo teste de retomada.
- **Embeddings continuam fora.** `MessageEmbedding.content`
  (`folder_context_service.py:252`) é gerado do mesmo texto que grava; sanitizar
  criaria **espaço vetorial misto** — registros antigos (cru) convivendo com
  novos (mascarado), degradando a similaridade até rotacionarem. Entra só com
  backfill, que é tarefa própria e não está neste plano.

> Veio de `docs/plano-correcoes.md` (D1), removido do repo em 2026-12-23. O plano
> inteiro está no git: `git show c6a996e:docs/plano-correcoes.md`.
