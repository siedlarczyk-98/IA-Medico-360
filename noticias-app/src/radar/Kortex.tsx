/**
 * A folha de conversa com o Kortex sobre a notícia aberta.
 *
 * Fica por cima da leitura, dentro do iframe: sair para o app principal
 * tiraria o médico da plataforma e podia cair num login. A conversa é guardada
 * pelo Radar enquanto o app está aberto (fechar e reabrir a folha continua de
 * onde parou) e, no servidor, no histórico do Kortex.
 */
import { useEffect, useRef, useState } from 'react';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

import type { Nota } from './dados';
import { conversarSobreNoticia } from './conversa';
import { Icone } from './pecas';

export interface Mensagem {
  papel: 'eu' | 'kortex';
  texto: string;
  erro?: boolean;
}

export interface Conversa {
  id?: string;
  mensagens: Mensagem[];
}

const SUGESTOES = [
  'Isso muda alguma coisa na prática?',
  'Quais as limitações deste estudo?',
  'Como explico este resultado para um paciente?',
];

const MAX_PERGUNTA = 4000;

export default function Kortex({ nota, conversa, aoMudar, aoFechar }: {
  nota: Nota;
  conversa: Conversa;
  aoMudar: (c: Conversa) => void;
  aoFechar: () => void;
}) {
  const [texto, setTexto] = useState('');
  const [enviando, setEnviando] = useState(false);
  const rolagem = useRef<HTMLDivElement>(null);
  const cancelar = useRef<AbortController | null>(null);
  // A conversa mais recente, para o stream não sobrescrever com um estado velho.
  const atual = useRef(conversa);
  useEffect(() => {
    atual.current = conversa;
  }, [conversa]);

  useEffect(() => () => cancelar.current?.abort(), []);
  useEffect(() => {
    rolagem.current?.scrollTo({ top: rolagem.current.scrollHeight });
  }, [conversa.mensagens]);

  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') aoFechar(); };
    window.addEventListener('keydown', esc);
    return () => window.removeEventListener('keydown', esc);
  }, [aoFechar]);

  async function enviar(pergunta: string) {
    pergunta = pergunta.trim();
    if (!pergunta || enviando) return;
    setTexto('');
    setEnviando(true);
    const base: Mensagem[] = [...atual.current.mensagens, { papel: 'eu', texto: pergunta }];
    let resposta = '';
    let id = atual.current.id;
    const mostrar = (m: Mensagem) => aoMudar({ id, mensagens: [...base, m] });
    mostrar({ papel: 'kortex', texto: '' });

    const controle = new AbortController();
    cancelar.current = controle;
    try {
      for await (const ev of conversarSobreNoticia({ prompt: pergunta, noticiaId: nota.id, conversationId: id }, controle.signal)) {
        if (ev.type === 'token') {
          resposta += ev.text;
          mostrar({ papel: 'kortex', texto: resposta });
        } else if (ev.type === 'cache_hit') {
          id = ev.conversation_id;
          resposta = ev.response_text;
          mostrar({ papel: 'kortex', texto: resposta });
        } else if (ev.type === 'text_done' || ev.type === 'done') {
          id = ev.conversation_id;
          mostrar({ papel: 'kortex', texto: resposta });
        } else if (ev.type === 'clarification') {
          id = ev.conversation_id;
          resposta = ev.questions.join('\n\n');
          mostrar({ papel: 'kortex', texto: resposta });
        } else if (ev.type === 'error') {
          throw new Error(ev.message);
        }
      }
      if (!resposta) throw new Error('O Kortex não respondeu. Tente de novo.');
    } catch (e) {
      if (controle.signal.aborted) return;
      mostrar({ papel: 'kortex', texto: e instanceof Error ? e.message : 'Não deu para responder agora.', erro: true });
    } finally {
      if (cancelar.current === controle) cancelar.current = null;
      setEnviando(false);
    }
  }

  const vazia = conversa.mensagens.length === 0;
  return (
    <div className="kx" role="dialog" aria-modal="true" aria-label="Conversar com o Kortex sobre este estudo">
      <header className="rd-hdr">
        <button type="button" className="ib" aria-label="Fechar a conversa" onClick={aoFechar}><Icone n="x" /></button>
        <b>Kortex · sobre este estudo</b>
      </header>
      <div className="kx-msgs" ref={rolagem} aria-live="polite">
        <div className="kx-ctx"><Icone n="bino" s={17} /><span>{nota.tituloCurto}</span></div>
        {vazia && (
          <div className="kx-sug">
            <p>Pergunte o que quiser sobre o estudo. O Kortex responde com base no resumo original.</p>
            {SUGESTOES.map((s) => (
              <button type="button" key={s} onClick={() => enviar(s)}>{s}</button>
            ))}
          </div>
        )}
        {conversa.mensagens.map((m, k) => m.papel === 'eu'
          ? <div key={k} className="kx-eu">{m.texto}</div>
          : (
            <div key={k} className={'kx-ai' + (m.erro ? ' erro' : '')}>
              {m.texto
                ? <Markdown remarkPlugins={[remarkGfm]}>{m.texto}</Markdown>
                : <span className="kx-pensa" aria-label="Kortex escrevendo"><i /><i /><i /></span>}
            </div>
          ))}
      </div>
      <form className="kx-comp" onSubmit={(e) => { e.preventDefault(); void enviar(texto); }}>
        <textarea
          aria-label="Sua pergunta" placeholder="Pergunte sobre o estudo" rows={1} maxLength={MAX_PERGUNTA}
          value={texto} onChange={(e) => setTexto(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void enviar(texto); } }}
        />
        <button type="submit" className="kx-env" aria-label="Enviar" disabled={enviando || !texto.trim()}>
          <Icone n="up" s={20} />
        </button>
      </form>
    </div>
  );
}
