/**
 * C45: tela quebrada vira cartão com saída, e o erro vai ao backend.
 *
 * `shared/erro/` não tem suíte própria; é testado daqui, como o resto do
 * `shared/`.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LimiteDeErro } from '@shared/erro/LimiteDeErro';
import {
  MAX_RELATOS_POR_CARGA,
  _reiniciarParaTeste,
  instalarRelatoDeErros,
  relatarErro,
} from '@shared/erro/relatar';

const fetchEspiao = vi.fn(() => Promise.resolve(new Response(null, { status: 204 })));

function corpos(): Record<string, unknown>[] {
  return fetchEspiao.mock.calls.map(
    (chamada) => JSON.parse((chamada as unknown as [string, RequestInit])[1].body as string),
  );
}

beforeEach(() => {
  _reiniciarParaTeste();
  fetchEspiao.mockClear();
  vi.stubGlobal('fetch', fetchEspiao);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function Quebra(): never {
  throw new Error('Cannot read properties of undefined');
}

describe('LimiteDeErro', () => {
  it('troca a tela branca por um cartão com Recarregar e relata o erro', () => {
    instalarRelatoDeErros('chat', 'https://api.exemplo');
    vi.spyOn(console, 'error').mockImplementation(() => {});

    render(
      <LimiteDeErro>
        <Quebra />
      </LimiteDeErro>,
    );

    expect(screen.getByRole('alert')).toHaveTextContent('Algo deu errado nesta tela.');
    expect(screen.getByRole('button', { name: 'Recarregar' })).toBeInTheDocument();
    expect(fetchEspiao).toHaveBeenCalledTimes(1);
    const [url] = fetchEspiao.mock.calls[0] as unknown as [string];
    expect(url).toBe('https://api.exemplo/api/v1/telemetria/erro-do-app');
    const corpo = corpos()[0];
    expect(corpo).toMatchObject({ app: 'chat', tipo: 'render', nome: 'Error' });
    expect(corpo.mensagem).toBe('Cannot read properties of undefined');
    // A pilha dos componentes ajuda a achar a tela; vai junto.
    expect(String(corpo.pilha)).toContain('Quebra');
  });

  it('sem erro, só desenha os filhos', () => {
    render(
      <LimiteDeErro>
        <p>tudo certo</p>
      </LimiteDeErro>,
    );
    expect(screen.getByText('tudo certo')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });
});

describe('relatarErro', () => {
  it('não faz nada antes de o app instalar o relato', () => {
    relatarErro(new Error('x'), 'erro_solto');
    expect(fetchEspiao).not.toHaveBeenCalled();
  });

  it('manda só o caminho da tela, sem query string', () => {
    window.history.pushState({}, '', '/embed-auth?email=a@b.com#x');
    instalarRelatoDeErros('noticias', '');
    relatarErro(new Error('falhou'), 'erro_solto');
    expect(corpos()[0].rota).toBe('/embed-auth');
    window.history.pushState({}, '', '/');
  });

  it('repete o mesmo erro uma vez só e para no teto da carga', () => {
    instalarRelatoDeErros('calculadoras', '');
    relatarErro(new Error('igual'), 'erro_solto');
    relatarErro(new Error('igual'), 'erro_solto');
    expect(fetchEspiao).toHaveBeenCalledTimes(1);

    for (let i = 0; i < MAX_RELATOS_POR_CARGA + 3; i++) relatarErro(new Error(`erro ${i}`), 'erro_solto');
    expect(fetchEspiao).toHaveBeenCalledTimes(MAX_RELATOS_POR_CARGA);
  });

  it('ignora queda de conexão e erro escondido de outra origem', () => {
    instalarRelatoDeErros('chat', '');
    relatarErro(new TypeError('Failed to fetch'), 'promessa_rejeitada');
    relatarErro('Script error.', 'erro_solto');
    relatarErro(new DOMException('The user aborted a request.', 'AbortError'), 'promessa_rejeitada');
    expect(fetchEspiao).not.toHaveBeenCalled();
  });

  it('corta o que passaria do limite do backend (senão viraria 422)', () => {
    instalarRelatoDeErros('chat', '');
    relatarErro(new Error('m'.repeat(5000)), 'erro_solto');
    const corpo = corpos()[0];
    expect(String(corpo.mensagem)).toHaveLength(2000);
  });
});

describe('cada app liga o relato e o limite no main.tsx', () => {
  const RAIZ = resolve(__dirname, '../../..');
  const APPS: [string, string][] = [
    ['frontend-app', "'chat'"],
    ['calculadoras-app', "'calculadoras'"],
    ['noticias-app', "'noticias'"],
    ['dea-app', "'dea'"],
  ];

  it.each(APPS)('%s', (pasta, nome) => {
    const main = readFileSync(resolve(RAIZ, pasta, 'src/main.tsx'), 'utf8');
    expect(main).toContain(`instalarRelatoDeErros(${nome}`);
    expect(main).toMatch(/<LimiteDeErro>/);
  });

  it('lp: o nome vem da página escolhida no build', () => {
    const main = readFileSync(resolve(RAIZ, 'lp/src/main.tsx'), 'utf8');
    expect(main).toMatch(/instalarRelatoDeErros\(`lp-\$\{/);
    expect(main).toMatch(/<LimiteDeErro>/);
  });
});
