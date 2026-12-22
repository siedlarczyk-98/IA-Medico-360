/**
 * Relato de erro dos apps para o backend, que repassa ao Sentry (C45).
 *
 * Sem SDK de telemetria no navegador: o backend aplica o DLP e o mesmo
 * scrubbing dos erros dele antes de mandar qualquer coisa para fora (ver
 * `app/api/v1/endpoints/erros_do_app.py`). Daqui sai só o essencial: nome,
 * mensagem, pilha e o CAMINHO da tela, nunca a query string.
 *
 * Nunca lança e nunca espera: relatar um erro não pode virar outro erro, nem
 * segurar a tela.
 */
import type { components } from '../api/esquema';

type ErroDoApp = components['schemas']['ErroDoApp'];
export type AppDoErro = ErroDoApp['app'];
export type TipoDoErro = ErroDoApp['tipo'];

/** Teto por carregamento da página: um erro em laço não vira enxurrada. */
export const MAX_RELATOS_POR_CARGA = 5;

/**
 * Barulho que não é defeito nosso: a conexão do médico caiu, uma extensão do
 * navegador quebrou, ou o navegador escondeu um erro de outra origem.
 */
const RUIDO = [
  /^Script error\.?$/i,
  /ResizeObserver loop/i,
  /Failed to fetch/i,
  /Load failed/i,
  /NetworkError/i,
  /AbortError/i,
  /The (user|operation) aborted/i,
];

let app: AppDoErro | null = null;
let apiBase = '';
let relatados = 0;
const vistos = new Set<string>();

function corta(texto: string, max: number): string {
  return texto.length > max ? texto.slice(0, max) : texto;
}

function partes(erro: unknown): { nome: string; mensagem: string; pilha: string } {
  if (erro instanceof Error) {
    return { nome: erro.name || 'Error', mensagem: erro.message, pilha: erro.stack ?? '' };
  }
  return { nome: 'Error', mensagem: typeof erro === 'string' ? erro : String(erro), pilha: '' };
}

/**
 * Liga o relato e os ouvintes de erro solto. Uma vez por app, no `main.tsx`.
 * `base` é a base da API do app (o calculadoras-app tem a própria, relativa).
 */
export function instalarRelatoDeErros(qualApp: AppDoErro, base: string): void {
  if (app !== null) return;
  app = qualApp;
  apiBase = base;
  window.addEventListener('error', (evento) => {
    // Erro de extensão do navegador: não é código nosso.
    if (/^(chrome|moz|safari)-extension:/.test(evento.filename ?? '')) return;
    relatarErro(evento.error ?? evento.message, 'erro_solto');
  });
  window.addEventListener('unhandledrejection', (evento) => {
    relatarErro(evento.reason, 'promessa_rejeitada');
  });
}

export function relatarErro(erro: unknown, tipo: TipoDoErro, pilhaDosComponentes = ''): void {
  try {
    if (app === null || relatados >= MAX_RELATOS_POR_CARGA) return;
    const { nome, mensagem, pilha } = partes(erro);
    if (RUIDO.some((padrao) => padrao.test(mensagem) || padrao.test(nome))) return;
    const chave = `${nome}:${mensagem}`;
    if (vistos.has(chave)) return;
    vistos.add(chave);
    relatados += 1;

    const corpo: ErroDoApp = {
      app,
      tipo,
      nome: corta(nome, 100),
      mensagem: corta(mensagem, 2000),
      pilha: corta([pilha, pilhaDosComponentes].filter(Boolean).join('\n'), 8000),
      rota: corta(window.location.pathname || '/', 500),
    };
    void fetch(`${apiBase}/api/v1/telemetria/erro-do-app`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(corpo),
      credentials: 'omit',
      // Sobrevive ao "Recarregar" logo em seguida.
      keepalive: true,
    }).catch(() => {});
  } catch {
    // Relatar nunca derruba nada.
  }
}

/** Só para os testes: volta ao estado de antes do `instalarRelatoDeErros`. */
export function _reiniciarParaTeste(): void {
  app = null;
  apiBase = '';
  relatados = 0;
  vistos.clear();
}
