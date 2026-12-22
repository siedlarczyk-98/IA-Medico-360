# Landing page de captação: contabilidade.
#
# As três LPs são UM app (`lp/`) com três entradas (C34 do plano-correcoes-2).
# Este arquivo fica aqui, e não em `lp/`, para o serviço do Railway não precisar
# mudar nada: o Dockerfile Path continua sendo este. Ele só fixa qual página o
# build gera (`LP`, ver `lp/vite.config.ts`). Os três Dockerfiles diferem
# só nessa linha.
#
# O CONTEXTO DESTE BUILD É A RAIZ DO MONOREPO: a LP importa `shared/`.
#
# No Railway (Settings do serviço):
#   Root Directory  = /
#   Builder         = Dockerfile
#   Dockerfile Path = lp-contabilidade/Dockerfile   (via RAILWAY_DOCKERFILE_PATH)

FROM node:22-alpine AS build
WORKDIR /repo

COPY lp/package.json lp/package-lock.json lp/
RUN cd lp && npm ci

COPY shared/ shared/
COPY lp/ lp/

ENV LP=contabilidade

# O Vite RESOLVE `import.meta.env` em tempo de BUILD. TODA variável `VITE_`
# nova precisa de UMA LINHA `ARG` aqui, além de existir no painel do Railway —
# sem o ARG o valor não chega, o default do código é assado no bundle, e nenhum
# redeploy conserta.
ARG VITE_API_URL
ARG VITE_WAID_ORIGIN
ENV VITE_API_URL=$VITE_API_URL
ENV VITE_WAID_ORIGIN=$VITE_WAID_ORIGIN

RUN cd lp && npm run build

FROM node:22-alpine
WORKDIR /app
RUN npm install -g serve@14
COPY --from=build /repo/lp/dist ./dist

# SEM `-s`, de proposito. O `-s` injeta um rewrite `**` -> index.html NA FRENTE das
# regras do `public/serve.json`, e ai um `/assets/app-<hash antigo>.js` pedido por
# uma aba aberta antes do deploy recebe HTML com status 200: tela branca. O
# fallback de SPA vive no `serve.json`, restrito ao que esta fora de `/assets`,
# junto com a politica de cache (imutavel para arquivo com hash, `no-cache` para
# o resto).
CMD ["sh", "-c", "serve dist -l tcp://0.0.0.0:${PORT:-3000}"]
