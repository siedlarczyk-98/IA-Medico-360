/**
 * As invariantes do chat, testadas SEM casca nenhuma.
 *
 * Os testes `App.*` verificam o mesmo pela tela de desktop. Estes existem para
 * que a casca mobile não precise provar tudo de novo: se o controller garante,
 * qualquer casca que só o consuma herda a garantia. Cada caso aqui é um bug que
 * já aconteceu em produção.
 */
import type { ReactNode } from 'react';
import { act, renderHook, waitFor } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';

import { getConversation } from '../api/conversations';
import { ErroDeApi } from '../api/erros';
import { streamQuery, type Message, type StreamEvent } from '../api/orquestrador';
import { makeQueryClient, streamComEsperaAntesDoDone, streamEmLote, tokensEDone, tokensTextDoneEDone } from '../test/utils';
import { useChatController } from './useChatController';
import { lerRascunho, reiniciarRascunho } from './rascunho';

vi.mock('../api/conversations', () => ({
  listConversations: vi.fn(async () => []),
  getConversation: vi.fn(),
}));

vi.mock('../api/orquestrador', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/orquestrador')>()),
  streamQuery: vi.fn(),
}));

const streamQueryMock = vi.mocked(streamQuery);
const getConversationMock = vi.mocked(getConversation);

function montar() {
  const queryClient = makeQueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  return renderHook(() => useChatController(), { wrapper });
}

const respostas = (msgs: Message[]) => msgs.filter(m => m.role === 'assistant');

beforeEach(() => {
  vi.clearAllMocks();
});

describe('useChatController', () => {
  it('discutir o caso leva a pergunta ao Raciocínio Clínico, pronta para o paciente', () => {
    reiniciarRascunho();
    const { result } = montar();

    act(() => result.current.discutirCaso('Dose de dipirona em gotas para criança de 20 kg'));

    expect(result.current.selectedMode).toBe('CLINICAL_REASONING');
    expect(lerRascunho().texto).toBe('Dose de dipirona em gotas para criança de 20 kg\n\nPaciente: ');
    expect(streamQueryMock).not.toHaveBeenCalled(); // o médico completa o caso antes de enviar
  });

  it('tokens em lote viram UMA resposta, com o texto inteiro e o modo', async () => {
    streamQueryMock.mockImplementation(() => streamEmLote(tokensEDone(['Segue', ' um', ' modelo.'])));
    const { result } = montar();

    act(() => result.current.sendMessage('anamnese'));

    await waitFor(() => expect(result.current.streaming).toBe(false));
    const r = respostas(result.current.messages);
    expect(r).toHaveLength(1);
    expect(r[0].content).toBe('Segue um modelo.');
    expect(r[0].mode).toBe('produtividade');
  });

  it('pergunta enviada entre text_done e done NÃO apaga a resposta anterior', async () => {
    const primeiro = streamComEsperaAntesDoDone(tokensTextDoneEDone(['Primeira resposta.']));
    streamQueryMock
      .mockImplementationOnce(() => primeiro.gerador())
      .mockImplementationOnce(() => streamEmLote(tokensEDone(['Segunda resposta.'])));
    const { result } = montar();

    act(() => result.current.sendMessage('um'));
    // text_done chegou: campo liberado, `done` ainda pendente.
    await waitFor(() => expect(result.current.streaming).toBe(false));
    expect(result.current.sendBlocked).toBe(false);

    act(() => result.current.sendMessage('dois'));
    await act(async () => { primeiro.liberar(); });

    await waitFor(() => expect(respostas(result.current.messages)).toHaveLength(2));
    expect(respostas(result.current.messages).map(m => m.content))
      .toEqual(['Primeira resposta.', 'Segunda resposta.']);
    // E a segunda foi na MESMA conversa: o text_done fixou o id antes do done.
    expect(streamQueryMock.mock.calls[1][0]).toMatchObject({ conversation_id: 'conv-1' });
  });

  it('o finally de um stream abortado não desliga o streaming do novo', async () => {
    // O primeiro stream fica pendurado até ser abortado.
    streamQueryMock.mockImplementationOnce((_p, signal) => (async function* (): AsyncGenerator<StreamEvent> {
      yield { type: 'token', text: 'parcial' };
      await new Promise((_r, rej) => signal?.addEventListener('abort', () =>
        rej(Object.assign(new Error('abort'), { name: 'AbortError' }))));
    })());
    const segundo = streamComEsperaAntesDoDone([{ type: 'token', text: 'nova' }, ...tokensEDone([])]);
    streamQueryMock.mockImplementationOnce(() => segundo.gerador());
    const { result } = montar();

    act(() => result.current.sendMessage('um'));
    await waitFor(() => expect(respostas(result.current.messages)).toHaveLength(1));

    act(() => result.current.sendMessage('dois'));
    await waitFor(() => expect(streamQueryMock).toHaveBeenCalledTimes(2));

    // O `finally` do primeiro já rodou; o segundo ainda está no ar.
    expect(result.current.streaming).toBe(true);
    // E a parcial do stream abortado saiu da tela.
    expect(result.current.messages.some(m => m.content === 'parcial')).toBe(false);

    await act(async () => { segundo.liberar(); });
    await waitFor(() => expect(result.current.streaming).toBe(false));
  });

  it('corrida: a conversa do ÚLTIMO clique ganha, mesmo respondendo antes', async () => {
    let liberarA!: () => void;
    getConversationMock
      .mockImplementationOnce(() => new Promise(r => { liberarA = () => r({
        id: 'A', title: 'A', feature: 'ORQUESTRADOR', folder_name: null,
        messages: [{ role: 'user', content: 'pergunta A' }],
      } as never); }))
      .mockImplementationOnce(async () => ({
        id: 'B', title: 'B', feature: 'ORQUESTRADOR', folder_name: null,
        messages: [{ role: 'user', content: 'pergunta B' }],
      } as never));
    const { result } = montar();

    act(() => { void result.current.handleSelectConversation('A'); });
    act(() => { void result.current.handleSelectConversation('B'); });
    await waitFor(() => expect(result.current.carregandoConversa).toBe(false));
    await act(async () => { liberarA(); });

    expect(result.current.activeConvId).toBe('B');
    expect(result.current.messages.map(m => m.content)).toEqual(['pergunta B']);
  });

  it('erro do stream vira o aviso na tela, sem refazer a pergunta em outra rota (C32)', async () => {
    // O `unsupported_mode` fazia o chat refazer a pergunta inteira em
    // `/orquestrador/query`. O stream atende todos os modos, os de farmácia
    // inclusive, e a rota foi aposentada: qualquer erro só é mostrado.
    streamQueryMock.mockImplementation(() => streamEmLote([
      { type: 'error', status: 'unsupported_mode', message: 'Modo indisponível agora.' },
    ]));
    const fetchEspiao = vi.spyOn(globalThis, 'fetch');
    const { result } = montar();

    act(() => result.current.sendMessage('bula do rivotril'));
    await waitFor(() => expect(result.current.streaming).toBe(false));

    expect(respostas(result.current.messages).map(m => m.content)).toEqual(['⚠️ Modo indisponível agora.']);
    expect(streamQueryMock).toHaveBeenCalledTimes(1);
    expect(fetchEspiao).not.toHaveBeenCalled();
    fetchEspiao.mockRestore();
  });

  it('as ações devolvidas são estáveis entre renders (o memo da Sidebar depende)', async () => {
    streamQueryMock.mockImplementation(() => streamEmLote(tokensEDone(['ok'])));
    const { result } = montar();
    const antes = result.current;

    act(() => result.current.sendMessage('x'));
    await waitFor(() => expect(result.current.streaming).toBe(false));

    expect(result.current.handleNew).toBe(antes.handleNew);
    expect(result.current.handleSelectConversation).toBe(antes.handleSelectConversation);
    expect(result.current.handleStop).toBe(antes.handleStop);
  });
});

describe('cache de conversa ao alternar (C47)', () => {
  const conversa = (id: string, conteudos: string[]) => ({
    id, title: id, feature: 'ORQUESTRADOR', folder_name: id === 'A' ? 'Pasta A' : null,
    messages: conteudos.map((content, i) => ({ role: i % 2 === 0 ? 'user' : 'assistant', content })),
  }) as never;

  /** getConversation que só responde quando o teste mandar. */
  function respostaPendente() {
    let liberar!: (valor: unknown) => void;
    let falhar!: (erro: unknown) => void;
    const promessa = new Promise((ok, erro) => { liberar = ok; falhar = erro; });
    return { promessa: promessa as never, liberar, falhar };
  }

  async function abrirAeDepoisB(result: { current: ReturnType<typeof useChatController> }) {
    getConversationMock
      .mockResolvedValueOnce(conversa('A', ['pergunta A', 'resposta A']))
      .mockResolvedValueOnce(conversa('B', ['pergunta B']));
    await act(async () => { await result.current.handleSelectConversation('A'); });
    await act(async () => { await result.current.handleSelectConversation('B'); });
    expect(result.current.messages.map(m => m.content)).toEqual(['pergunta B']);
  }

  it('reabrir uma conversa já vista mostra as mensagens na hora, sem esperar a rede', async () => {
    const { result } = montar();
    await abrirAeDepoisB(result);

    const pendente = respostaPendente();
    getConversationMock.mockReturnValueOnce(pendente.promessa);
    act(() => { void result.current.handleSelectConversation('A'); });

    expect(result.current.messages.map(m => m.content)).toEqual(['pergunta A', 'resposta A']);
    expect(result.current.carregandoConversa).toBe(false);
    expect(result.current.sendBlocked).toBe(false);
    expect(result.current.activeFolderName).toBe('Pasta A');

    // A rede responde depois, com o que mudou no servidor: a tela atualiza.
    await act(async () => { pendente.liberar(conversa('A', ['pergunta A', 'resposta A', 'mais uma'])); });
    expect(result.current.messages.map(m => m.content)).toEqual(['pergunta A', 'resposta A', 'mais uma']);
  });

  it('pergunta enviada enquanto a conversa revalida NÃO é apagada pela resposta da rede', async () => {
    streamQueryMock.mockImplementation(() => streamEmLote(tokensEDone(['Nova resposta.'], { conversation_id: 'A' })));
    const { result } = montar();
    await abrirAeDepoisB(result);

    const pendente = respostaPendente();
    getConversationMock.mockReturnValueOnce(pendente.promessa);
    act(() => { void result.current.handleSelectConversation('A'); });
    act(() => result.current.sendMessage('nova pergunta'));
    await waitFor(() => expect(result.current.streaming).toBe(false));

    await act(async () => { pendente.liberar(conversa('A', ['pergunta A', 'resposta A'])); });
    expect(result.current.messages.map(m => m.content))
      .toEqual(['pergunta A', 'resposta A', 'nova pergunta', 'Nova resposta.']);
    expect(streamQueryMock.mock.calls[0][0]).toMatchObject({ conversation_id: 'A' });
  });

  it('a conversa guarda o que foi conversado nela antes de o médico sair', async () => {
    streamQueryMock.mockImplementation(() => streamEmLote(tokensEDone(['Nova resposta.'], { conversation_id: 'A' })));
    getConversationMock.mockResolvedValueOnce(conversa('A', ['pergunta A', 'resposta A']));
    const { result } = montar();
    await act(async () => { await result.current.handleSelectConversation('A'); });
    act(() => result.current.sendMessage('nova pergunta'));
    await waitFor(() => expect(result.current.streaming).toBe(false));

    getConversationMock.mockResolvedValueOnce(conversa('B', ['pergunta B']));
    await act(async () => { await result.current.handleSelectConversation('B'); });

    const pendente = respostaPendente();
    getConversationMock.mockReturnValueOnce(pendente.promessa);
    act(() => { void result.current.handleSelectConversation('A'); });
    expect(result.current.messages.map(m => m.content))
      .toEqual(['pergunta A', 'resposta A', 'nova pergunta', 'Nova resposta.']);
  });

  it('falha de rede na revalidação mantém a conversa da memória na tela', async () => {
    const { result } = montar();
    await abrirAeDepoisB(result);

    const pendente = respostaPendente();
    getConversationMock.mockReturnValueOnce(pendente.promessa);
    act(() => { void result.current.handleSelectConversation('A'); });
    await act(async () => { pendente.falhar(new ErroDeApi(503, 'fora')); });

    expect(result.current.activeConvId).toBe('A');
    expect(result.current.messages.map(m => m.content)).toEqual(['pergunta A', 'resposta A']);
  });

  it('conversa que sumiu do servidor (404) sai da memória e a tela volta ao início', async () => {
    const { result } = montar();
    await abrirAeDepoisB(result);

    getConversationMock.mockRejectedValueOnce(new ErroDeApi(404, 'nao existe'));
    await act(async () => { await result.current.handleSelectConversation('A'); });
    expect(result.current.activeConvId).toBeUndefined();
    expect(result.current.messages).toEqual([]);

    // E a próxima abertura não mostra mais a cópia velha.
    const pendente = respostaPendente();
    getConversationMock.mockReturnValueOnce(pendente.promessa);
    act(() => { void result.current.handleSelectConversation('A'); });
    expect(result.current.carregandoConversa).toBe(true);
    expect(result.current.messages).toEqual([]);
  });
});
