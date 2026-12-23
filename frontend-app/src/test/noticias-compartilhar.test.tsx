/**
 * Compartilhar do Radar (S6): a folha do celular só abre logo depois do toque
 * (no iPhone, sem nenhum `await` no meio). A imagem tem de estar pronta ANTES
 * do toque, e o `share` sai no próprio clique.
 */
import { act, fireEvent, render, screen } from '@testing-library/react';

vi.mock('html-to-image', () => ({
  toBlob: vi.fn(async () => new Blob(['png'], { type: 'image/png' })),
}));
vi.mock('@shared/onboarding/api', () => ({ buscarPerfil: vi.fn(async () => null) }));

const { default: Compartilhar } = await import('../../../noticias-app/src/radar/Compartilhar');
const { notaDoFeed } = await import('../../../noticias-app/src/radar/dados');

const nota = notaDoFeed({
  id: 7,
  journal_slug: 'lancet',
  rewritten_title: 'Destaque 7',
  resumo: 'Primeira frase.',
  source_url: null,
  published_date: null,
  visible_at: '2026-12-21T14:00:00Z',
  temas: [],
  palavras: [],
  preenchimento: false,
  score: 0.5,
  card: null,
} as never);

const share = vi.fn(() => Promise.resolve());
const writeText = vi.fn(() => Promise.resolve());

beforeEach(() => {
  // A fonte embutida na imagem: o jsdom não busca o arquivo.
  // Só o `blob()`: um `Response` do Node com um Blob do jsdom dentro quebra no
  // FileReader do jsdom em algumas versões do Node (a da CI).
  vi.stubGlobal('fetch', vi.fn(async () => ({ blob: async () => new Blob(['fonte']) })));
  share.mockClear();
  writeText.mockClear();
  Object.assign(navigator, { share, canShare: () => true, clipboard: { writeText } });
});

it('a imagem fica pronta antes do toque e o share sai no próprio clique', async () => {
  const aoAvisar = vi.fn();
  render(<Compartilhar nota={nota} temaInicial="noite" aoFechar={() => {}} aoAvisar={aoAvisar} />);

  const botao = await screen.findByRole('button', { name: 'Compartilhar' }, { timeout: 2000 });
  expect(botao).toBeEnabled();

  fireEvent.click(botao);
  // Síncrono: nada de esperar a imagem entre o toque e o share.
  expect(share).toHaveBeenCalledTimes(1);
  const [dados] = share.mock.calls[0] as unknown as [ShareData];
  expect(dados.files?.[0].name).toBe('radar-360-7.png');
  // O Instagram ignora o texto: a legenda vai copiada.
  expect(dados.text).toBeUndefined();
  expect(writeText).toHaveBeenCalledWith(expect.stringContaining('Destaque 7'));

  await act(async () => {});
  expect(aoAvisar).toHaveBeenCalledWith('Legenda copiada: é só colar no post.');
});

it('trocar o formato prepara a imagem de novo antes de liberar o botão', async () => {
  render(<Compartilhar nota={nota} temaInicial="noite" aoFechar={() => {}} aoAvisar={() => {}} />);
  await screen.findByRole('button', { name: 'Compartilhar' }, { timeout: 2000 });

  fireEvent.click(screen.getByRole('button', { name: /Stories/ }));
  expect(screen.getByRole('button', { name: /Preparando a imagem/ })).toBeDisabled();
  expect(await screen.findByRole('button', { name: 'Compartilhar' }, { timeout: 2000 })).toBeEnabled();
});
