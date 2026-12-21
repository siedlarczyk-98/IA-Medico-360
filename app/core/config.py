"""
Médico 360 — Configuração centralizada via pydantic-settings.
Carrega variáveis de .env ou variáveis de ambiente do Railway.
"""

import json
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # --- App ---
    # SEM padrão de propósito. Todo o endurecimento de produção está atrás de
    # `is_production` — docs fechada, cookie Secure, validação fail-closed do
    # embed SSO. Com um padrão, esquecer de definir a variável fazia a aplicação
    # rodar em modo de desenvolvimento em produção, silenciosamente. Aconteceu.
    # Agora falta de APP_ENV derruba o startup com mensagem clara.
    app_env: Literal["development", "staging", "production"]
    app_debug: bool = False
    # Agendadores (expurgo, vigilância, notícias, cópia da Waid) só sobem em
    # produção. Um `uvicorn` local com o `.env` apontando para o banco de produção
    # disputava a liderança e podia rodar expurgo e digest da máquina de
    # desenvolvimento. `true`/`false` aqui força, para testar fora de produção.
    agendadores_ativos: bool | None = None
    log_level: str = "INFO"

    # --- Database ---
    database_url: str

    # --- JWT ---
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 60  # 1h (padrão seguro; ajustável via env)
    # Idade MÁXIMA da sessão, contada do login de verdade (código por e-mail,
    # token da Waid, convite) — não da última renovação. Um token válido gera
    # outro em `PATCH /auth/me` e no onboarding, e sem este teto a cadeia não
    # acabava nunca: quem pusesse a mão num token mantinha a sessão viva para
    # sempre. 24h por decisão de 2026-09-21; dentro do embed o médico nem nota,
    # porque a Waid o identifica de novo.
    session_max_age_hours: int = 24

    # --- AI Providers ---
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    google_ai_api_key: str = ""
    perplexity_api_key: str = ""
    # Maritaca (Sabiá + Data Ocean). Sem ela, o modo Data Ocean fica
    # indisponível — e é isso que se quer: melhor falhar no health check do que
    # devolver ao médico um erro de autenticação no meio de uma consulta.
    maritaca_api_key: str = ""
    pharmadb_api_key: str = ""
    pubmed_api_key: str = ""

    # --- SendGrid ---
    sendgrid_api_key: str = ""
    sendgrid_from_email: str = "noreply@medico360.com.br"

    # --- Auth ---
    frontend_url: str = "http://localhost:5173"
    calculadoras_url: str = "http://localhost:5174"
    invite_token_expire_hours: int = 72
    otp_expire_minutes: int = 10
    allow_public_registration: bool = False

    # Cache semântico: DESLIGADO por decisão de produto, não por defeito.
    #
    # Medição em produção (2026-09-08, 90 dias): 0 acertos em 240 interações,
    # com 6 entradas gravadas. A causa não é threshold nem índice — é que
    # AQUILO QUE SE REPETE NÃO PODE SER CACHEADO, e o que pode não se repete:
    #
    #   - as perguntas repetidas são casos clínicos com dado de paciente
    #     ("mulher 34a, cefaleia thunderclap", 6× por 3 médicos). O guardrail
    #     as recusa CORRETAMENTE — cachear isso entre médicos é o vazamento
    #     que `contexto_tem_dado_de_paciente` veio fechar;
    #   - as 6 entradas gravadas são perguntas genéricas, cada uma sobre um
    #     assunto diferente (aftas, transplante cardíaco, semaglutida).
    #     Nenhuma se repetiu.
    #
    # Com 18 usuários ativos, a chance de dois médicos fazerem a mesma pergunta
    # genérica é baixa por construção. Enquanto isso o cache cobra ~500-1150ms
    # por pergunta em duas chamadas sequenciais à OpenAI (normalização +
    # embedding), ANTES do primeiro token.
    #
    # QUANDO RELIGAR: quando a base chegar a algumas centenas de médicos
    # ativos, a probabilidade de coincidência muda de patamar.
    # `scripts/medir_cache_semantico.py` responde se já vale a pena — ele mede
    # taxa de acerto real e a distribuição das entradas.
    semantic_cache_enabled: bool = False
    cookie_domain: str | None = None

    # --- Embed SSO ---
    # Default cobre o único parceiro atual; sobrescrever via env EMBED_ALLOWED_ORIGINS
    # (lista JSON, ex.: '["https://a.com","https://b.com"]') para adicionar parceiros sem alterar código.
    embed_allowed_origins: list[str] = ["https://adminportalmedico360.curseduca.pro"]

    # --- Landing Pages ---
    # Cada LP (lp-financas, lp-contabilidade, ...) tem seu proprio dominio Railway;
    # adicionar via env LANDING_PAGES_ORIGINS conforme sobem novas LPs.
    # `NoDecode` desliga o auto-parse JSON do pydantic-settings pra esse campo: por
    # padrao ele roda ANTES de qualquer field_validator e derruba o processo inteiro
    # no import se a env nao vier com colchetes/aspas exatos (foi o que aconteceu em
    # producao). O validator abaixo assume o parsing e aceita formatos mais tolerantes.
    landing_pages_origins: Annotated[list[str], NoDecode] = ["http://localhost:5175"]

    @field_validator("landing_pages_origins", mode="before")
    @classmethod
    def _parse_landing_pages_origins(cls, v: object) -> object:
        """Aceita JSON array (`["a","b"]`), CSV (`a,b`) ou uma URL unica (`a`)."""
        if not isinstance(v, str) or not v.strip():
            return v
        stripped = v.strip()
        if stripped.startswith("["):
            try:
                return json.loads(stripped)
            except json.JSONDecodeError:
                pass
        return [origin.strip() for origin in stripped.split(",") if origin.strip()]

    # Validação server-to-server de membro Curseduca (plano 2.1). Fail-closed quando
    # habilitada: sem base+key configuradas, o embed retorna 503 em vez de abrir.
    curseduca_validation_enabled: bool = False
    curseduca_api_base: str = "https://prof.curseduca.pro"
    curseduca_api_key: str = ""
    curseduca_access_token: str = ""  # Bearer estático (o endpoint members/by exige, além da api_key)

    # NOTA: a origem da área de membros da Waid (destino do `postMessage` e
    # valor esperado em `event.origin`) NÃO fica aqui — é resolvida em tempo de
    # build pelo Vite, em `VITE_WAID_ORIGIN`, porque quem faz o handshake é o
    # browser. O backend não participa dessa etapa.

    # Caminho legado do embed: `POST /auth/embed/token` com `{email}`.
    #
    # NÃO PROVA IDENTIDADE — quem souber o e-mail de um colega recebe a sessão
    # dele. Era o buraco que a migração para o token da Waid veio fechar.
    #
    # DESLIGADO por padrão desde 02/09/2026, quando os seis apps (três
    # autenticados + três LPs) passaram a usar o handshake. **Fechar isto é o
    # que de fato elimina a vulnerabilidade** — migrar os apps sozinho não
    # eliminava, porque o endpoint continuava aceitando `{email}` de qualquer
    # chamador.
    #
    # Ainda é religável por variável de ambiente, de propósito: enquanto os seis
    # não estiverem verificados em produção, tirar a escada é pior do que
    # manter a porta destrancada por mais alguns dias. NÃO há trava de startup
    # ainda — ela entra quando o caminho novo estiver provado, e aí religar
    # deixa de ser possível.
    embed_email_fallback_enabled: bool = False

    # --- Intercom (Identity Verification / Messenger Security) ---
    # Secret do Web SDK; usado para gerar o user_hash (HMAC) do Messenger.
    intercom_identity_secret: str = ""

    # --- Redis ---
    redis_url: str = "redis://localhost:6379/0"

    # --- Rastreamento de erro (Sentry) ---
    # Vazio desliga o Sentry. O scrubbing de PII em `app/core/error_tracking.py`
    # é obrigatório: sem ele o prompt clínico bruto sai em cada evento de erro.
    sentry_dsn: str = ""
    sentry_release: str = ""
    # Injetada pelo Railway em cada deploy. Aparece no `/health` e vira o
    # `release` do Sentry quando SENTRY_RELEASE não está definida.
    railway_git_commit_sha: str = ""
    # Domínio público deste serviço, também injetado pelo Railway. É o que monta
    # o link de "parar de receber" do digest quando API_URL não está definida.
    railway_public_domain: str = ""
    # Endereço público desta API, para links que saem em e-mail. Vazio = o
    # domínio do Railway. Ver `api_publica`.
    api_url: str = ""
    # Amostragem de transações (performance). É o que dá a TAXA de resposta por
    # rota — a leitura que distingue "401 é o fluxo normal do embed" de "401 em
    # toda chamada desta rota", coisa que alarme por evento não consegue mostrar.
    #
    # O default é baixo de propósito: no plano free do Sentry a cota de
    # transações é bem menor que a de erros, e amostrar demais a queima em dias
    # — ficando sem visibilidade justamente quando o tráfego cresce. 5% já
    # descreve tendência por rota no volume atual. É variável de ambiente para
    # subir junto com o plano, sem deploy: com mais usuários, baixe a taxa (a
    # amostra por rota continua grande); ao escalar o plano, suba.
    sentry_traces_sample_rate: float = 0.05

    @field_validator("sentry_traces_sample_rate")
    @classmethod
    def _faixa_da_amostragem(cls, v: float) -> float:
        """O Sentry ignora valor fora de 0..1 em silêncio — aqui falha alto.

        Um `2.0` digitado no painel não amostraria o dobro: desligaria o
        tracing sem dizer nada, e a descoberta viria semanas depois, com a
        pergunta "por que não há dado nenhum".
        """
        if not 0.0 <= v <= 1.0:
            raise ValueError(f"SENTRY_TRACES_SAMPLE_RATE deve estar entre 0.0 e 1.0 (recebido: {v})")
        return v

    # --- Observabilidade (Arize Phoenix, instância própria no Railway) ---
    # Endereço base, sem `/v1/traces` (telemetry.py completa). Sem valor
    # padrão: chave definida com endereço vazio alarma `phoenix_desligado`, em
    # vez de mandar os traces para um destino adivinhado.
    phoenix_api_key: str = ""
    phoenix_project_name: str = "medico-360"
    phoenix_endpoint: str = ""

    # --- Calculadoras ---
    # Teto de caracteres para inputs do tipo `text` quando a calculadora nao
    # declara `max_length` proprio (RN-CALC: inputs sao persistidos em JSONB).
    calculator_text_field_max_chars: int = 2000
    # Cache in-process do catalogo de calculadoras (dados quase estaticos,
    # alterados apenas por seed/migration).
    calculator_catalog_cache_ttl_seconds: int = 300
    # Chamadas simultaneas ao LLM de extracao por processo, para o /extract nao
    # esgotar o pool de conexoes compartilhado com as demais integracoes.
    calculator_extraction_max_concurrency: int = 8
    calculator_extraction_timeout_seconds: int = 15

    # --- Notícias ---
    # Frontend do modulo (noticias-app), usado nos links do digest por e-mail.
    noticias_url: str = "http://localhost:5176"
    # Página da Waid que abre um app incorporado: `<isto>?url=<endereço do app>`.
    # O Radar só é usado dentro da área de membros, então os links do digest
    # passam por aqui. A Waid aceita o endereço sem token, assina na hora e
    # repassa o caminho (`/artigo/123` abre aquele destaque). Vazio = links
    # direto para o `noticias_url`, que é o que serve em desenvolvimento.
    waid_embed_url: str = "https://www.medico360.app/m/embed"
    news_enabled: bool = True
    # A NCBI pede que ferramentas automatizadas se identifiquem; sem isso um pico
    # de trafego nosso vira bloqueio por IP sem que ninguem consiga nos avisar.
    ncbi_contact_email: str = ""
    # Horario em UTC. 11h UTC = 8h BRT, depois que os journals ja publicaram o
    # numero do dia.
    #
    # NAO HA MAIS `news_digest_hour`: o digest roda a cada hora e quem decide se
    # e a hora de CADA medico e a agenda dele (`news_digest_agenda`), com a
    # faixa que ele escolheu na tela. Um ajuste global aqui so poderia
    # atrapalhar — e, pior, ficaria parecendo que funciona.
    news_run_hour: int = 11
    # Modelo do redator. CONFIGURAVEL, e nao constante no codigo: o repo antigo
    # tinha essa variavel e producao a usava para rodar sonnet-5 em vez do
    # padrao. Ao portar, o valor virou constante e teria REBAIXADO o redator
    # sem ninguem perceber — justamente a peca que nao era para mudar.
    news_writer_model: str = "claude-sonnet-5"

    # DOIS LIMIARES, DE PROPOSITO: navegar e barato, interromper e caro. O mesmo
    # score que justifica aparecer na lista nao justifica um e-mail. Ambos vivem
    # em configuracao porque nascem como chute e vao precisar de calibragem com
    # dado real — e calibrar nao pode exigir deploy.
    news_feed_score_minimo: float = 0.3
    news_digest_score_minimo: float = 0.6
    # Abaixo disto o feed completa com temas adjacentes, marcados como
    # preenchimento. Ver `news_feed_service.montar_feed`.
    news_feed_minimo_itens: int = 5
    news_feed_janela_dias: int = 30
    # A janela do digest deixou de ser global: ela acompanha a frequencia que o
    # medico escolheu (2 dias no diario, 7 no semanal). Ver `news_digest_agenda`.

    # --- Palavras-chave do medico ---
    # Teto por usuario. Sem limite, alguem cola 200 termos, tudo casa, e o filtro
    # morre — que e o problema original de volta.
    news_max_keywords: int = 10
    # "IC" e "PA" trariam lixo; abaixo disto o termo e recusado na entrada.
    news_keyword_min_chars: int = 4
    # Piso de ts_rank. Com peso 'A' no titulo e 'B' no corpo, o artigo que FALA do
    # termo fica muito acima do que o menciona de passagem; este numero corta o
    # segundo. Nasce chute e vai precisar de calibragem com dado real.
    news_keyword_rank_minimo: float = 0.05

    # --- Sugestao social de temas ---
    # Usuarios de uma especialidade que ja escolheram temas, a partir do qual a
    # tela troca "Selecionamos para quem e de X" por "O que os colegas de X mais
    # acompanham". Abaixo disso a frase social seria estatistica inventada.
    news_min_amostra_social: int = 20

    # --- Localizador de DEA ---
    # Frontend do modulo (dea-app). Diferente dos outros apps, este e PUBLICO:
    # sem login, sem embed, sem identidade.
    dea_url: str = "http://localhost:5179"
    dea_enabled: bool = True

    # Sal do hash de IP dos contribuidores anonimos. Obrigatorio em producao (ver
    # `_validate_production_secrets`): sem sal, `sha256(ip)` e reversivel por
    # forca bruta trivial — o espaco IPv4 inteiro cabe numa GPU. O hash ainda
    # rotaciona a cada 24h por um bucket de data, entao o sal sozinho nao permite
    # rastrear uma origem ao longo do tempo. Ver `app/dea/services/anonimato.py`.
    dea_ip_hash_salt: str = ""

    # --- Confianca dos registros de DEA ---
    # Chutes calibraveis, nao constantes fisicas: o numero certo so aparece com
    # uso real. Ficam aqui, e nao no codigo, para recalibrar sem migration.
    # Passado este prazo sem verificacao, o registro deixa de valer por si.
    dea_dias_para_expirar: int = 365
    dea_dias_para_recente: int = 90
    # Confirmacoes independentes para o nivel mais alto de confianca.
    dea_confirmacoes_para_alta: int = 2

    # --- Antivandalismo da escrita publica ---
    # Cadastros por origem, por hora. Baixo de proposito: cadastrar um DEA e um
    # ato raro (a pessoa passou por um aparelho), diferente de verificar.
    dea_max_cadastros_por_hora: int = 5
    dea_max_verificacoes_por_hora: int = 20
    # Locais novos por hora num raio de ~1km. Mata o "50 pins numa quadra" sem
    # punir o caso legitimo: verificacoes NAO contam aqui, entao 30 alunos
    # confirmando o mesmo DEA num curso de ACLS passam sem barreira.
    # Numero certamente errado na primeira tentativa — por isso e configuravel.
    dea_densidade_max_por_hora: int = 5

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def api_publica(self) -> str:
        """Endereço desta API visto de fora, sem barra no fim."""
        if self.api_url:
            return self.api_url.rstrip("/")
        if self.railway_public_domain:
            return f"https://{self.railway_public_domain}"
        return "http://localhost:8000"

    @property
    def agendadores_ligados(self) -> bool:
        if self.agendadores_ativos is not None:
            return self.agendadores_ativos
        return self.is_production

    @model_validator(mode="after")
    def _validate_production_secrets(self) -> "Settings":
        """Falha rápido no startup se chaves de segurança essenciais estiverem vazias em produção,
        em vez de deixar auth/JWT ou o SendGrid falharem silenciosamente em runtime."""
        if not self.is_production:
            return self

        missing = [
            name
            for name, value in (
                ("jwt_secret_key", self.jwt_secret_key),
                ("database_url", self.database_url),
                ("sendgrid_api_key", self.sendgrid_api_key),
            )
            if not value
        ]
        if missing:
            raise ValueError(f"Variáveis obrigatórias vazias em produção: {', '.join(missing)}")

        # O sal do hash de IP do DEA só é exigido se o módulo estiver ligado:
        # sem ele o hash vira `sha256(ip|data)`, reversível por força bruta
        # (o espaço IPv4 inteiro cabe numa GPU), e o que deveria ser pseudônimo
        # vira registro de geolocalização por IP. Condicionado a `dea_enabled`
        # para que desligar o módulo não derrube o backend inteiro no startup.
        if self.dea_enabled and not self.dea_ip_hash_salt:
            raise ValueError(
                "DEA_IP_HASH_SALT é obrigatório em produção com DEA_ENABLED=true: "
                "sem sal, o hash de IP dos contribuidores anônimos é reversível."
            )

        # O embed SSO só prova identidade via validação server-to-server: sem ela, o
        # endpoint confia apenas no header Origin (forjável) e emite JWT para qualquer
        # e-mail. Em produção isso é fail-closed no startup, não opt-in.
        if not self.curseduca_validation_enabled:
            raise ValueError(
                "CURSEDUCA_VALIDATION_ENABLED deve ser true em produção: sem ela o "
                "/auth/embed/token emite token para qualquer e-mail informado."
            )
        embed_missing = [
            name
            for name, value in (
                ("curseduca_api_base", self.curseduca_api_base),
                ("curseduca_api_key", self.curseduca_api_key),
            )
            if not value
        ]
        if embed_missing:
            raise ValueError("Validação Curseduca habilitada mas sem credenciais: " f"{', '.join(embed_missing)}")
        return self


def _e_local(url: str) -> bool:
    return "localhost" in url or "127.0.0.1" in url


def configuracao_perigosa(settings: "Settings") -> list[str]:
    """Configurações aceitas no boot que, em produção, quebram algo em silêncio.

    Passo 1 do C5 (plano-correcoes-2): só alarma. Virar `ValueError` derruba o
    deploy se faltar variável no painel — isso espera a conferência do Railway.
    Fora de produção devolve lista vazia: os padrões em localhost são para lá.
    """
    if not settings.is_production:
        return []

    problemas: list[str] = []
    urls = {
        "FRONTEND_URL": settings.frontend_url,
        "CALCULADORAS_URL": settings.calculadoras_url,
        "NOTICIAS_URL": settings.noticias_url,
        "REDIS_URL": settings.redis_url,
        # O link de parar de receber o digest aponta para cá.
        "API_URL": settings.api_publica,
    }
    if settings.dea_enabled:
        urls["DEA_URL"] = settings.dea_url
    for nome, valor in urls.items():
        if _e_local(valor):
            problemas.append(f"{nome} aponta para localhost em produção ({valor})")
    locais = [o for o in settings.landing_pages_origins if _e_local(o)]
    if locais:
        problemas.append(f"LANDING_PAGES_ORIGINS tem origem em localhost em produção ({', '.join(locais)})")
    if not settings.sentry_dsn:
        problemas.append("SENTRY_DSN vazio em produção: nenhum erro nem alarme chega a ninguém")
    return problemas


def origens_confiaveis(settings: "Settings") -> list[str]:
    """Origens que podem fazer requisição autenticada a esta API.

    Mesma lista que alimenta o CORS em `main.py`, extraída para cá porque a
    defesa anti-CSRF (`app/api/deps.py`) precisa da mesma verdade. Duas listas
    montadas em lugares diferentes divergiriam, e a divergência apareceria como
    "o upload parou de funcionar" depois de alguém acrescentar um front novo só
    no CORS.

    **`dea_url` e `noticias_url` ENTRAM aqui** (corrigido em 2026-09-21). O
    `dea_url` ficava de fora de propósito, com o argumento de que o app público
    não faz requisição autenticada e portanto não há CSRF a proteger. O argumento
    estava certo e a conclusão, errada: a guarda recusa QUALQUER `Origin` fora
    desta lista, autenticada ou não, e o browser manda `Origin` em todo POST
    entre origens. Resultado em produção: cadastrar ou verificar um DEA pelo
    navegador devolvia 403, enquanto um script sem o header passava — a proteção
    barrava pessoas e admitia robôs. O `noticias_url` nunca tinha entrado, e só
    funcionava porque alguém pôs a URL em `EMBED_ALLOWED_ORIGINS` no painel.

    Incluir não amplia superfície: o CORS já aceitava o `dea_url` com
    credenciais. `tests/test_origens_dos_apps.py` exige que toda URL de frontend
    das configurações esteja classificada, para o próximo app não repetir isto.

    **A própria API também entra** (`api_publica`). A página de parar de
    receber o digest é servida por ela, e o POST do botão chega com o `Origin`
    dela. Para o CORS não muda nada: requisição da mesma origem não passa por ele.
    """
    apps = [
        settings.frontend_url, settings.calculadoras_url,
        settings.noticias_url, settings.dea_url,
    ]
    origens = (
        apps + settings.embed_allowed_origins + settings.landing_pages_origins
        + [settings.api_publica]
    )
    if not settings.is_production:
        for o in [*apps, *settings.landing_pages_origins]:
            origens += [o.replace("localhost", "127.0.0.1"), o.replace("127.0.0.1", "localhost")]
    return list(dict.fromkeys(o for o in origens if o))


@lru_cache
def get_settings() -> Settings:
    return Settings()
