/**
 * Botão de copiar pergunta e resposta.
 *
 * O caminho principal é o `execCommand('copy')`, e não a API de clipboard: no
 * iframe da Waid a API é bloqueada pela política do iframe (ver `lib/copiar.ts`).
 */
import { act, fireEvent, render, screen } from '@testing-library/react';
import { ChatView } from './ChatView';
import { textoParaCopiar } from '../lib/copiar';
import type { Message } from '../api/orquestrador';

const CONVERSA: Message[] = [
  { role: 'user', content: 'Dose de amoxicilina em otite?' },
  { role: 'assistant', content: '## Conduta\n\n**Amoxicilina** 50 mg/kg/dia [1]' },
];

let copiado: string | null;
let execCommand: ReturnType<typeof vi.fn>;

beforeEach(() => {
  copiado = null;
  // jsdom não implementa `execCommand`: o mock lê o que estava selecionado.
  execCommand = vi.fn(() => {
    copiado = (document.activeElement as HTMLTextAreaElement).value;
    return true;
  });
  Object.defineProperty(document, 'execCommand', { configurable: true, value: execCommand });
});

async function clicar(rotulo: string) {
  await act(async () => { fireEvent.click(screen.getByTitle(rotulo)); });
}

describe('ChatView — copiar', () => {
  it('copia a pergunta como foi escrita', async () => {
    render(<ChatView messages={CONVERSA} />);
    await clicar('Copiar pergunta');
    expect(execCommand).toHaveBeenCalledWith('copy');
    expect(copiado).toBe('Dose de amoxicilina em otite?');
  });

  it('copia a resposta sem os marcadores de negrito e de título', async () => {
    render(<ChatView messages={CONVERSA} />);
    await clicar('Copiar resposta');
    expect(copiado).toBe('Conduta\n\nAmoxicilina 50 mg/kg/dia [1]');
  });

  it('mostra "Copiado" e volta ao normal', async () => {
    vi.useFakeTimers();
    try {
      render(<ChatView messages={CONVERSA} />);
      await clicar('Copiar resposta');
      expect(screen.getByTitle('Copiar resposta')).toHaveTextContent('Copiado');
      act(() => { vi.advanceTimersByTime(2000); });
      expect(screen.getByTitle('Copiar resposta')).toHaveTextContent(/^Copiar$/);
    } finally {
      vi.useRealTimers();
    }
  });

  it('sem execCommand, cai para a API de clipboard', async () => {
    execCommand.mockReturnValue(false);
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    render(<ChatView messages={CONVERSA} />);
    await clicar('Copiar pergunta');
    expect(writeText).toHaveBeenCalledWith('Dose de amoxicilina em otite?');
    expect(screen.getByTitle('Copiar pergunta')).toHaveTextContent('Copiado');
  });

  it('avisa quando nenhum caminho funciona, em vez de fingir que copiou', async () => {
    execCommand.mockReturnValue(false);
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true, value: { writeText: vi.fn().mockRejectedValue(new Error('NotAllowedError')) },
    });
    render(<ChatView messages={CONVERSA} />);
    await clicar('Copiar pergunta');
    expect(screen.getByTitle('Copiar pergunta')).toHaveTextContent('Não foi possível copiar');
  });

  it('não oferece copiar a resposta que ainda está chegando', () => {
    render(<ChatView messages={CONVERSA} streaming />);
    expect(screen.queryByTitle('Copiar resposta')).not.toBeInTheDocument();
    expect(screen.getByTitle('Copiar pergunta')).toBeInTheDocument();
  });
});

describe('textoParaCopiar', () => {
  it('preserva o asterisco solto, que aparece em dose', () => {
    expect(textoParaCopiar('2 * 500 mg')).toBe('2 * 500 mg');
  });

  it('mantém listas e tabelas', () => {
    const md = '- item\n\n| a | b |\n|---|---|\n| 1 | 2 |';
    expect(textoParaCopiar(md)).toBe(md);
  });
});
