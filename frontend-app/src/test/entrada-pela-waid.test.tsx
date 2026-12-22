/**
 * Entrada pela Waid, escrita uma vez (C34, passo 3, do plano-correcoes-2).
 *
 * O chat e as calculadoras tinham cada um a sua `EmbedAuthPage`: a mesma
 * troca de identidade, a mesma regra de descarte da sessão dentro do iframe, o
 * mesmo cartão de erro. Uma correção na regra de descarte (a de 22/09, que
 * apagava o login por e-mail no app nativo) teve de ser feita duas vezes.
 *
 * Agora as duas páginas só dizem para onde ir depois de entrar. As regras de
 * sessão continuam travadas em `sessao-reentrada.test.tsx`.
 *
 * Importa as calculadoras pelo caminho: fica fora do `tsc` do build (ver o
 * `exclude` do `tsconfig.app.json`), porque o Docker copia só este app.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import type { FaseIdentidade, MotivoErro, RespostaSessao } from '@shared/embed/identidade';
import { EmbedAuthPage } from '../pages/EmbedAuthPage';
import { EmbedAuthPage as EntradaCalculadoras } from '../../../calculadoras-app/src/pages/EmbedAuthPage';
import { guardarDestino } from '../../../calculadoras-app/src/lib/auth';

const RAIZ = resolve(__dirname, '../../..');

// A troca com a Waid é do `identidade.ts` (testada em `identidade-waid.test.ts`).
// Aqui o que importa é o que a página faz com o resultado.
const waid = vi.hoisted(() => ({
  estado: { fase: 'pedindo' as FaseIdentidade, erro: null as MotivoErro | null },
  aoAutenticar: null as ((r: RespostaSessao) => void) | null,
}));
vi.mock('@shared/embed/identidade', async (original) => ({
  ...(await original<typeof import('@shared/embed/identidade')>()),
  useIdentidadeWaid: (opcoes: { aoAutenticar: (r: RespostaSessao) => void }) => {
    waid.aoAutenticar = opcoes.aoAutenticar;
    return waid.estado;
  },
}));

function Onde() {
  return <p data-testid="onde">{useLocation().pathname}</p>;
}

function montar(pagina: React.ReactElement) {
  render(
    <MemoryRouter initialEntries={['/embed-auth']}>
      <Routes>
        <Route path="/embed-auth" element={pagina} />
        <Route path="*" element={<Onde />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  waid.estado = { fase: 'pedindo', erro: null };
  waid.aoAutenticar = null;
});

afterEach(() => {
  sessionStorage.clear();
});

describe('chat', () => {
  it('quem não terminou o onboarding vai para ele', async () => {
    montar(<EmbedAuthPage />);
    waid.aoAutenticar!({ access_token: 'tk', onboarding_complete: false });

    expect(await screen.findByTestId('onde')).toHaveTextContent('/onboarding');
    expect(localStorage.getItem('medico360_token')).toBe('tk');
  });

  it('quem já terminou vai para o chat', async () => {
    montar(<EmbedAuthPage />);
    waid.aoAutenticar!({ access_token: 'tk', onboarding_complete: true });

    expect(await screen.findByTestId('onde')).toHaveTextContent(/^\/$/);
  });
});

describe('calculadoras', () => {
  it('volta para a calculadora onde a sessão caiu, mesmo sem onboarding', async () => {
    guardarDestino('/calculadora/cha2ds2-vasc');
    montar(<EntradaCalculadoras />);
    waid.aoAutenticar!({ access_token: 'tk', onboarding_complete: false });

    expect(await screen.findByTestId('onde')).toHaveTextContent('/calculadora/cha2ds2-vasc');
    expect(localStorage.getItem('calc360_token')).toBe('tk');
  });
});

describe('quando a Waid não confirma', () => {
  it.each([
    ['chat', <EmbedAuthPage key="c" />],
    ['calculadoras', <EntradaCalculadoras key="k" />],
  ])('%s: sem iframe, oferece o login por e-mail', async (_, pagina) => {
    waid.estado = { fase: 'erro', erro: { tipo: 'sem_iframe', mensagem: 'Sessão não identificada' } };
    montar(pagina);

    expect(screen.getByText('Sessão não identificada')).toBeInTheDocument();
    expect(screen.getByText(/No aplicativo, entre pelo seu e-mail/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Entrar por e-mail' }));
    expect(await screen.findByTestId('onde')).toHaveTextContent('/login');
  });

  it('recusa: a frase do servidor, sem a saída pelo e-mail', () => {
    waid.estado = { fase: 'erro', erro: { tipo: 'recusado', mensagem: 'Conta desativada.' } };
    montar(<EmbedAuthPage />);

    expect(screen.getByText('Conta desativada.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Entrar por e-mail' })).not.toBeInTheDocument();
  });
});

it.each([
  'frontend-app/src/pages/EmbedAuthPage.tsx',
  'calculadoras-app/src/pages/EmbedAuthPage.tsx',
])('%s usa a entrada compartilhada', (arquivo) => {
  const texto = readFileSync(resolve(RAIZ, arquivo), 'utf-8');
  expect(texto).toMatch(/from '@shared\/embed\/EntradaPelaWaid'/);
  expect(texto).not.toMatch(/useIdentidadeWaid|descartarSessaoDesteNavegador\(\)|VITE_WAID_ORIGIN/);
});
