import { defineRailway, github, image, postgres, preserve, project, redis, service, volume } from "railway/iac";

export default defineRailway(() => {
  const IAMedico360 = github("siedlarczyk-98/IA-Medico-360", { checkSuites: true });

  const BancoDeDadosMdico360 = postgres("Banco de Dados - Médico 360", { region: "us-west2" });
  BancoDeDadosMdico360.networking = { privateNetworkEndpoint: "postgres", tcpProxies: { "5432": {} } };
  const Redis = redis("Redis", { region: "us-west2" });
  Redis.deploy = { startCommand: "/bin/sh -c \"rm -rf $RAILWAY_VOLUME_MOUNT_PATH/lost+found/ && exec docker-entrypoint.sh redis-server --requirepass $REDIS_PASSWORD --save 60 1 --dir $RAILWAY_VOLUME_MOUNT_PATH\"" };
  Redis.networking = { privateNetworkEndpoint: "redis", tcpProxies: { "6379": {} } };
  const postgresVolume = volume("postgres-volume", { alerts: { usage: { "100": {}, "80": {}, "95": {} } }, allowOnlineResize: true, region: "us-west2", sizeMB: 5000 });
  const minuto360Volume = volume("minuto-360-volume", { alerts: { usage: { "100": {}, "80": {}, "95": {} } }, allowOnlineResize: true, region: "sfo", sizeMB: 50000 });
  const redisVolume = volume("redis-volume", { alerts: { usage: { "100": {}, "80": {}, "95": {} } }, allowOnlineResize: true, region: "us-west2", sizeMB: 5000 });
  const BackendAgregadorECalculadoras = service("Backend Agregador e Calculadoras", {
    source: github("siedlarczyk-98/IA-Medico-360", { checkSuites: true }),
    healthcheck: "/api/v1/health/ready",
    replicas: { "us-west2": 1 },
    deploy: { limitOverride: { containers: { cpu: 10, memoryBytes: 10000000000 } } },
    networking: { privateNetworkEndpoint: "ia-medico-360" },
    env: { ALLOW_PUBLIC_REGISTRATION: preserve(), ANTHROPIC_API_KEY: preserve(), APP_ENV: preserve(), CALCULADORAS_URL: preserve(), CURSEDUCA_ACCESS_TOKEN: preserve(), CURSEDUCA_API_KEY: preserve(), CURSEDUCA_VALIDATION_ENABLED: preserve(), DATABASE_URL: preserve(), DEA_ENABLED: preserve(), DEA_IP_HASH_SALT: preserve(), DEA_URL: preserve(), EMBED_ALLOWED_ORIGINS: preserve(), FRONTEND_URL: preserve(), GOOGLE_AI_API_KEY: preserve(), INTERCOM_IDENTITY_SECRET: preserve(), JWT_ACCESS_TOKEN_EXPIRE_MINUTES: preserve(), JWT_SECRET_KEY: preserve(), LANDING_PAGES_ORIGINS: preserve(), MARITACA_API_KEY: preserve(), NCBI_CONTACT_EMAIL: preserve(), NEWS_ENABLED: preserve(), NEWS_RUN_HOUR: preserve(), NOTICIAS_URL: preserve(), OPENAI_API_KEY: preserve(), PERPLEXITY_API_KEY: preserve(), PHARMADB_API_KEY: preserve(), PHOENIX_API_KEY: preserve(), PHOENIX_ENDPOINT: preserve(), PHOENIX_PROJECT_NAME: preserve(), PORT: preserve(), POSTGRES_PASSWORD: preserve(), POSTGRES_USER: preserve(), PUBMED_API_KEY: preserve(), RAILWAY_DEPLOYMENT_DRAINING_SECONDS: preserve(), REDIS_PASSWORD: preserve(), REDIS_URL: preserve(), SENDGRID_API_KEY: preserve(), SENDGRID_FROM_EMAIL: preserve(), SENTRY_DSN: preserve() },
  });
  const Minuto360 = service("Minuto 360", {
    replicas: { "sfo": 1 },
    networking: { privateNetworkEndpoint: "minuto-360" },
    volumeMounts: { "/data": minuto360Volume },
    env: { DATA_DIR: preserve(), STUDIO_PASSWORD: preserve() },
  });
  const News = service("News", {
    source: IAMedico360,
    replicas: { "us-west2": 1 },
    networking: { privateNetworkEndpoint: "ia-medico-360-9787" },
    env: { RAILWAY_DOCKERFILE_PATH: preserve(), VITE_API_URL: preserve(), VITE_WAID_ORIGIN: preserve() },
  });
  const LPInvestimentos = service("LP-Investimentos", {
    source: IAMedico360,
    replicas: { "us-west2": 1 },
    networking: { privateNetworkEndpoint: "ia-medico-360-acc4" },
    env: { RAILWAY_DOCKERFILE_PATH: preserve(), VITE_API_URL: preserve(), VITE_WAID_ORIGIN: preserve() },
  });
  const Frontend_Calculadoras = service("Frontend_Calculadoras", {
    source: IAMedico360,
    replicas: { "us-west2": 1 },
    networking: { privateNetworkEndpoint: "ia-medico-360-787e" },
    env: { RAILWAY_DOCKERFILE_PATH: preserve(), VITE_API_URL: preserve(), VITE_INTERCOM_APP_ID: preserve(), VITE_WAID_ORIGIN: preserve() },
  });
  const phoenix = service("phoenix", {
    source: image("arizephoenix/phoenix:23.0.0"),
    healthcheck: "/readyz",
    healthcheckTimeout: 300,
    replicas: { "sfo": 1 },
    env: { PHOENIX_SQL_DATABASE_SCHEMA: preserve(), PHOENIX_SQL_DATABASE_URL: preserve(), PORT: preserve() },
  });
  const Frontend_Agregador = service("Frontend_Agregador", {
    source: IAMedico360,
    replicas: { "us-west2": 1 },
    networking: { privateNetworkEndpoint: "selfless-recreation" },
    env: { RAILWAY_DOCKERFILE_PATH: preserve(), VITE_API_URL: preserve(), VITE_INTERCOM_APP_ID: preserve(), VITE_SHELL_MOVEL: preserve(), VITE_WAID_ORIGIN: preserve() },
  });
  const LPContabilidade = service("LP-Contabilidade", {
    source: IAMedico360,
    replicas: { "us-west2": 1 },
    networking: { privateNetworkEndpoint: "ia-medico-360-cab5" },
    env: { RAILWAY_DOCKERFILE_PATH: preserve(), VITE_API_URL: preserve(), VITE_WAID_ORIGIN: preserve() },
  });
  const DEAMetronomoApp = service("DEA-Metronomo-App", {
    source: github("siedlarczyk-98/IA-Medico-360", { checkSuites: true, rootDirectory: "/" }),
    build: { buildEnvironment: "V3", builder: "DOCKERFILE", dockerfilePath: "/dea-app/Dockerfile" },
    replicas: { "us-west2": 1 },
    networking: { privateNetworkEndpoint: "ia-medico-360-56c8" },
    env: { VITE_API_URL: preserve() },
  });
  const LPParceiros = service("LP-Parceiros", {
    source: IAMedico360,
    replicas: { "us-west2": 1 },
    networking: { privateNetworkEndpoint: "ia-medico-360-1700" },
    env: { RAILWAY_DOCKERFILE_PATH: preserve(), VITE_API_URL: preserve(), VITE_WAID_ORIGIN: preserve() },
  });

  return project("Médico 360", {
    resources: [BackendAgregadorECalculadoras, Minuto360, BancoDeDadosMdico360, News, Redis, LPInvestimentos, Frontend_Calculadoras, phoenix, Frontend_Agregador, LPContabilidade, DEAMetronomoApp, LPParceiros, postgresVolume, minuto360Volume, redisVolume],
  });
});
