/**
 * C24 (plano-correcoes-2): no aplicativo da Waid (sem iframe, com a ponte
 * nativa) o Radar esperava o handshake inteiro, até 30 s, mesmo com uma sessão
 * válida guardada no aparelho. Fora de iframe essa sessão já era aceita depois
 * do handshake; agora entra na hora, e o handshake segue em segundo plano.
 *
 * Dentro de iframe nada muda: a sessão guardada pode ser de quem usou a
 * máquina antes e só vale depois que a Waid disser quem é o médico.
 */
import { act, render, screen, waitFor } from '@testing-library/react';

type Opcoes = { aoAutenticar: (r: { access_token: string }) => void };
let opcoesDoHandshake: Opcoes | null = null;
const emIframe = vi.fn();
const estadoDoHandshake = vi.fn();
vi.mock('@shared/embed/identidade', () => ({
  montarOrigensWaid: (o: string) => [o],
  temIframe: () => emIframe(),
  useIdentidadeWaid: (opcoes: Opcoes) => {
    opcoesDoHandshake = opcoes;
    return estadoDoHandshake();
  },
}));
vi.mock('@shared/embed/sessao', () => ({
  useSessaoViva: () => {},
  hospedadoNaWaid: () => true,
  reservarReentradaPelaWaid: () => true,
}));
vi.mock('@shared/embed/LoginOtp', () => ({
  LoginOtp: ({ aviso }: { aviso: string }) => <div>LOGIN: {aviso}</div>,
}));
vi.mock('@shared/onboarding/OnboardingGate', () => ({
  OnboardingGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
const buscarMeusTemas = vi.fn();
const adiantarFeed = vi.fn();
vi.mock('../../../noticias-app/src/api/news', () => ({
  buscarMeusTemas: () => buscarMeusTemas(),
  adiantarFeed: () => adiantarFeed(),
}));
vi.mock('../../../noticias-app/src/Rotas', () => ({
  Conteudo: ({ temas, aoEditarTemas }: { temas: unknown; aoEditarTemas: () => void }) => (
    <div>
      {temas ? 'TEMAS' : 'FEED'}
      <button onClick={aoEditarTemas}>editar temas</button>
    </div>
  ),
}));

const { default: App } = await import('../../../noticias-app/src/App');
const auth = await import('../../../noticias-app/src/lib/auth');

function tokenDe(sub: string): string {
  return `a.${btoa(JSON.stringify({ sub, role: 'medico', exp: 9999999999 }))}.c`;
}

beforeEach(() => {
  localStorage.clear();
  opcoesDoHandshake = null;
  emIframe.mockReset().mockReturnValue(false);
  estadoDoHandshake.mockReset().mockReturnValue({ fase: 'pedindo', erro: null });
  buscarMeusTemas.mockReset().mockResolvedValue({ ja_escolheu: true });
  adiantarFeed.mockReset();
});

it('fora de iframe, com sessão válida, abre o feed sem esperar a Waid', async () => {
  auth.setToken(tokenDe('medico-1'));

  render(<App />);

  expect(await screen.findByText('FEED')).toBeInTheDocument();
});

it('pede o feed junto com os temas, e não depois deles', async () => {
  auth.setToken(tokenDe('medico-1'));
  buscarMeusTemas.mockReturnValue(new Promise(() => {}));

  render(<App />);

  // Os temas ainda não voltaram, e a primeira página do feed já saiu.
  await waitFor(() => expect(buscarMeusTemas).toHaveBeenCalled());
  expect(adiantarFeed).toHaveBeenCalledTimes(1);
});

it('depois da Waid confirmar quem é, também pede os dois juntos', async () => {
  emIframe.mockReturnValue(true);
  buscarMeusTemas.mockReturnValue(new Promise(() => {}));
  render(<App />);

  act(() => opcoesDoHandshake!.aoAutenticar({ access_token: tokenDe('medico-1') }));

  await waitFor(() => expect(buscarMeusTemas).toHaveBeenCalled());
  expect(adiantarFeed).toHaveBeenCalledTimes(1);
});

it('dentro de iframe continua esperando a Waid confirmar quem é', async () => {
  emIframe.mockReturnValue(true);
  auth.setToken(tokenDe('medico-1'));

  render(<App />);

  await act(async () => {});
  expect(screen.queryByText('FEED')).toBeNull();
  expect(screen.getByRole('status')).toBeInTheDocument();
  expect(buscarMeusTemas).not.toHaveBeenCalled();
});

it('quando a Waid responde depois com o mesmo médico, só troca o token', async () => {
  auth.setToken(tokenDe('medico-1'));
  render(<App />);
  await screen.findByText('FEED');
  // O médico já foi para a escolha de temas; a resposta da Waid não o tira de lá.
  act(() => screen.getByText('editar temas').click());
  expect(screen.getByText('TEMAS')).toBeInTheDocument();

  const novo = tokenDe('medico-1').replace('.c', '.novo');
  act(() => opcoesDoHandshake!.aoAutenticar({ access_token: novo }));

  expect(auth.getToken()).toBe(novo);
  expect(screen.getByText('TEMAS')).toBeInTheDocument();
  expect(buscarMeusTemas).toHaveBeenCalledTimes(1);
});

it('quando a Waid responde com OUTRO médico, recarrega o conteúdo dele', async () => {
  auth.setToken(tokenDe('medico-1'));
  render(<App />);
  await screen.findByText('FEED');

  act(() => opcoesDoHandshake!.aoAutenticar({ access_token: tokenDe('medico-2') }));

  await waitFor(() => expect(buscarMeusTemas).toHaveBeenCalledTimes(2));
  expect(auth.getTokenPayload()?.sub).toBe('medico-2');
});

it('se a sessão guardada for recusada, volta a esperar a Waid em vez de mostrar erro', async () => {
  auth.setToken(tokenDe('medico-1'));
  buscarMeusTemas.mockRejectedValueOnce(new Error('401'));

  render(<App />);

  await waitFor(() => expect(auth.getToken()).toBeNull());
  expect(screen.getByRole('status')).toBeInTheDocument();
});

it('sem ponte nenhuma, sessão recusada vai para o código por e-mail', async () => {
  // URL direta no navegador: não há quem responda, o handshake já nasce em erro.
  estadoDoHandshake.mockReturnValue({
    fase: 'erro', erro: { tipo: 'sem_iframe', mensagem: 'sem canal' },
  });
  auth.setToken(tokenDe('medico-1'));
  buscarMeusTemas.mockRejectedValueOnce(new Error('401'));

  render(<App />);

  expect(await screen.findByText(/^LOGIN:/)).toBeInTheDocument();
  expect(auth.getToken()).toBeNull();
});
