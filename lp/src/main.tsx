import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

// A página vem da `LP` do build (ver `vite.config.ts`): o bundle leva só ela.
import { App } from '@pagina/App'
// A fonte vem no bundle, e não do CSS do Google, que bloqueava a primeira
// pintura e saía para outro domínio (C23 do plano-correcoes-2).
import '@fontsource-variable/plus-jakarta-sans'
import './styles.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
