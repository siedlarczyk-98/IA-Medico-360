/**
 * C16 (plano-correcoes-2): o feed traz os 30 mais recentes e "Carregar mais"
 * pede os seguintes. Mesmo padrão de `noticias-artigo-fora-do-feed.test.tsx`.
 */
import { fireEvent, render, screen } from '@testing-library/react';

const buscarFeed = vi.fn();
vi.mock('../../../noticias-app/src/api/news', () => ({
  buscarFeed: (...a: unknown[]) => buscarFeed(...a),
  buscarArtigo: vi.fn(),
  naoInteressa: vi.fn(),
}));
vi.mock('../../../noticias-app/src/hooks/useFavorites', () => ({
  useFavorites: () => ({ favoriteIds: new Set(), toggleFavorite: vi.fn(), canFavorite: false }),
}));

const { default: HighlightsMagazine } = await import('../../../noticias-app/src/components/HighlightsMagazine');

function destaque(n: number, score = 0.6) {
  return {
    id: n,
    journal_slug: 'jama',
    rewritten_title: `Destaque ${n}`,
    resumo: null,
    source_url: null,
    published_date: '2026-12-01',
    visible_at: new Date(Date.UTC(2026, 11, 20) - n * 3_600_000).toISOString(),
    temas: [],
    palavras: [],
    preenchimento: false,
    score,
  };
}

const feed = (n: number) => ({ itens: Array.from({ length: n }, (_, i) => destaque(i + 1)), motivo_vazio: null });

beforeEach(() => {
  buscarFeed.mockReset();
});

it('com a página cheia, "Carregar mais" pede o dobro e mostra os seguintes', async () => {
  buscarFeed.mockResolvedValueOnce(feed(30)).mockResolvedValueOnce(feed(35));

  render(<HighlightsMagazine aoEditarTemas={() => {}} />);

  fireEvent.click(await screen.findByRole('button', { name: 'Carregar mais' }));

  expect(await screen.findByText('Destaque 35')).toBeInTheDocument();
  expect(buscarFeed).toHaveBeenLastCalledWith(60, false);
  // 35 de 60: acabou, o botão some.
  expect(screen.queryByRole('button', { name: 'Carregar mais' })).not.toBeInTheDocument();
});

it('com menos que uma página não há o que carregar', async () => {
  buscarFeed.mockResolvedValueOnce(feed(12));

  render(<HighlightsMagazine aoEditarTemas={() => {}} />);

  expect(await screen.findByText('Destaque 12')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Carregar mais' })).not.toBeInTheDocument();
});

it('carregar mais não troca a capa', async () => {
  // O 34, que só chega na segunda página, tem score maior que todos da
  // primeira. A capa é escolhida entre os da primeira página: trocar o topo da
  // tela porque o médico pediu mais itens no FIM seria surpresa.
  const primeira = feed(30);
  primeira.itens[4] = destaque(5, 0.9);
  const segunda = feed(35);
  segunda.itens[4] = destaque(5, 0.9);
  segunda.itens[33] = destaque(34, 0.99);
  buscarFeed.mockResolvedValueOnce(primeira).mockResolvedValueOnce(segunda);

  render(<HighlightsMagazine aoEditarTemas={() => {}} />);
  expect(await screen.findByRole('heading', { name: 'Destaque 5' })).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: 'Carregar mais' }));
  expect(await screen.findByText('Destaque 35')).toBeInTheDocument();

  expect(screen.getByRole('heading', { name: 'Destaque 5' })).toBeInTheDocument();
});
