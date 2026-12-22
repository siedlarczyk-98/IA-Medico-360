/**
 * Login por código, escrito uma vez (C34, passo 2, do plano-correcoes-2).
 *
 * O chat e as calculadoras tinham cada um a sua `LoginPage`, 93% iguais, e o
 * Radar já usava `shared/embed/LoginOtp`. Três telas de entrada para o mesmo
 * código de e-mail: uma correção de acessibilidade ou de texto tinha de ser
 * feita três vezes, e as três já não se pareciam.
 *
 * Agora as duas páginas só dizem o que é delas: onde guardar o token e para
 * onde ir depois. O chat manda para o onboarding quem não o terminou; as
 * calculadoras voltam para a tela pedida antes do login.
 *
 * Importa as calculadoras pelo caminho: fica fora do `tsc` do build (ver o
 * `exclude` do `tsconfig.app.json`), porque o Docker copia só este app.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { LoginOtp } from '@shared/embed/LoginOtp';
import { LoginPage } from '../pages/LoginPage';
import { LoginPage as LoginCalculadoras } from '../../../calculadoras-app/src/pages/LoginPage';
import { guardarDestino } from '../../../calculadoras-app/src/lib/auth';

const RAIZ = resolve(__dirname, '../../..');

function responderOtp(onboardingCompleto: boolean) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
    const caminho = String(url);
    if (caminho.endsWith('/auth/otp/request')) return new Response(null, { status: 204 });
    if (caminho.endsWith('/auth/otp/verify')) {
      return Response.json({
        access_token: 'token-novo',
        token_type: 'bearer',
        onboarding_complete: onboardingCompleto,
      });
    }
    throw new Error(`chamada inesperada: ${caminho}`);
  });
}

function Onde() {
  return <p data-testid="onde">{useLocation().pathname}</p>;
}

function montar(pagina: React.ReactElement) {
  render(
    <MemoryRouter initialEntries={['/login']}>
      <Routes>
        <Route path="/login" element={pagina} />
        <Route path="*" element={<Onde />} />
      </Routes>
    </MemoryRouter>,
  );
}

async function entrar() {
  const email = screen.getByPlaceholderText('seu@email.com');
  fireEvent.change(email, { target: { value: 'medica@exemplo.com' } });
  fireEvent.submit(email.closest('form')!);

  const codigo = await screen.findByPlaceholderText('000000');
  fireEvent.change(codigo, { target: { value: '123456' } });
  fireEvent.submit(codigo.closest('form')!);
}

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
});

describe('chat', () => {
  it('quem não terminou o onboarding vai para ele', async () => {
    responderOtp(false);
    montar(<LoginPage />);
    await entrar();

    expect(await screen.findByTestId('onde')).toHaveTextContent('/onboarding');
    expect(localStorage.getItem('medico360_token')).toBe('token-novo');
  });

  it('quem já terminou vai para o chat', async () => {
    responderOtp(true);
    montar(<LoginPage />);
    await entrar();

    expect(await screen.findByTestId('onde')).toHaveTextContent(/^\/$/);
  });
});

describe('calculadoras', () => {
  it('volta para a tela pedida antes do login', async () => {
    responderOtp(true);
    guardarDestino('/calculadora/cha2ds2-vasc');
    montar(<LoginCalculadoras />);
    await entrar();

    expect(await screen.findByTestId('onde')).toHaveTextContent('/calculadora/cha2ds2-vasc');
    expect(localStorage.getItem('calc360_token')).toBe('token-novo');
  });
});

it('LoginOtp entrega a resposta inteira, não só o token', async () => {
  responderOtp(false);
  const aoAutenticar = vi.fn();
  render(<LoginOtp apiBase="http://api.teste" titulo="Radar 360" aoAutenticar={aoAutenticar} />);
  await entrar();

  await waitFor(() => expect(aoAutenticar).toHaveBeenCalled());
  expect(aoAutenticar).toHaveBeenCalledWith(
    'token-novo',
    expect.objectContaining({ onboarding_complete: false }),
  );
});

it.each([
  'frontend-app/src/pages/LoginPage.tsx',
  'calculadoras-app/src/pages/LoginPage.tsx',
])('%s usa o formulário compartilhado', (arquivo) => {
  const texto = readFileSync(resolve(RAIZ, arquivo), 'utf-8');
  expect(texto).toMatch(/from '@shared\/embed\/LoginOtp'/);
  expect(texto).not.toMatch(/verifyOTP|requestOTP|<form/);
});
