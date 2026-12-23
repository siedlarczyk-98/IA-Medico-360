/**
 * Conversa com o Kortex sobre uma notícia do Radar.
 *
 * Mesmo endpoint do chat do app principal (`/orquestrador/stream`), com o id da
 * notícia: o backend põe o abstract e o post como contexto e responde no modo
 * de discussão de estudo. A conversa fica no histórico do Kortex da pessoa.
 *
 * Leitor de SSE no mesmo formato do `frontend-app/src/api/orquestrador.ts`;
 * os eventos estão em `shared/contrato-sse.ts`.
 */
import { API_BASE, cabecalhosJson } from '@shared/http/base';
import { getToken, sessaoExpirou } from '../lib/auth';

export type EventoKortex =
  | { type: 'start'; mode: string }
  | { type: 'token'; text: string }
  | { type: 'cache_hit'; response_text: string; conversation_id: string }
  | { type: 'clarification'; conversation_id: string; questions: string[] }
  | { type: 'text_done'; conversation_id: string }
  | { type: 'done'; conversation_id: string }
  | { type: 'error'; message: string };

export async function* conversarSobreNoticia(
  params: { prompt: string; noticiaId: number; conversationId?: string },
  signal?: AbortSignal,
): AsyncGenerator<EventoKortex> {
  const res = await fetch(`${API_BASE}/api/v1/orquestrador/stream`, {
    method: 'POST',
    headers: cabecalhosJson(getToken()),
    body: JSON.stringify({
      prompt: params.prompt,
      noticia_id: params.noticiaId,
      effort: 'detalhado',
      // Sem perguntas de esclarecimento: o estudo já é o contexto.
      force: true,
      ...(params.conversationId ? { conversation_id: params.conversationId } : {}),
    }),
    signal,
  });
  if (res.status === 401) sessaoExpirou();
  if (!res.ok) {
    const corpo = await res.json().catch(() => null);
    const detalhe = typeof corpo?.detail === 'string' ? corpo.detail : null;
    throw new Error(
      res.status === 429 ? 'Muitas perguntas seguidas. Espere um minuto e tente de novo.'
        : detalhe ?? `Erro ${res.status}`,
    );
  }
  if (!res.body) throw new Error('Resposta vazia');

  const leitor = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let evento = '';
  while (true) {
    const { done, value } = await leitor.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const linhas = buffer.split('\n');
    buffer = linhas.pop() ?? '';
    for (const bruta of linhas) {
      const linha = bruta.trimEnd();
      if (linha.startsWith('event: ')) {
        evento = linha.slice(7).trim();
      } else if (linha.startsWith('data: ')) {
        const dado = linha.slice(6).trim();
        if (dado === '[DONE]') return;
        try {
          yield { type: evento, ...JSON.parse(dado) } as EventoKortex;
        } catch {
          // linha malformada: ignora
        }
        evento = '';
      }
    }
  }
}
