/**
 * As três páginas de captação são um app só, com três entradas (C34 do
 * plano-correcoes-2).
 *
 * Cada serviço do Railway continua com o seu Dockerfile (`lp-<nome>/Dockerfile`),
 * que só fixa a `LP`; o `lp/vite.config.ts` escolhe a página por ela e recusa
 * nome desconhecido. O elo que nenhum build local confere é este: o Dockerfile
 * de um serviço apontando para uma página que existe. Um erro de digitação ali
 * só apareceria no deploy daquela LP.
 */
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const RAIZ = resolve(__dirname, '../../..');
const ler = (caminho: string) => readFileSync(resolve(RAIZ, caminho), 'utf-8');

const SERVICOS = readdirSync(RAIZ).filter(
  (nome) => nome.startsWith('lp-') && existsSync(resolve(RAIZ, nome, 'Dockerfile')),
);
const PAGINAS = readdirSync(resolve(RAIZ, 'lp/src/paginas'));

it('há um serviço para cada página, e nenhum a mais', () => {
  expect(SERVICOS.map((s) => s.replace(/^lp-/, '')).sort()).toEqual([...PAGINAS].sort());
});

describe.each(SERVICOS)('%s/Dockerfile', (servico) => {
  const dockerfile = ler(`${servico}/Dockerfile`);
  const lp = dockerfile.match(/^ENV LP=(\w+)$/m)?.[1];

  it('fixa a página do próprio nome', () => {
    expect(lp).toBe(servico.replace(/^lp-/, ''));
  });

  it('a página existe e tem os metadados no vite.config', () => {
    expect(existsSync(resolve(RAIZ, 'lp/src/paginas', lp!, 'App.tsx'))).toBe(true);
    expect(ler('lp/vite.config.ts')).toMatch(new RegExp(`^  ${lp}: \\{`, 'm'));
  });

  it('constrói o app único, não uma pasta própria', () => {
    expect(dockerfile).toContain('RUN cd lp && npm run build');
    expect(dockerfile).toContain('COPY --from=build /repo/lp/dist ./dist');
  });
});

it('nenhuma pasta lp-* tem código: só o Dockerfile', () => {
  for (const servico of SERVICOS) {
    expect(readdirSync(resolve(RAIZ, servico)).filter((n) => !n.startsWith('.') && !['Dockerfile', 'node_modules', 'dist'].includes(n)))
      .toEqual([]);
  }
});
