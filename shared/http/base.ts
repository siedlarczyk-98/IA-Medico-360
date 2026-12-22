/**
 * Base da API e cabeçalhos de autorização, para os sete apps.
 *
 * Antes eram 31 definições da base e 5 cópias de `authHeaders` (C34 do
 * plano-correcoes-2). O token continua vindo do `lib/auth.ts` de cada app:
 * os três têm semânticas diferentes de "sessão expirou", e juntá-los espera
 * essa decisão.
 */

/**
 * `valor` sem a barra do fim; o `padrao` só quando a variável não existe.
 * Vazia continua vazia (`??`, não `||`), como em todas as cópias de antes.
 */
export function baseDaApi(valor: string | undefined, padrao: string): string {
  return (valor ?? padrao).replace(/\/$/, '');
}

/**
 * A base de quase todos os apps. O calculadoras-app tem a própria, que cai em
 * caminho relativo para usar o proxy do Vite: `calculadoras-app/src/api/base.ts`.
 */
export const API_BASE = /* @__PURE__ */ baseDaApi(import.meta.env.VITE_API_URL, 'http://localhost:8000');

/** `Authorization: Bearer …` quando há token; nada quando não há. */
export function bearer(token: string | null | undefined): Record<string, string> {
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/** Corpo JSON, com o token quando há. */
export function cabecalhosJson(token: string | null | undefined): Record<string, string> {
  return { 'Content-Type': 'application/json', ...bearer(token) };
}
