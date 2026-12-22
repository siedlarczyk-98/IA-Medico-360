import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
// A fonte vem no bundle, e não do CSS do Google, que bloqueava a primeira
// pintura e saía para outro domínio (C23 do plano-correcoes-2).
import '@fontsource-variable/plus-jakarta-sans'
import './index.css'
import App from './App.tsx'
import { API_BASE } from './api/base'
import { LimiteDeErro } from '@shared/erro/LimiteDeErro'
import { instalarRelatoDeErros } from '@shared/erro/relatar'

// C45: tela quebrada vira cartao com "Recarregar", e o erro vai ao Sentry pelo
// backend. Ver `shared/erro/`.
instalarRelatoDeErros('calculadoras', API_BASE)

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      staleTime: 60_000,
      retry: 1,
    },
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <LimiteDeErro>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <App />
        </BrowserRouter>
      </QueryClientProvider>
    </LimiteDeErro>
  </StrictMode>,
)
