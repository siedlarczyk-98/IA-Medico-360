/**
 * A base da API e o cabeçalho de autorização, escritos uma vez (C34, passo 1,
 * do plano-correcoes-2).
 *
 * A auditoria de 2026-12-21 achou a base da API definida 31 vezes nos sete
 * apps, e `authHeaders` copiado em 5 arquivos. Duas regras conviviam sem
 * ninguém perceber: o calculadoras-app cai em caminho relativo quando falta
 * `VITE_API_URL` (o proxy do Vite cuida do CORS em dev), os outros caem em
 * `http://localhost:8000`. Uma cópia nova pegava a regra de quem estivesse
 * mais perto.
 *
 * Agora há dois lugares que leem `VITE_API_URL`: `shared/http/base.ts` (a
 * regra geral) e `calculadoras-app/src/api/base.ts` (a exceção do proxy). A
 * varredura no fim reprova uma terceira.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import { API_BASE, baseDaApi, bearer, cabecalhosJson } from '@shared/http/base';

const RAIZ = resolve(__dirname, '../../..');

describe('baseDaApi', () => {
  it('usa o padrão quando a variável não existe', () => {
    expect(baseDaApi(undefined, 'http://localhost:8000')).toBe('http://localhost:8000');
    expect(baseDaApi(undefined, '')).toBe('');
  });

  it('tira a barra do fim', () => {
    expect(baseDaApi('https://api.exemplo.app/', 'x')).toBe('https://api.exemplo.app');
  });

  it('variável vazia vale como vazia, como o `??` de antes', () => {
    // Trocar por `||` mudaria o comportamento de um build com VITE_API_URL="".
    expect(baseDaApi('', 'http://localhost:8000')).toBe('');
  });

  it('API_BASE sai sem barra no fim', () => {
    expect(API_BASE.endsWith('/')).toBe(false);
  });
});

describe('cabeçalhos', () => {
  it('bearer só põe Authorization quando há token', () => {
    expect(bearer(null)).toEqual({});
    expect(bearer('')).toEqual({});
    expect(bearer('abc')).toEqual({ Authorization: 'Bearer abc' });
  });

  it('cabecalhosJson leva o Content-Type sempre e o token quando há', () => {
    expect(cabecalhosJson(null)).toEqual({ 'Content-Type': 'application/json' });
    expect(cabecalhosJson('abc')).toEqual({
      'Content-Type': 'application/json',
      Authorization: 'Bearer abc',
    });
  });
});

// ── varredura ──────────────────────────────────────────────────────────────

const APPS = [
  'frontend-app', 'calculadoras-app', 'noticias-app', 'dea-app',
  'lp-contabilidade', 'lp-financas', 'lp-parceiros',
];
const QUEM_PODE_LER = new Set(['shared/http/base.ts', 'calculadoras-app/src/api/base.ts']);

function fontes(dir: string): string[] {
  return readdirSync(dir).flatMap((nome) => {
    const caminho = join(dir, nome);
    if (statSync(caminho).isDirectory()) return nome === 'test' ? [] : fontes(caminho);
    return /\.(ts|tsx)$/.test(nome) && !/\.(test|spec)\./.test(nome) ? [caminho] : [];
  });
}

const TODAS = [
  ...APPS.flatMap((app) => fontes(join(RAIZ, app, 'src'))),
  ...fontes(join(RAIZ, 'shared')),
].map((caminho) => ({
  arquivo: relative(RAIZ, caminho).replaceAll('\\', '/'),
  texto: readFileSync(caminho, 'utf-8'),
}));

it('só dois arquivos leem VITE_API_URL', () => {
  const leem = TODAS
    .filter(({ texto }) => /import\.meta\.env\.VITE_API_URL/.test(texto))
    .map(({ arquivo }) => arquivo);
  expect(leem.filter((a) => !QUEM_PODE_LER.has(a))).toEqual([]);
});

it('ninguém monta o Authorization à mão de novo', () => {
  const montam = TODAS
    .filter(({ arquivo }) => arquivo !== 'shared/http/base.ts')
    .filter(({ texto }) => /function authHeaders|Authorization'?\]?\s*[:=]\s*`Bearer/.test(texto))
    .map(({ arquivo }) => arquivo);
  expect(montam).toEqual([]);
});
