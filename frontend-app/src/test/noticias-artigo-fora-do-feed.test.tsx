/**
 * C12 (plano-correcoes-2): `/artigo/:id` abre o destaque mesmo fora do feed.
 *
 * O feed traz só os 30 mais recentes; o link de um digest antigo caía no feed
 * genérico sem dizer nada. Mesmo padrão de `noticias-preferencias.test.tsx`:
 * importa o `noticias-app` por caminho, com a API trocada por dublês.
 */
import { render, screen } from '@testing-library/react';

const buscarFeed = vi.fn();
const buscarArtigo = vi.fn();
vi.mock('../../../noticias-app/src/api/news', () => ({
  buscarFeed: (...a: unknown[]) => buscarFeed(...a),
  buscarArtigo: (...a: unknown[]) => buscarArtigo(...a),
  naoInteressa: vi.fn(),
}));
vi.mock('../../../noticias-app/src/hooks/useFavorites', () => ({
  useFavorites: () => ({ favoriteIds: new Set(), toggleFavorite: vi.fn(), canFavorite: false }),
}));

const { default: HighlightsMagazine } = await import('../../../noticias-app/src/components/HighlightsMagazine');

const destaqueDoFeed = {
  id: 1,
  journal_slug: 'jama',
  rewritten_title: 'Destaque que está no feed',
  resumo: 'Resumo',
  source_url: null,
  published_date: '2026-12-20',
  visible_at: '2026-12-20T10:00:00Z',
  temas: [],
  palavras: [],
  preenchimento: false,
  score: 0.9,
};

beforeEach(() => {
  buscarFeed.mockResolvedValue({ itens: [destaqueDoFeed], motivo_vazio: null });
  buscarArtigo.mockReset();
});

it('artigo fora do feed é buscado pelo id e abre no modal', async () => {
  buscarArtigo.mockResolvedValue({
    id: 999,
    journal_slug: 'lancet',
    rewritten_title: 'Destaque de um digest antigo',
    rewritten_body: '<p>Corpo do destaque</p>',
    source_url: null,
    doi: null,
    authors: null,
    published_date: '2026-11-02',
    visible_at: '2026-11-02T10:00:00Z',
  });

  render(<HighlightsMagazine aoEditarTemas={() => {}} artigoInicial={999} />);

  expect(await screen.findByRole('heading', { name: 'Destaque de um digest antigo' })).toBeInTheDocument();
  expect(buscarArtigo).toHaveBeenCalledWith(999);
});

it('artigo que não existe mostra "não encontrado" em vez do feed calado', async () => {
  buscarArtigo.mockRejectedValue(new Error('Erro 404'));

  render(<HighlightsMagazine aoEditarTemas={() => {}} artigoInicial={424242} />);

  expect(await screen.findByText('Destaque não encontrado')).toBeInTheDocument();
});

it('artigo que já está no feed não gera busca extra', async () => {
  buscarArtigo.mockResolvedValue({ ...destaqueDoFeed, rewritten_body: '<p>x</p>', doi: null, authors: null });

  render(<HighlightsMagazine aoEditarTemas={() => {}} artigoInicial={1} />);

  // O título também está no card de capa; o botão "Fechar" é só do modal.
  expect(await screen.findByLabelText('Fechar')).toBeInTheDocument();
  expect(await screen.findByText('x')).toBeInTheDocument();
  // A única busca é a do corpo, feita pelo modal ao abrir.
  expect(buscarArtigo).toHaveBeenCalledTimes(1);
});

it('o modal mostra autores e DOI do artigo original (C17)', async () => {
  buscarArtigo.mockResolvedValue({
    ...destaqueDoFeed,
    rewritten_body: '<p>Corpo</p>',
    doi: '10.1000/xyz',
    authors: 'Ana Silva; Bruno Costa; Carla Dias; Davi Lima',
  });

  render(<HighlightsMagazine aoEditarTemas={() => {}} artigoInicial={1} />);

  expect(await screen.findByText('Ana Silva, Bruno Costa, Carla Dias et al.')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: /10\.1000\/xyz/ })).toHaveAttribute('href', 'https://doi.org/10.1000/xyz');
});

it('sem autores nem DOI o modal não mostra linha vazia', async () => {
  buscarArtigo.mockResolvedValue({ ...destaqueDoFeed, rewritten_body: '<p>Corpo</p>', doi: null, authors: null });

  render(<HighlightsMagazine aoEditarTemas={() => {}} artigoInicial={1} />);

  expect(await screen.findByText('Corpo')).toBeInTheDocument();
  expect(screen.queryByText(/DOI/)).not.toBeInTheDocument();
});
