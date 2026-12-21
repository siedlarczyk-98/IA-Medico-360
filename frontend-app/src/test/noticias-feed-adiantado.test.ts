/**
 * C24 (plano-correcoes-2): o Radar buscava os temas do médico, esperava, e só
 * então montava o feed e pedia os destaques. Agora a primeira página do feed
 * sai junto com os temas (`adiantarFeed`), e o feed reaproveita essa busca.
 */
vi.mock('../../../noticias-app/src/lib/auth', () => ({
  getToken: () => 'token',
  sessaoExpirou: vi.fn(),
}));

const fetchFalso = vi.fn();

async function carregar() {
  vi.resetModules();
  return import('../../../noticias-app/src/api/news');
}

function resposta(corpo: unknown) {
  return Promise.resolve(new Response(JSON.stringify(corpo), { status: 200 }));
}

const FEED = { itens: [], motivo_vazio: null };

beforeEach(() => {
  vi.useRealTimers();
  fetchFalso.mockReset().mockImplementation(() => resposta(FEED));
  vi.stubGlobal('fetch', fetchFalso);
});

afterEach(() => vi.unstubAllGlobals());

const pedidosDoFeed = () =>
  fetchFalso.mock.calls.filter(([url]) => String(url).includes('/news/highlights'));

it('a primeira página do feed reaproveita a busca adiantada', async () => {
  const api = await carregar();

  api.adiantarFeed();
  expect(pedidosDoFeed()).toHaveLength(1);

  await api.buscarFeed(30, false);
  expect(pedidosDoFeed()).toHaveLength(1);
});

it('a busca adiantada vale uma vez só', async () => {
  const api = await carregar();
  api.adiantarFeed();

  await api.buscarFeed(30, false);
  await api.buscarFeed(30, false);

  expect(pedidosDoFeed()).toHaveLength(2);
});

it('outra página ou "Tudo" não usam a busca adiantada', async () => {
  const api = await carregar();
  api.adiantarFeed();

  await api.buscarFeed(60, false);
  await api.buscarFeed(30, true);

  expect(pedidosDoFeed()).toHaveLength(3);
});

it('salvar os temas descarta a busca adiantada, que já não vale', async () => {
  const api = await carregar();
  fetchFalso.mockImplementation((url: string) =>
    resposta(String(url).includes('/me/topics') ? { topic_ids: [] } : FEED));
  api.adiantarFeed();

  await api.salvarMeusTemas(['obesidade']);
  await api.buscarFeed(30, false);

  expect(pedidosDoFeed()).toHaveLength(2);
});

it('passados 30 s a busca adiantada é velha demais e não é usada', async () => {
  vi.useFakeTimers({ toFake: ['Date'] });
  const api = await carregar();
  api.adiantarFeed();

  vi.setSystemTime(Date.now() + 31_000);
  await api.buscarFeed(30, false);

  expect(pedidosDoFeed()).toHaveLength(2);
});

it('falha na busca adiantada não vira rejeição solta', async () => {
  const api = await carregar();
  fetchFalso.mockImplementation(() => Promise.reject(new Error('rede')));
  const soltas: unknown[] = [];
  const ouvir = (e: unknown) => soltas.push(e);
  process.on('unhandledRejection', ouvir);

  api.adiantarFeed();
  await new Promise(r => setTimeout(r, 0));

  process.off('unhandledRejection', ouvir);
  expect(soltas).toHaveLength(0);
  await expect(api.buscarFeed(30, false)).rejects.toThrow('rede');
});
