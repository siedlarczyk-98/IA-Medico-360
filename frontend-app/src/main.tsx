import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
// A fonte vem no bundle, e não do CSS do Google, que bloqueava a primeira
// pintura e saía para outro domínio (C23 do plano-correcoes-2).
import '@fontsource-variable/plus-jakarta-sans'
import './index.css'
import App from './App.tsx'
import { API_BASE } from '@shared/http/base'
import { LimiteDeErro } from '@shared/erro/LimiteDeErro'
import { instalarRelatoDeErros } from '@shared/erro/relatar'
import { loadIntercom } from './lib/intercom'
import { IntercomIdentity } from './lib/IntercomIdentity'

// C45: tela quebrada vira cartao com "Recarregar", e o erro vai ao Sentry pelo
// backend. Ver `shared/erro/`.
instalarRelatoDeErros('chat', API_BASE)

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      staleTime: 60_000,
      retry: 1,
    },
  },
})

const intercomAppId = import.meta.env.VITE_INTERCOM_APP_ID

// Inicializa o widget uma única vez, fora do React (não pisca com re-render).
if (intercomAppId) loadIntercom(intercomAppId)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <LimiteDeErro>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <App />
        </BrowserRouter>
        {intercomAppId && <IntercomIdentity />}
      </QueryClientProvider>
    </LimiteDeErro>
  </StrictMode>,
)
