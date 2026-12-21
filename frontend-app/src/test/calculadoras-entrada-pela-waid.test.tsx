/**
 * C24 (plano-correcoes-2): dentro da Waid, sem token, as calculadoras
 * consultavam `/auth/me` pelo cookie (de terceiros ali, então falha), e só
 * depois `sessaoExpirou` recarregava a página inteira em `/embed-auth`. Agora
 * vão direto para `/embed-auth`, pelo roteador, guardando a tela pedida.
 */
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';

const podeReentrar = vi.fn();
const reservar = vi.fn();
vi.mock('@shared/embed/sessao', () => ({
  useSessaoViva: () => {},
  hospedadoNaWaid: () => true,
  podeReentrarPelaWaid: () => podeReentrar(),
  reservarReentradaPelaWaid: () => reservar(),
}));
vi.mock('@shared/onboarding/OnboardingGate', () => ({
  OnboardingGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
const getMe = vi.fn();
vi.mock('../../../calculadoras-app/src/api/auth', () => ({ getMe: () => getMe() }));
vi.mock('../../../calculadoras-app/src/calculators', () => ({}));
vi.mock('../../../calculadoras-app/src/pages/EmbedAuthPage', () => ({
  EmbedAuthPage: () => <div>EMBED-AUTH</div>,
}));
vi.mock('../../../calculadoras-app/src/pages/CalculatorsListPage', () => ({
  CalculatorsListPage: () => <div>LISTA</div>,
}));
vi.mock('../../../calculadoras-app/src/pages/PreventPage', () => ({
  PreventPage: () => <div>PREVENT</div>,
}));

const { default: App } = await import('../../../calculadoras-app/src/App');

function montar(caminho: string) {
  const cliente = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={cliente}>
      <MemoryRouter initialEntries={[caminho]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  podeReentrar.mockReset().mockReturnValue(true);
  reservar.mockReset().mockReturnValue(true);
  getMe.mockReset().mockRejectedValue(new Error('401'));
});

it('dentro da Waid e sem token, vai direto ao handshake sem consultar /auth/me', async () => {
  montar('/calculadoras/prevent');

  expect(await screen.findByText('EMBED-AUTH')).toBeInTheDocument();
  expect(getMe).not.toHaveBeenCalled();
  // Volta para a calculadora pedida depois de entrar (`destinoAposEntrar`).
  expect(sessionStorage.getItem('calc360_destino')).toBe('/calculadoras/prevent');
});

it('fora da Waid continua tentando a sessão do cookie', async () => {
  podeReentrar.mockReturnValue(false);
  getMe.mockResolvedValue({ id: 'u1' });

  montar('/');

  expect(await screen.findByText('LISTA')).toBeInTheDocument();
  expect(getMe).toHaveBeenCalled();
});

it('com a trava de reentrada ativa, não volta ao handshake (evita laço)', async () => {
  // Dentro da Waid, mas o handshake acabou de falhar: `podeReentrarPelaWaid`
  // é falso, e o caminho é o do cookie, como antes.
  podeReentrar.mockReturnValue(false);
  getMe.mockResolvedValue({ id: 'u1' });

  montar('/');

  expect(await screen.findByText('LISTA')).toBeInTheDocument();
  expect(getMe).toHaveBeenCalled();
});

it('enquanto confere a sessão, mostra a mesma tela de espera dos outros apps', async () => {
  // Antes era um "Carregando…" só em texto: o spinner do index.html sumia e
  // no lugar aparecia o texto sozinho.
  podeReentrar.mockReturnValue(false);
  getMe.mockReturnValue(new Promise(() => {}));

  montar('/');

  const espera = await screen.findByRole('status');
  expect(espera).toHaveTextContent('Carregando…');
});
