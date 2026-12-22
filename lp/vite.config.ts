import path from 'node:path'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

/**
 * As três páginas de captação são UM app com três entradas (C34 do
 * plano-correcoes-2). Antes eram três cópias, e lint, versões e textos já
 * tinham divergido sem ninguém ver.
 *
 * Cada build gera UMA página, escolhida pela variável `LP`: o bundle leva só
 * o código dela (`@pagina` aponta para `src/paginas/<LP>`). Cada serviço do
 * Railway continua com o seu Dockerfile (`lp-<nome>/Dockerfile`), que fixa a `LP`.
 *
 *   LP=financas npm run dev        LP=parceiros npm run build
 */
const PAGINAS = {
  financas: {
    porta: 5175,
    titulo: 'Investimentos | Médico 360',
    descricao:
      'Diagnóstico financeiro, objetivos de curto, médio e longo prazo e consultoria de patrimônio para médicos. Entre na lista de acesso antecipado.',
    ogTitulo: 'Investimentos | Médico 360',
    ogDescricao:
      'A área de gestão financeira do Médico 360: diagnóstico, objetivos, consultoria de patrimônio e controle do balanço mensal.',
  },
  contabilidade: {
    porta: 5176,
    titulo: 'Contabilidade Médico 360 — sua PJ e seu consultório sem dor de cabeça',
    descricao:
      'Contabilidade feita para médicos: abertura de PJ, impostos, guias e planejamento tributário dentro do Médico 360. Entre na lista de acesso antecipado.',
    ogTitulo: 'Contabilidade Médico 360',
    ogDescricao:
      'Contabilidade feita para médicos: abertura de PJ, impostos, guias e planejamento tributário dentro do Médico 360.',
  },
  parceiros: {
    porta: 5177,
    titulo: 'Clube de Parcerias Médico 360 — escolha seus benefícios',
    descricao:
      'Diga quais parcerias, benefícios e integrações você quer dentro do Médico 360. Sua resposta define os próximos parceiros do ecossistema médico.',
    ogTitulo: 'Clube de Parcerias Médico 360',
    ogDescricao: 'Diga quais parcerias, benefícios e integrações você quer dentro do Médico 360.',
  },
} as const

type NomeDaPagina = keyof typeof PAGINAS

function paginaEscolhida(): NomeDaPagina {
  const lp = process.env.LP
  if (lp && lp in PAGINAS) return lp as NomeDaPagina
  // Sem padrão, de propósito: um build sem `LP` sairia com a página errada no
  // ar, e o erro só apareceria para quem abrisse o link.
  throw new Error(`LP=${lp ?? '(vazia)'}: use ${Object.keys(PAGINAS).join(', ')}`)
}

/** Título e descrições da página no `index.html` (os `%LP_...%`). */
function metadados(nome: NomeDaPagina): Plugin {
  const p = PAGINAS[nome]
  const valores: Record<string, string> = {
    '%LP_TITULO%': p.titulo,
    '%LP_DESCRICAO%': p.descricao,
    '%LP_OG_TITULO%': p.ogTitulo,
    '%LP_OG_DESCRICAO%': p.ogDescricao,
  }
  return {
    name: 'lp-metadados',
    transformIndexHtml: (html) =>
      html.replace(/%LP_[A-Z_]+%/g, (marca) => {
        if (!(marca in valores)) throw new Error(`index.html: ${marca} não existe`)
        return valores[marca]
      }),
  }
}

export default defineConfig(() => {
  const nome = paginaEscolhida()
  return {
    plugins: [react(), tailwindcss(), metadados(nome)],
    // Qual página este build é, para o relato de erro (`lp/src/main.tsx`).
    define: { __LP_PAGINA__: JSON.stringify(nome) },
    resolve: {
      alias: {
        '@pagina': path.resolve(import.meta.dirname, `./src/paginas/${nome}`),
        '@': path.resolve(import.meta.dirname, './src'),
        // `shared/` na raiz do monorepo: o handshake de identidade com a Waid,
        // escrito uma vez e usado por todos os apps do repo.
        '@shared': path.resolve(import.meta.dirname, '../shared'),
      },
      // `shared/` fica fora deste pacote, entao a resolucao de modulos a partir
      // dele sobe ate a raiz e nao encontra node_modules — nem o React. `dedupe`
      // forca a resolucao a partir daqui, e garante uma copia so (duas quebrariam
      // os hooks).
      dedupe: ['react', 'react-dom'],
    },
    server: {
      port: PAGINAS[nome].porta,
      proxy: {
        '/api': {
          target: 'http://localhost:8000',
          changeOrigin: true,
        },
      },
    },
  }
})
