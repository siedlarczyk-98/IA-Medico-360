/**
 * Radar 360 (S1/S4): as notícias de hoje viram stories; preenchimento e dias
 * anteriores ficam só na lista. Mesmo padrão dos outros testes do noticias-app.
 */
import { fireEvent, render, screen } from '@testing-library/react';

const buscarFeed = vi.fn();
vi.mock('../../../noticias-app/src/api/news', () => ({
  buscarFeed: (...a: unknown[]) => buscarFeed(...a),
  buscarArtigo: vi.fn(() => new Promise(() => {})),
}));
vi.mock('../../../noticias-app/src/hooks/useFavorites', () => ({
  useFavorites: () => ({ favoriteIds: new Set(), toggleFavorite: vi.fn(), canFavorite: false }),
}));

const { default: Radar } = await import('../../../noticias-app/src/radar/Radar');

const agora = new Date().toISOString();
function destaque(id: number, extra: Record<string, unknown> = {}) {
  return {
    id,
    journal_slug: 'lancet',
    rewritten_title: `Destaque ${id}`,
    resumo: 'Primeira frase. Segunda frase.',
    source_url: null,
    published_date: null,
    visible_at: agora,
    temas: [],
    palavras: [],
    preenchimento: false,
    score: 0.5,
    card: null,
    ...extra,
  };
}

beforeEach(() => {
  localStorage.clear();
  buscarFeed.mockReset();
});

it('as de hoje viram stories e o preenchimento só aparece na lista', async () => {
  buscarFeed.mockResolvedValue({
    itens: [destaque(1), destaque(2), destaque(3, { preenchimento: true })],
    motivo_vazio: null,
  });

  render(<Radar aoEditarTemas={() => {}} />);

  expect(await screen.findByText('1 de 2')).toBeInTheDocument();
  expect(screen.getAllByRole('button', { name: /^Notícia \d de 2$/ })).toHaveLength(2);

  fireEvent.click(screen.getByRole('button', { name: 'Ver lista' }));
  expect(screen.getByText('Em dia')).toBeInTheDocument();
  expect(screen.getByText('Fora dos seus temas')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Escolher temas' })).toBeInTheDocument();
});

it('sem nada hoje, abre na lista com "Nada novo hoje"', async () => {
  buscarFeed.mockResolvedValue({
    itens: [destaque(1, { visible_at: '2026-01-05T10:00:00Z' })],
    motivo_vazio: null,
  });

  render(<Radar aoEditarTemas={() => {}} />);

  expect(await screen.findByText('Nada novo hoje')).toBeInTheDocument();
  expect(screen.getByText('Destaque 1')).toBeInTheDocument();
});

it('ler marca como lida e voltar leva de novo ao Radar', async () => {
  buscarFeed.mockResolvedValue({ itens: [destaque(1)], motivo_vazio: null });

  render(<Radar aoEditarTemas={() => {}} />);

  fireEvent.click(await screen.findByRole('button', { name: 'Ler' }));
  expect(screen.getByRole('heading', { level: 1, name: 'Destaque 1' })).toBeInTheDocument();
  expect(JSON.parse(localStorage.getItem('radar.lidas') ?? '[]')).toEqual([1]);

  fireEvent.click(screen.getByRole('button', { name: 'Voltar' }));
  expect(await screen.findByText('1 notícia')).toBeInTheDocument();
});
