import { fileURLToPath, URL } from 'node:url'

import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  // `shared/` na raiz do monorepo. Este app e o unico que NAO e embed: nao vive
  // em iframe do LMS, nao tem identidade nem onboarding. Do `shared/` usa so a
  // base da API (`shared/http/base.ts`).
  resolve: {
    alias: {
      '@shared': fileURLToPath(new URL('../shared', import.meta.url)),
    },
    // `shared/` fica fora deste pacote, entao a resolucao de modulos a partir
    // dele sobe ate a raiz do monorepo e nao encontra node_modules — nem o
    // React. `dedupe` forca a resolucao a partir daqui, e de quebra garante uma
    // unica copia do React (duas quebrariam os hooks).
    dedupe: ['react', 'react-dom'],
  },
  // 5173 app principal, 5174 calculadoras, 5175/5176/5177 as tres LPs (`lp/`,
  // uma por `LP`), 5176 noticias (que ja colide com a LP de contabilidade —
  // divida pre-existente). 5179 para nao colidir com a LP de parceiros (5177).
  server: { port: 5179 },
})
