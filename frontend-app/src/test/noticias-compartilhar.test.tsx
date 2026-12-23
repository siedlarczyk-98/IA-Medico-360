/**
 * Compartilhar do Radar (S6): a folha do celular só abre logo depois do toque
 * (no iPhone, sem nenhum `await` no meio). A imagem tem de estar pronta ANTES
 * do toque, e o `share` sai no próprio clique. No app da Waid (WebView, sem
 * folha) o botão vira link para a página de compartilhar no navegador.
 */
import { act, fireEvent, render, screen } from '@testing-library/react';

vi.mock('html-to-image', () => ({
  toBlob: vi.fn(async () => new Blob(['png'], { type: 'image/png' })),
}));
vi.mock('@shared/onboarding/api', () => ({ buscarPerfil: vi.fn(async () => null) }));
const pedirLinkDeCompartilhar = vi.fn(async () => ({ token: 'tok123' }));
const buscarCompartilhamento = vi.fn();
vi.mock('../../../noticias-app/src/api/news', () => ({
  pedirLinkDeCompartilhar: (...a: unknown[]) => pedirLinkDeCompartilhar(...(a as [])),
  buscarCompartilhamento: (...a: unknown[]) => buscarCompartilhamento(...a),
}));

const { default: Compartilhar } = await import('../../../noticias-app/src/radar/Compartilhar');
const { default: PaginaCompartilhar } = await import('../../../noticias-app/src/radar/PaginaCompartilhar');
const { notaDoFeed } = await import('../../../noticias-app/src/radar/dados');

const artigo = {
  id: 7,
  journal_slug: 'lancet',
  rewritten_title: 'Destaque 7',
  source_url: null,
  published_date: null,
  visible_at: '2026-12-21T14:00:00Z',
  card: null,
};
const nota = notaDoFeed({ ...artigo, resumo: 'Primeira frase.', temas: [], palavras: [], preenchimento: false, score: 0.5 } as never);

const share = vi.fn(() => Promise.resolve());
const writeText = vi.fn(() => Promise.resolve());

beforeEach(() => {
  // Só o `blob()`: um `Response` do Node com um Blob do jsdom dentro quebra no
  // FileReader do jsdom em algumas versões do Node (a da CI).
  vi.stubGlobal('fetch', vi.fn(async () => ({ blob: async () => new Blob(['fonte']) })));
  share.mockClear();
  writeText.mockClear();
  Object.assign(navigator, { share, canShare: () => true, clipboard: { writeText } });
  delete (window as { ReactNativeWebView?: unknown }).ReactNativeWebView;
});

it('no WhatsApp vai só texto: o resumo e o link, por wa.me, sem imagem', async () => {
  // Também dentro do app da Waid: wa.me é outro domínio, a WebView abre.
  (window as { ReactNativeWebView?: unknown }).ReactNativeWebView = {};
  render(<Compartilhar nota={nota} temaInicial="noite" aoFechar={() => {}} aoAvisar={() => {}} />);

  const link = screen.getByRole('link', { name: 'Compartilhar no WhatsApp' });
  const href = new URL(link.getAttribute('href') ?? '');
  expect(href.origin).toBe('https://wa.me');
  const texto = href.searchParams.get('text') ?? '';
  expect(texto).toContain('Destaque 7');
  expect(texto).toContain(`${window.location.origin}/artigo/7`);
  expect(screen.queryByRole('button', { name: /Cor do card/ })).not.toBeInTheDocument();
  expect(share).not.toHaveBeenCalled();
});

it('no Feed a imagem fica pronta antes do toque, o share sai no próprio clique e a legenda vai copiada', async () => {
  const aoAvisar = vi.fn();
  render(<Compartilhar nota={nota} temaInicial="noite" aoFechar={() => {}} aoAvisar={aoAvisar} />);

  fireEvent.click(screen.getByRole('button', { name: /^Feed$/ }));
  fireEvent.click(await screen.findByRole('button', { name: 'Compartilhar no Feed' }, { timeout: 2000 }));

  // Síncrono: nada de esperar a imagem entre o toque e o share.
  expect(share).toHaveBeenCalledTimes(1);
  const [dados] = share.mock.calls[0] as unknown as [ShareData];
  expect(dados.files?.[0].name).toBe('radar-360-7.png');
  expect(dados.text).toBeUndefined();
  expect(writeText).toHaveBeenCalledWith(expect.stringContaining('Destaque 7'));
  await act(async () => {});
  expect(aoAvisar).toHaveBeenCalledWith('Legenda copiada: é só colar no post.');
});

it('no Stories vai copiado o link do Radar, e a imagem é refeita no formato 9:16', async () => {
  render(<Compartilhar nota={nota} temaInicial="noite" aoFechar={() => {}} aoAvisar={() => {}} />);

  fireEvent.click(screen.getByRole('button', { name: /^Stories$/ }));
  expect(screen.getByRole('button', { name: /Preparando a imagem/ })).toBeDisabled();
  expect(screen.getByText('O link vai copiado, é só colar na figurinha')).toBeInTheDocument();

  fireEvent.click(await screen.findByRole('button', { name: 'Compartilhar no Stories' }, { timeout: 2000 }));
  expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/artigo/7`);
});

it('no app da Waid (WebView) o botão é um link para a página no navegador', async () => {
  (window as { ReactNativeWebView?: unknown }).ReactNativeWebView = {};
  render(<Compartilhar nota={nota} temaInicial="menta" aoFechar={() => {}} aoAvisar={() => {}} />);

  fireEvent.click(screen.getByRole('button', { name: /^Feed$/ }));
  const link = await screen.findByRole('link', { name: 'Compartilhar no Feed' });
  const href = new URL(link.getAttribute('href') ?? '');
  // Pelo domínio da API: link para o domínio do próprio Radar a WebView não abre.
  expect(href.pathname).toBe('/api/v1/news/compartilhar/tok123/abrir');
  const escolhas = new URLSearchParams(href.hash.slice(1));
  expect(escolhas.get('d')).toBe('feed');
  expect(escolhas.get('t')).toBe('menta');
  expect(link).toHaveAttribute('target', '_blank');
  expect(share).not.toHaveBeenCalled();
});

it('a página no navegador abre com as escolhas feitas no app', async () => {
  buscarCompartilhamento.mockResolvedValue({ ...artigo, assunto: 'Infectologia' });
  window.history.pushState({}, '', '/compartilhar/tok123#d=feed&t=claro&a=1&n=Dra.%20Teste&c=CRM-SP%201');

  render(<PaginaCompartilhar />);

  // Um passo só: as escolhas vieram do app, sobra o card e o botão.
  expect(await screen.findByText('Seu card está pronto')).toBeInTheDocument();
  expect(buscarCompartilhamento).toHaveBeenCalledWith('tok123');
  expect(screen.getAllByText('Dra. Teste').length).toBeGreaterThan(0);
  expect(screen.getAllByText('Infectologia').length).toBeGreaterThan(0);
  expect(document.querySelector('.rn-pvb .rn-claro')).not.toBeNull();
  expect(screen.queryByRole('button', { name: /^Feed$/ })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Cor do card/ })).not.toBeInTheDocument();
  expect(await screen.findByRole('button', { name: 'Compartilhar no Feed' }, { timeout: 2000 })).toBeEnabled();
});
