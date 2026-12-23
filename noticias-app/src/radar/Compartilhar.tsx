/**
 * Compartilhar (S6 do design): o card vira imagem, com legenda e assinatura.
 *
 * A imagem sai do mesmo desenho da tela (html-to-image), em tamanho real e
 * 3x a densidade, então o texto fica nítido no WhatsApp e no Instagram. O
 * navegador não deixa abrir um app específico com imagem: o botão abre a folha
 * de compartilhar do celular, e a pessoa escolhe o app ali. Onde não há essa
 * folha (computador, ou iframe sem permissão), a imagem é baixada e a legenda
 * vai copiada.
 *
 * Os destinos do design (Stories, Feed, LinkedIn, Mais) escolhem o formato e o
 * texto do botão; todos abrem a folha do celular, porque a web não entrega
 * imagem direto a um app. A legenda vai copiada (o Instagram ignora o texto
 * que vem com a imagem).
 *
 * O WhatsApp é a exceção: no grupo de médicos vai TEXTO, o resumo e o link,
 * sem imagem. É um link `wa.me` comum, que abre o WhatsApp com a mensagem
 * pronta em qualquer lugar, inclusive no app da Waid.
 *
 * No app da Waid o Radar roda numa WebView, que não tem a folha. Lá o botão é um
 * link que abre esta mesma tela no navegador interno do app (Safari View
 * Controller / Chrome Custom Tabs), onde ela existe: ver `PaginaCompartilhar`.
 * Lá a tela é um passo só (o card e o botão): as escolhas já foram feitas no
 * app, e o toque de novo é obrigatório, porque o navegador só abre a folha
 * logo depois de um toque NAQUELA página.
 *
 * A imagem é gerada ANTES do toque, a cada mudança de cor, formato ou
 * assinatura. O navegador só abre a folha de compartilhar logo depois de um
 * toque (no iPhone, sem nenhum `await` no meio); gerar a imagem no clique leva
 * ~1 s, e a folha não abria: caía no download.
 */
import { useEffect, useRef, useState } from 'react';
import { toBlob } from 'html-to-image';

import { temPonteNativa } from '@shared/embed/identidade';
import { API_BASE } from '@shared/http/base';
import { buscarPerfil } from '@shared/onboarding/api';
import type { Perfil } from '@shared/onboarding/tipos';
import { pedirLinkDeCompartilhar } from '../api/news';
import { getToken } from '../lib/auth';
import { diaCurto, legenda, type Nota } from './dados';
import { LOGO_PATHS, LOGO_VIEWBOX } from './logo';
import { Desenho, Frase, Icone } from './pecas';

export type Tema = 'noite' | 'menta' | 'claro';
type Formato = 'post' | 'story';
export type Destino = 'whats' | 'stories' | 'feed' | 'linkedin' | 'mais';
export interface Assinatura { nome: string; crm: string }

const TEMAS: [Tema, string][] = [['noite', 'Escuro'], ['menta', 'Menta'], ['claro', 'Claro']];
export const TEMAS_VALIDOS = new Set<string>(['noite', 'menta', 'claro']);
const DESTINOS: { k: Destino; nome: string; d: string; formato: Formato; traco?: number }[] = [
  { k: 'whats', nome: 'WhatsApp', formato: 'post', d: 'M12 4c4.4 0 8 3.2 8 7.2s-3.6 7.2-8 7.2c-1.2 0-2.3-.2-3.3-.6L4.5 19.5l1.3-3.7A6.8 6.8 0 014 11.2C4 7.2 7.6 4 12 4zM8.5 11.3h7' },
  { k: 'stories', nome: 'Stories', formato: 'story', d: 'M12 8.5v7M8.5 12h7M9.5 3.4a9 9 0 015 0M18.4 5.7a9 9 0 012.4 4.4M20.8 14a9 9 0 01-2.4 4.4M14.5 20.6a9 9 0 01-5 0M5.6 18.4A9 9 0 013.2 14M3.2 10a9 9 0 012.4-4.4' },
  { k: 'feed', nome: 'Feed', formato: 'post', d: 'M5 4h14a1 1 0 011 1v14a1 1 0 01-1 1H5a1 1 0 01-1-1V5a1 1 0 011-1zM4 15l4.5-4.5 5 5L16 13l4 4M15.5 8v.3' },
  { k: 'linkedin', nome: 'LinkedIn', formato: 'post', d: 'M4 8h16a1 1 0 011 1v10a1 1 0 01-1 1H4a1 1 0 01-1-1V9a1 1 0 011-1zM8.5 8V5a1 1 0 011-1h5a1 1 0 011 1v3M3 13h18' },
  { k: 'mais', nome: 'Mais', formato: 'post', d: 'M5 12h.01M12 12h.01M19 12h.01', traco: 3.4 },
];
export const DESTINOS_VALIDOS = new Set<string>(DESTINOS.map((x) => x.k));
const TAMANHO: Record<Formato, { w: number; h: number }> = { post: { w: 360, h: 450 }, story: { w: 360, h: 640 } };

// Um pedido de perfil por sessão: nome e CRM não mudam enquanto o app está aberto.
// Só o perfil que CHEGOU fica guardado: uma falha guardada escondia a linha de
// assinatura até recarregar o app; assim a próxima abertura tenta de novo.
let perfil: Promise<Perfil | null> | null = null;
function meuPerfil(): Promise<Perfil | null> {
  const token = getToken();
  if (!token) return Promise.resolve(null);
  perfil ??= buscarPerfil(API_BASE, token).catch(() => {
    perfil = null;
    return null;
  });
  return perfil;
}

/**
 * A fonte da peça, embutida UMA vez por sessão. Sem isto o html-to-image, a
 * cada imagem, relia todas as folhas de estilo e embutia as quatro variantes
 * da Plus Jakarta (latin, latin-ext, cirílico, vietnamita): era a maior parte
 * da espera de "Preparando a imagem…" no celular. O português cabe no latin.
 */
const fonteLatina = new URL('./plus-jakarta-sans-latin.woff2', import.meta.url).href;
let fontes: Promise<string> | null = null;
function fonteEmbutida(): Promise<string> {
  fontes ??= fetch(fonteLatina)
    .then((r) => r.blob())
    .then((b) => new Promise<string>((ok, erro) => {
      const leitor = new FileReader();
      leitor.onload = () => ok(`@font-face { font-family: 'Plus Jakarta Sans Variable'; font-style: normal; font-display: block; font-weight: 200 800; src: url(${leitor.result as string}) format('woff2-variations'); }`);
      leitor.onerror = () => erro(leitor.error);
      leitor.readAsDataURL(b);
    }))
    .catch((e) => {
      fontes = null;
      throw e;
    });
  return fontes;
}

/**
 * Gera o PNG do molde. O html-to-image não leva para a imagem a cor que o SVG
 * tira das variáveis do tema: sem isto o anel sumia e o logo saía preto. Grava
 * a cor já resolvida em cada traço só durante a exportação e devolve o estilo
 * original depois, para a próxima troca de tema não herdar a cor da anterior.
 */
async function gerarImagem(molde: HTMLElement, w: number, h: number, nome: string): Promise<File | null> {
  const originais: [SVGElement, string | null][] = [];
  molde.querySelectorAll<SVGElement>('svg, svg *').forEach((el) => {
    const cs = getComputedStyle(el);
    originais.push([el, el.getAttribute('style')]);
    el.style.setProperty('fill', cs.fill);
    el.style.setProperty('stroke', cs.stroke);
  });
  try {
    const fontEmbedCSS = await fonteEmbutida();
    const blob = await toBlob(molde, { pixelRatio: 3, width: w, height: h, fontEmbedCSS });
    return blob ? new File([blob], nome, { type: 'image/png' }) : null;
  } finally {
    for (const [el, estilo] of originais) {
      if (estilo == null) el.removeAttribute('style');
      else el.setAttribute('style', estilo);
    }
  }
}

function baixar(arquivo: File) {
  const url = URL.createObjectURL(arquivo);
  const a = document.createElement('a');
  a.href = url;
  a.download = arquivo.name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Logo({ h = 15 }: { h?: number }) {
  return (
    <svg role="img" aria-label="Médico 360" viewBox={LOGO_VIEWBOX} height={h} width={h * 6.76} style={{ flex: 'none', overflow: 'visible' }}>
      <path style={{ fill: 'var(--c-logo)' }} fillRule="evenodd" d={LOGO_PATHS[0]} />
      <path style={{ fill: 'var(--c-logo2)' }} fillRule="evenodd" d={LOGO_PATHS[1]} />
    </svg>
  );
}

/** A peça que vira imagem. Tamanho fixo em px: é o que sai no PNG. */
function Peca({ n, formato, tema, assinatura }: { n: Nota; formato: Formato; tema: Tema; assinatura: { nome: string; crm: string } | null }) {
  const story = formato === 'story';
  const f = n.figura;
  return (
    <div className={`rn-pc ${formato} rn-${tema}`}>
      {story && (
        <svg className="rn-arcs" aria-hidden="true" viewBox="0 0 360 640" fill="none" style={{ stroke: 'var(--c-track)' }} strokeWidth="40">
          <path d="M290 -10A90 90 0 00380 80M-10 592A78 78 0 0168 670" />
        </svg>
      )}
      <span className="rn-eb">{n.assunto}</span>
      {f.tipo === 'frase' ? (
        <div className="rn-big"><Frase n={n} />{f.legenda && <span className="rn-cap">{f.legenda}</span>}</div>
      ) : (
        <>
          <Frase n={n} />
          <Desenho f={f} s={story ? 172 : f.tipo === 'duplo' ? 112 : 132} num={story ? 42 : f.tipo === 'duplo' ? 29 : 33} />
        </>
      )}
      <span className="src">{n.revista.longa}, {diaCurto(n.data)} {n.data.getFullYear()}</span>
      <div className="rn-pf">
        {assinatura
          ? <div><b>{assinatura.nome}</b>{assinatura.crm && <span>{assinatura.crm}</span>}</div>
          : <div><span>Resumo para médicos</span></div>}
        <Logo />
      </div>
    </div>
  );
}

export default function Compartilhar({ nota, temaInicial, aoFechar, aoAvisar, inicial }: {
  nota: Nota;
  temaInicial: Tema;
  /** Ausente na página fora do app: lá não há para onde voltar. */
  aoFechar?: () => void;
  aoAvisar: (texto: string) => void;
  /** Na página fora do app: o que foi escolhido no app (lá não há sessão para buscar o perfil). */
  inicial?: { destino: Destino; assinatura: Assinatura | null; legenda: string | null; assinar: boolean };
}) {
  const [tema, setTema] = useState<Tema>(temaInicial);
  const [destino, setDestino] = useState<Destino>(inicial?.destino ?? 'whats');
  const [assinar, setAssinar] = useState(inicial?.assinar ?? true);
  const [texto, setTexto] = useState<string | null>(inicial?.legenda ?? null);
  const [editando, setEditando] = useState(false);
  const [pronta, setPronta] = useState<{ chave: string; arquivo: File | null } | null>(null);
  const [eu, setEu] = useState<Perfil | null>(null);
  const molde = useRef<HTMLDivElement>(null);
  // Dentro do app da Waid: sem folha de compartilhar, o botão vira link.
  const [naWebView] = useState(() => !inicial && temPonteNativa());
  const [token, setToken] = useState<string | null>(null);

  useEffect(() => {
    if (inicial) return;
    let vivo = true;
    void meuPerfil().then((p) => { if (vivo) setEu(p); });
    return () => { vivo = false; };
  }, [inicial]);

  useEffect(() => {
    if (!naWebView) return;
    let vivo = true;
    pedirLinkDeCompartilhar(nota.id)
      .then((r) => { if (vivo) setToken(r.token); })
      .catch(() => { if (vivo) aoAvisar('Não deu para preparar o link agora.'); });
    return () => { vivo = false; };
  }, [naWebView, nota.id, aoAvisar]);

  const D = DESTINOS.find((x) => x.k === destino) ?? DESTINOS[0];
  const formato = D.formato;
  const padrao = legenda(nota);
  const leg = texto ?? padrao;
  const nome = inicial ? inicial.assinatura?.nome ?? '' : eu?.name?.trim() ?? '';
  const crm = inicial ? inicial.assinatura?.crm ?? '' : eu?.crm && eu.crm_state ? `CRM-${eu.crm_state} ${eu.crm}` : '';
  const assinatura = assinar && nome ? { nome, crm } : null;
  const { w, h } = TAMANHO[formato];
  // Na página do navegador as escolhas já vieram do app: sobra o card e o botão.
  const pagina = inicial != null;
  const altura = pagina ? 420 : 300;
  const escala = altura / h;
  // No Stories o texto não vai no post: vai o link, para a figurinha de link.
  const linkDoRadar = `${window.location.origin}/artigo/${nota.id}`;
  const copiado = destino === 'stories' ? linkDoRadar : leg;
  const soTexto = destino === 'whats';
  const textoZap = `${leg}\n\n${linkDoRadar}`;
  const rotulo = destino === 'mais' ? 'Ver mais opções' : `Compartilhar no ${D.nome}`;

  // Tudo o que muda a imagem. A legenda não entra: vai à parte.
  const chave = [nota.id, tema, formato, assinatura?.nome ?? '', assinatura?.crm ?? ''].join('|');
  useEffect(() => {
    if (naWebView || soTexto) return;
    let vivo = true;
    // Espera o molde pintar com a escolha nova (e não gera a cada toque seguido).
    const t = setTimeout(() => {
      if (!molde.current) return;
      gerarImagem(molde.current, w, h, `radar-360-${nota.id}.png`)
        .catch(() => null)
        .then((arquivo) => { if (vivo) setPronta({ chave, arquivo }); });
    }, 250);
    return () => { vivo = false; clearTimeout(t); };
  }, [chave, w, h, nota.id, naWebView, soTexto]);

  const atual = pronta?.chave === chave ? pronta : null;
  const gerando = atual == null;

  const copiar = () => navigator.clipboard?.writeText(copiado).then(() => true, () => false) ?? Promise.resolve(false);
  const avisoDoCopiado = destino === 'stories' ? 'Link copiado: é só colar na figurinha.' : 'Legenda copiada: é só colar no post.';

  // Sem `await` antes do `share`: é o que mantém a permissão do toque.
  function compartilhar() {
    if (!atual) return;
    const arquivo = atual.arquivo;
    if (!arquivo) {
      aoAvisar('Não deu para gerar a imagem agora.');
      return;
    }
    // Antes do `share`, que gasta a permissão do toque.
    const copia = copiar();
    if (navigator.canShare?.({ files: [arquivo] })) {
      navigator.share({ files: [arquivo] }).then(
        async () => {
          if (pagina) aoAvisar('Pronto. Pode fechar esta janela e voltar ao app.');
          else if (await copia) aoAvisar(avisoDoCopiado);
          aoFechar?.();
        },
        async (e: unknown) => {
          if (e instanceof DOMException && e.name === 'AbortError') return;
          // Iframe sem permissão de compartilhar: cai para baixar.
          baixar(arquivo);
          aoAvisar((await copia) ? 'Imagem baixada e texto copiado.' : 'Imagem baixada.');
          aoFechar?.();
        },
      );
      return;
    }
    baixar(arquivo);
    void copia.then((copiou) => {
      aoAvisar(copiou ? 'Imagem baixada e texto copiado.' : 'Imagem baixada.');
      aoFechar?.();
    });
  }

  // O que foi escolhido aqui segue para a página no navegador. Depois do `#`:
  // nome, CRM e legenda não chegam ao servidor.
  const escolhas = new URLSearchParams({ d: destino, t: tema, a: assinar ? '1' : '0', n: nome, c: crm });
  if (texto != null) escolhas.set('l', texto);
  // Pelo domínio da API, que redireciona para a página: link para o próprio
  // domínio do Radar o app da Waid não abre (ver `abrir_compartilhamento`).
  const href = token ? `${API_BASE}/api/v1/news/compartilhar/${encodeURIComponent(token)}/abrir#${escolhas}` : null;

  return (
    <div className="kx" role="dialog" aria-modal="true" aria-label="Compartilhar">
      <header className="rd-hdr">
        {aoFechar && <button type="button" className="ib" aria-label="Fechar" onClick={aoFechar}><Icone n="x" /></button>}
        <b style={{ fontSize: 16 }}>{pagina ? 'Seu card está pronto' : 'Compartilhar'}</b>
      </header>
      <div className="rn-pv">
        <span />
        {soTexto ? (
          <div className="rd-zap" aria-label="Mensagem do WhatsApp">{textoZap}</div>
        ) : (
          <div className="rn-pvb" style={{ width: w * escala, height: altura }}>
            <div style={{ transform: `scale(${escala})` }}>
              <Peca n={nota} formato={formato} tema={tema} assinatura={assinatura} />
            </div>
          </div>
        )}
        {!soTexto && !pagina && (
          <div className="rn-sw">
            {TEMAS.map(([k, l]) => (
              <button type="button" key={k} className={tema === k ? 'on' : ''} aria-label={'Cor do card: ' + l}
                aria-pressed={tema === k} onClick={() => setTema(k)}><i className={'rn-' + k} /></button>
            ))}
          </div>
        )}
      </div>
      {destino === 'stories' ? (
        <div className="rn-r"><Icone n="copy" s={18} /><span>O link vai copiado, é só colar na figurinha</span></div>
      ) : pagina ? (
        <div className="rn-r"><Icone n="copy" s={18} /><span>A legenda vai copiada, é só colar no post</span></div>
      ) : (
        <button type="button" className="rn-r" onClick={() => setEditando(true)}>
          <Icone n="edit" s={18} /><span>{leg.split('\n')[0]}</span><em>Editar</em>
        </button>
      )}
      {nome && !soTexto && !pagina && (
        <button type="button" className="rn-r" role="switch" aria-checked={assinar} onClick={() => setAssinar(!assinar)}>
          <Icone n="user" s={18} /><span>{crm ? 'Assinar com nome e CRM' : 'Assinar com seu nome'}</span>
          <span className={'rd-sw' + (assinar ? ' on' : '')} />
        </button>
      )}
      {!pagina && <div className="rn-ds">
        {DESTINOS.map((x) => (
          <button type="button" key={x.k} className={destino === x.k ? 'on' : ''} aria-pressed={destino === x.k} onClick={() => setDestino(x.k)}>
            <i><svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={x.traco ?? 1.8} strokeLinecap="round" strokeLinejoin="round"><path d={x.d} /></svg></i>
            {x.nome}
          </button>
        ))}
      </div>}
      <div className="rn-acts" style={{ paddingTop: 6 }}>
        {soTexto ? (
          <a className="rn-b g" style={{ flex: 1, textDecoration: 'none' }} target="_blank" rel="noopener noreferrer"
            href={`https://wa.me/?text=${encodeURIComponent(textoZap)}`} onClick={() => aoFechar?.()}>
            <Icone n="share" s={19} />{rotulo}
          </a>
        ) : naWebView ? (
          href ? (
            // Link de verdade, e não `window.open`: é o toque num <a> que o app
            // da Waid manda para o navegador interno.
            <a className="rn-b g" style={{ flex: 1, textDecoration: 'none' }} href={href} target="_blank" rel="noopener noreferrer"
              onClick={() => { void copiar(); aoAvisar('Abrindo no navegador para compartilhar…'); }}>
              <Icone n="share" s={19} />{rotulo}
            </a>
          ) : (
            <button type="button" className="rn-b g" style={{ flex: 1 }} disabled><Icone n="share" s={19} />Preparando…</button>
          )
        ) : (
          <button type="button" className="rn-b g" style={{ flex: 1 }} onClick={compartilhar} disabled={gerando}>
            <Icone n="share" s={19} />{gerando ? 'Preparando a imagem…' : rotulo}
          </button>
        )}
      </div>
      {pagina && <p className="rd-dica">Toque para abrir o compartilhar do celular.</p>}

      {/* O molde em tamanho real, fora da tela: é dele que sai o PNG. */}
      <div className="rd-molde" aria-hidden="true">
        <div ref={molde}><Peca n={nota} formato={formato} tema={tema} assinatura={assinatura} /></div>
      </div>

      {editando && (
        <div className="rd-sheet-fundo" onClick={() => setEditando(false)}>
          <div className="rd-sheet" role="dialog" aria-label="Legenda" onClick={(e) => e.stopPropagation()}>
            <b>Legenda</b>
            <textarea className="rn-ta" aria-label="Legenda" value={leg} onChange={(e) => setTexto(e.target.value)} />
            <div style={{ display: 'flex', gap: 8 }}>
              <button type="button" className="rn-b o" onClick={() => setTexto(null)}>Restaurar</button>
              <button type="button" className="rn-b g" style={{ flex: 1 }} onClick={() => setEditando(false)}>Pronto</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
