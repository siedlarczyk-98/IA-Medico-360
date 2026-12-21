import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import { App } from './App'
// A fonte vem no bundle, e não do CSS do Google, que bloqueava a primeira
// pintura e saía para outro domínio (C23 do plano-correcoes-2).
import '@fontsource-variable/plus-jakarta-sans'
import './styles.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
