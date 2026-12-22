import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

// A página vem da `LP` do build (ver `vite.config.ts`): o bundle leva só ela.
import { App } from '@pagina/App'
// A fonte vem no bundle, e não do CSS do Google, que bloqueava a primeira
// pintura e saía para outro domínio (C23 do plano-correcoes-2).
import '@fontsource-variable/plus-jakarta-sans'
import './styles.css'
import { API_BASE } from '@shared/http/base'
import { LimiteDeErro } from '@shared/erro/LimiteDeErro'
import { instalarRelatoDeErros } from '@shared/erro/relatar'

// C45: tela quebrada vira cartao com "Recarregar", e o erro vai ao Sentry pelo
// backend. Ver `shared/erro/`.
// A pagina vem do build (`LP`, ver `vite.config.ts`).
instalarRelatoDeErros(`lp-${__LP_PAGINA__}`, API_BASE)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <LimiteDeErro>
      <App />
    </LimiteDeErro>
  </StrictMode>,
)
