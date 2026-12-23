/**
 * Radar 360: os stories do que é novo para a pessoa e, no fim, a lista por dia.
 * ---------------------------------------------------------------------------
 * Portado do design (m360-radar.jsx). Três telas:
 *
 *   deck  -> um card por notícia nova; o último slide é a lista
 *   ler   -> o card em cima, os pontos, o resumo do estudo e a fonte
 *
 * Os stories são o que é NOVO para a pessoa: as notícias dos temas dela dos
 * últimos 7 dias que ainda não passaram pelo deck, da mais nova para a mais
 * antiga, até 10. Como no Instagram, um story conta como visto quando aparece
 * na tela. Antes eram só as de uma edição (primeiro a de hoje, depois a mais
 * recente com algo nos temas): numa edição com um estudo só nos temas, o deck
 * tinha um story só, e quem pulava um dia perdia a edição dele. Sem nada novo,
 * o deck é a última edição e abre na lista, para rever. Item de preenchimento
 * (entrou para a tela não ficar vazia) nunca vira story: vai para a lista,
 * marcado como fora dos temas.
 *
 * Lidas ficam no aparelho (localStorage); favoritos, no servidor.
 */
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import DOMPurify from 'dompurify';

import { buscarArtigo, buscarFeed, type ArticleDetail } from '../api/news';
import { TelaDeEspera } from '@shared/embed/TelaDeEspera';
import { useFavorites } from '../hooks/useFavorites';
import {
  diaCurto, hoje, notaDoArtigo, notaDoFeed, porDia, proximaEdicao, rotuloDia, type Nota,
} from './dados';
import Compartilhar from './Compartilhar';
import { aquecerFonte } from './fonte';
import Kortex, { type Conversa } from './Kortex';
import { Anel, Frase, Icone, Miolo, Troca } from './pecas';
import './radar.css';

/**
 * Mesma lista de permissão do servidor (`app/services/html_seguro.py`), e nenhum
 * atributo: um link no corpo, dentro do iframe, tiraria o médico da plataforma.
 */
const SANITIZACAO_DO_POST = {
  ALLOWED_TAGS: ['p', 'strong', 'em', 'ul', 'ol', 'li', 'br', 'h3'],
  ALLOWED_ATTR: [] as string[],
};

// Teto da rota (`/news/highlights?limite=`). A janela do feed é de 30 dias.
const LIMITE_MAXIMO = 300;
const ARRASTE_MINIMO = 56;

// ── Estado local: lidas (abertas) e vistas (passaram pelo deck) ─────────────

const CHAVE_LIDAS = 'radar.lidas';
const CHAVE_VISTAS = 'radar.vistas';
const JANELA_DO_DECK_MS = 7 * 24 * 3600 * 1000;
const MAX_STORIES = 10;

function lerIds(chave: string): number[] {
  try {
    const v = JSON.parse(localStorage.getItem(chave) ?? '[]');
    return Array.isArray(v) ? v.filter((x) => typeof x === 'number') : [];
  } catch {
    return [];
  }
}
const lerLidas = () => lerIds(CHAVE_LIDAS);

/** Grava direto no aparelho, sem estado: o deck usa as vistas DA CHEGADA. */
function marcarVista(id: number) {
  const vistas = lerIds(CHAVE_VISTAS);
  if (!vistas.includes(id)) guardar(CHAVE_VISTAS, [...vistas, id].slice(-1000));
}

function guardar(chave: string, valor: unknown) {
  try {
    localStorage.setItem(chave, JSON.stringify(valor));
  } catch {
    // Navegação privada ou cota cheia: perde-se só a marcação de lida.
  }
}

// ── Feed ─────────────────────────────────────────────────────────────────────

function useFeed(porPagina: number) {
  const [notas, setNotas] = useState<Nota[]>([]);
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState<string | null>(null);
  const [limite, setLimite] = useState(porPagina);
  const [total, setTotal] = useState(0);

  useEffect(() => {
    let cancelado = false;
    buscarFeed(limite, false)
      .then((feed) => {
        if (cancelado) return;
        setNotas(feed.itens.map(notaDoFeed));
        setTotal(feed.itens.length);
        setErro(null);
      })
      .catch((e) => {
        if (!cancelado) setErro(e instanceof Error ? e.message : 'Erro ao carregar o Radar');
      })
      .finally(() => {
        if (!cancelado) setCarregando(false);
      });
    return () => {
      cancelado = true;
    };
  }, [limite]);

  // Página cheia = pode haver mais. Com menos itens que o pedido, acabou.
  const temMais = total >= limite && limite < LIMITE_MAXIMO;
  const carregarMais = () => setLimite((l) => Math.min(l + porPagina, LIMITE_MAXIMO));
  return { notas, carregando, erro, temMais, carregarMais };
}

type Detalhe = { id: number; artigo: ArticleDetail | null; erro: boolean };

/** O corpo e os autores vêm só ao abrir: são ~80% do payload e se lê um por vez. */
function useDetalhe(id: number | null): Detalhe | null {
  const [detalhe, setDetalhe] = useState<Detalhe | null>(null);
  useEffect(() => {
    if (id == null) return;
    let cancelado = false;
    buscarArtigo(id)
      .then((a) => { if (!cancelado) setDetalhe({ id, artigo: a, erro: false }); })
      .catch(() => { if (!cancelado) setDetalhe({ id, artigo: null, erro: true }); });
    return () => {
      cancelado = true;
    };
  }, [id]);
  return detalhe && detalhe.id === id ? detalhe : null;
}

function autoresAbreviados(autores: string | null | undefined): string {
  const lista = (autores ?? '').split(';').map((a) => a.trim()).filter(Boolean);
  if (!lista.length) return '';
  return (lista.length > 3 ? `${lista.slice(0, 3).join(', ')} et al.` : lista.join(', ')) + ' ';
}

// ── Componente ───────────────────────────────────────────────────────────────

export interface RadarProps {
  /** Abre a tela de temas. O feed sem saída para editar a seleção vira caixa-preta. */
  aoEditarTemas: () => void;
  porPagina?: number;
  /** Artigo a abrir já na chegada, vindo de `/artigo/:id` (o link do digest). */
  artigoInicial?: number | null;
  /** Avisa que a leitura fechou, para a URL voltar a ser a do feed. */
  aoFecharArtigo?: () => void;
}

export default function Radar({ aoEditarTemas, porPagina = 30, artigoInicial = null, aoFecharArtigo }: RadarProps) {
  const { notas, carregando, erro, temMais, carregarMais } = useFeed(porPagina);
  const { favoriteIds, toggleFavorite } = useFavorites();
  const [lidas, setLidas] = useState<number[]>(lerLidas);
  const [sel, setSel] = useState<Nota | null>(null);
  const [aberto, setAberto] = useState(false);
  const [aviso, setAviso] = useState<string | null>(null);
  // Conversas com o Kortex por notícia, enquanto o app está aberto.
  const [conversas, setConversas] = useState<Record<number, Conversa>>({});
  const [kortexAberto, setKortexAberto] = useState(false);
  const [compartilhando, setCompartilhando] = useState<Nota | null>(null);

  const edicoes = useMemo(() => porDia(notas), [notas]);
  // Vistas e lidas de quando o app abriu: o deck não pode mudar enquanto a
  // pessoa passa por ele.
  const [vistasNaChegada] = useState(() => lerIds(CHAVE_VISTAS));
  const [lidasNaChegada] = useState(lidas);
  const [chegada] = useState(() => Date.now());
  const novas = useMemo(() => notas
    .filter((n) => !n.preenchimento && chegada - n.data.getTime() <= JANELA_DO_DECK_MS
      && !vistasNaChegada.includes(n.id) && !lidasNaChegada.includes(n.id))
    .sort((a, b) => b.data.getTime() - a.data.getTime())
    .slice(0, MAX_STORIES), [notas, chegada, vistasNaChegada, lidasNaChegada]);
  // Sem nada novo: a última edição com algo nos temas, aberta na lista.
  const revisao = novas.length === 0;
  const L = revisao ? edicoes.find((e) => e.notas.some((n) => !n.preenchimento))?.notas.filter((n) => !n.preenchimento) ?? [] : novas;
  const N = L.length;

  // Escuro e menta alternados dentro de cada dia, como no design.
  const temas = useMemo(() => {
    const m = new Map<number, string>();
    for (const e of edicoes) e.notas.forEach((n, k) => m.set(n.id, k % 2 ? 'menta' : 'noite'));
    return m;
  }, [edicoes]);
  const tema = (n: Nota) => temas.get(n.id) ?? 'noite';

  // Com novidade, o deck começa na primeira; sem, na lista.
  const [indice, setIndice] = useState<number | null>(null);
  const i = Math.min(indice ?? (revisao ? N : 0), N);
  const fim = i === N;
  const naTela = !carregando && !fim ? L[i] : undefined;

  // O story que apareceu na tela conta como visto: na próxima abertura não volta.
  // A fonte da imagem de compartilhar vem enquanto a pessoa lê os stories.
  useEffect(aquecerFonte, []);

  useEffect(() => {
    if (naTela && !revisao) marcarVista(naTela.id);
  }, [naTela, revisao]);

  useEffect(() => {
    if (!aviso) return;
    const t = setTimeout(() => setAviso(null), 2600);
    return () => clearTimeout(t);
  }, [aviso]);

  // ── Leitura: a URL manda quando traz um artigo ─────────────────────────────
  const daUrl = artigoInicial == null ? null : notas.find((n) => n.id === artigoInicial) ?? null;
  const precisaBuscar = artigoInicial != null && !carregando && !daUrl;
  const avulso = useDetalhe(precisaBuscar ? artigoInicial : null);
  const lendo = daUrl ?? (avulso?.artigo ? notaDoArtigo(avulso.artigo) : null) ?? sel;
  const detalhe = useDetalhe(lendo?.id ?? null);

  const marcarLida = (id: number) =>
    setLidas((l) => {
      if (l.includes(id)) return l;
      const nova = [...l, id].slice(-500);
      guardar(CHAVE_LIDAS, nova);
      return nova;
    });

  const ler = (n: Nota) => {
    setSel(n);
    setAberto(false);
    marcarLida(n.id);
  };
  const fecharLeitura = () => {
    // O artigo aberto pelo link do digest não passou por `ler`.
    if (lendo) marcarLida(lendo.id);
    setKortexAberto(false);
    setSel(null);
    if (artigoInicial != null) aoFecharArtigo?.();
  };

  // ── Deck: arrastar, tocar, teclado ────────────────────────────────────────
  const deck = useRef<HTMLDivElement>(null);
  const arraste = useRef<{ id: number; x: number } | null>(null);
  const moveu = useRef(false);
  const [dx, setDx] = useState(0);
  const ir = (k: number) => setIndice(Math.max(0, Math.min(N, k)));

  const descer = (e: PointerEvent) => {
    if (e.button) return;
    arraste.current = { id: e.pointerId, x: e.clientX };
    moveu.current = false;
  };
  const mover = (e: PointerEvent) => {
    const d = arraste.current;
    if (!d || e.pointerId !== d.id || !N) return;
    let x = e.clientX - d.x;
    if (!moveu.current && Math.abs(x) < 8) return;
    if (!moveu.current) {
      moveu.current = true;
      deck.current?.setPointerCapture(d.id);
    }
    if ((i === 0 && x > 0) || (fim && x < 0)) x *= 0.3;
    setDx(x);
  };
  const subir = (e: PointerEvent) => {
    const d = arraste.current;
    if (!d) return;
    arraste.current = null;
    setDx(0);
    const x = e.clientX - d.x;
    if (e.type !== 'pointercancel' && moveu.current && Math.abs(x) > ARRASTE_MINIMO) ir(i + (x < 0 ? 1 : -1));
  };
  const teclas = (e: KeyboardEvent) => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      e.preventDefault();
      ir(i + (e.key === 'ArrowRight' ? 1 : -1));
    }
  };

  const coracao = (n: Nota, classe: string) => {
    const salva = favoriteIds.has(n.id);
    return (
      <button type="button" className={classe} aria-label={salva ? 'Remover dos favoritos' : 'Salvar nos favoritos'}
        aria-pressed={salva} onClick={() => toggleFavorite(n.id)}>
        <Icone n="heart" s={20} cheio={salva} />
      </button>
    );
  };
  const toast = aviso && <div className="rd-toast" role="status">{aviso}</div>;
  const folhaCompartilhar = compartilhando && (
    <Compartilhar
      nota={compartilhando}
      temaInicial={tema(compartilhando) as 'noite' | 'menta'}
      aoFechar={() => setCompartilhando(null)}
      aoAvisar={setAviso}
    />
  );

  // ── Tela de leitura ───────────────────────────────────────────────────────
  if (artigoInicial != null && avulso?.erro && !daUrl) {
    return (
      <div className="rd-app">
        <header className="rd-hdr">
          <button type="button" className="ib" aria-label="Voltar" onClick={fecharLeitura}><Icone n="chevL" /></button>
        </header>
        <div className="rd-msg"><b>Destaque não encontrado</b><br />Este link não aponta para um destaque disponível. Os mais recentes estão no Radar.</div>
      </div>
    );
  }

  if (lendo) {
    const n = lendo;
    const f = n.figura;
    const artigo = detalhe?.artigo ?? null;
    const corpo = artigo?.rewritten_body ?? '';
    const semPontos = n.pontos.length === 0;
    const fonte = n.fonte ?? artigo?.source_url ?? (artigo?.doi ? `https://doi.org/${artigo.doi}` : null);
    const comAnel = f.tipo === 'anel' || f.tipo === 'corte' || f.tipo === 'duplo';
    return (
      <div className="rd-app">
        <header className="rd-hdr">
          <button type="button" className="ib" aria-label="Voltar" onClick={fecharLeitura}><Icone n="chevL" /></button>
          <b>{n.revista.curta}, {diaCurto(n.data)}</b>
          {coracao(n, 'ib')}
        </header>
        <div className="rn-lb">
          <div className={`rn-hero rn-${tema(n)}${comAnel ? ' r' : ''} rn-on`}>
            {comAnel && <Anel f={f} s={96} num={f.tipo === 'duplo' ? 22 : 24} />}
            <Frase n={n} como="h1" />
            {f.tipo === 'troca' && <Troca f={f} />}
          </div>
          {!semPontos && (
            <dl className="rn-dl">
              {n.pontos.map((p) => <div key={p.rotulo + p.texto}><dt>{p.rotulo}</dt><dd>{p.texto}</dd></div>)}
            </dl>
          )}
          <div className="rn-more" style={semPontos ? { borderTop: 0 } : undefined}>
            {!semPontos && (
              <button type="button" aria-expanded={aberto} onClick={() => setAberto(!aberto)}>
                Ler o resumo do estudo
                <span style={{ transform: aberto ? 'rotate(180deg)' : undefined, display: 'grid' }}><Icone n="chevD" s={18} /></span>
              </button>
            )}
            {(aberto || semPontos) && (
              detalhe == null ? <p className="rn-corpo">Carregando…</p>
                : detalhe.erro ? <p className="rn-corpo">Não deu para carregar o resumo agora.</p>
                  // Gerado pelo nosso redator, mas passa pelo DOMPurify assim mesmo.
                  : <div className="rn-corpo" dangerouslySetInnerHTML={{ __html: DOMPurify.sanitize(corpo, SANITIZACAO_DO_POST) }} />
            )}
          </div>
          <div className="rn-src">
            <span>{autoresAbreviados(artigo?.authors)}{n.revista.longa}, {diaCurto(n.data)} {n.data.getFullYear()}.</span>
            {fonte && <a href={fonte} target="_blank" rel="noopener noreferrer">Publicação original<Icone n="ext" s={15} /></a>}
          </div>
        </div>
        <div className="rn-acts" style={{ borderTop: '1px solid #d3eedd' }}>
          <button type="button" className="rn-b o" style={{ flex: 1 }} onClick={() => setKortexAberto(true)}>
            <Icone n="bino" s={19} />Kortex
          </button>
          <button type="button" className="rn-b g" style={{ flex: 1.4 }} onClick={() => setCompartilhando(n)}>
            <Icone n="share" s={19} />Compartilhar
          </button>
        </div>
        {toast}
        {folhaCompartilhar}
        {kortexAberto && (
          <Kortex
            nota={n}
            conversa={conversas[n.id] ?? { mensagens: [] }}
            aoMudar={(c) => setConversas((todas) => ({ ...todas, [n.id]: c }))}
            aoFechar={() => setKortexAberto(false)}
          />
        )}
      </div>
    );
  }

  // ── Deck e lista ──────────────────────────────────────────────────────────
  if (carregando || (artigoInicial != null && precisaBuscar && !avulso)) {
    // A MESMA espera da entrada (App), com a mesma frase: a logo segue de onde
    // estava e a troca não aparece. Uma tela própria aqui era uma segunda
    // espera, com outra cara, logo depois da primeira.
    return <TelaDeEspera mensagem="Carregando o Radar 360…" />;
  }
  if (erro && !notas.length) {
    return <div className="rd-app"><div className="rd-msg">Não deu para carregar o Radar agora.<br />{erro}</div></div>;
  }

  const abrir = (n: Nota) => { if (!moveu.current) ler(n); };
  const linha = (n: Nota) => {
    const lida = lidas.includes(n.id);
    return (
      <button type="button" key={n.id} className={'rd-i' + (lida ? ' lida' : '')} onClick={() => abrir(n)}>
        <span>
          <b>{n.tituloCurto}</b>
          {n.achado && <small>{n.achado}</small>}
          {n.preenchimento && <span className="rd-fora">Fora dos seus temas</span>}
        </span>
        {favoriteIds.has(n.id) && <span className="rd-fav" role="img" aria-label="Salva nos favoritos"><Icone n="heart" s={17} cheio /></span>}
      </button>
    );
  };
  const atual = L[Math.min(i, N - 1)];

  return (
    <div className="rd-app">
      <div className="rn-top">
        <b>{rotuloDia(atual && !fim ? atual.dia : hoje())}</b>
        <span>{!N ? '' : fim ? 'Em dia' : N > 1 ? `${i + 1} de ${N}` : '1 notícia'}</span>
        {N > 0 && <button type="button" className="rn-tx" onClick={() => ir(fim ? 0 : N)}>{fim ? 'Rever' : 'Ver lista'}</button>}
        {fim && <button type="button" className="ib" aria-label="Escolher temas" onClick={aoEditarTemas}><Icone n="sliders" /></button>}
      </div>
      {N > 1 && !(revisao && fim) && (
        <div className="rn-seg">
          {L.map((n, k) => (
            <button type="button" key={n.id} className={k <= i ? 'on' : ''} aria-label={`Notícia ${k + 1} de ${N}`}
              aria-current={k === i ? 'true' : undefined} onClick={() => ir(k)}><i /></button>
          ))}
        </div>
      )}
      <div className="rn-deck" ref={deck} onPointerDown={descer} onPointerMove={mover} onPointerUp={subir}
        onPointerCancel={subir} onKeyDown={teclas}>
        <div className="rn-track" style={{ transform: `translateX(calc(${-i} * (100% - 28px) + ${dx}px))`, transition: dx ? 'none' : undefined }}>
          {L.map((n, k) => (
            <button type="button" key={n.id}
              className={`rn-card rn-${tema(n)}${k === i ? ' rn-on' : ''}${N === 1 ? ' solo' : ''}`}
              tabIndex={k === i ? 0 : -1} aria-hidden={k === i ? undefined : true}
              aria-label={`${n.tituloCurto}. ${n.achado}. Tocar para avançar`}
              onClick={(e) => {
                if (moveu.current) return;
                if (k !== i) return ir(k);
                const q = e.currentTarget.getBoundingClientRect();
                ir(e.detail && e.clientX < q.left + q.width * 0.3 ? i - 1 : i + 1);
              }}>
              <span className="rn-eb">{n.assunto}</span>
              <Miolo n={n} />
              <span className="rn-eb" style={{ fontWeight: 500 }}>{n.revista.curta}</span>
            </button>
          ))}
          <div className="rs" style={{ visibility: fim || dx ? 'visible' : 'hidden' }}>
            <div className="rd-l">
              {!N && (
                <div className="rd-0">
                  <h2>Nada novo hoje</h2>
                  <p>{proximaEdicao(hoje())}</p>
                </div>
              )}
              {/* Todas as edições, por dia; dentro do dia, o que é dos temas primeiro. */}
              {edicoes.map((e) => (
                <div key={e.dia} style={{ display: 'contents' }}>
                  <div className="rd-g"><b>{rotuloDia(e.dia)}</b><span>{e.revistas}</span></div>
                  {[...e.notas.filter((n) => !n.preenchimento), ...e.notas.filter((n) => n.preenchimento)].map(linha)}
                </div>
              ))}
              {temMais && <button type="button" className="rn-b o rd-mais" onClick={carregarMais}>Carregar mais</button>}
            </div>
          </div>
        </div>
      </div>
      {!fim && atual && (
        <div className="rn-acts">
          {coracao(atual, 'rn-b o sq')}
          <button type="button" className="rn-b o" style={{ flex: 1.3 }} onClick={() => setCompartilhando(atual)}>
            <Icone n="share" s={19} />Compartilhar
          </button>
          <button type="button" className="rn-b g" style={{ flex: 1 }} onClick={() => ler(atual)}>Ler</button>
        </div>
      )}
      {toast}
      {folhaCompartilhar}
    </div>
  );
}
