import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import { App } from './App'
// Antes do nosso CSS, para que `index.css` possa sobrescrever o que precisar
// (a atribuição do OSM, os controles de zoom).
import 'leaflet/dist/leaflet.css'
// A fonte vem no bundle, e não do CSS do Google, que bloqueava a primeira
// pintura e saía para outro domínio (C23 do plano-correcoes-2).
import '@fontsource-variable/plus-jakarta-sans'
import './index.css'
import { API_BASE } from '@shared/http/base'
import { LimiteDeErro } from '@shared/erro/LimiteDeErro'
import { instalarRelatoDeErros } from '@shared/erro/relatar'

// C45: tela quebrada vira cartao com "Recarregar", e o erro vai ao Sentry pelo
// backend. Ver `shared/erro/`.
instalarRelatoDeErros('dea', API_BASE)

const raiz = document.getElementById('root')
if (raiz === null) throw new Error('Elemento #root não encontrado')

createRoot(raiz).render(
  <StrictMode>
    <LimiteDeErro>
      <App />
    </LimiteDeErro>
  </StrictMode>,
)
