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
 * A imagem é gerada ANTES do toque, a cada mudança de cor, formato ou
 * assinatura. O navegador só abre a folha de compartilhar logo depois de um
 * toque (no iPhone, sem nenhum `await` no meio); gerar a imagem no clique leva
 * ~1 s, e a folha não abria: caía no download.
 */
import { useEffect, useRef, useState } from 'react';
import { toBlob } from 'html-to-image';

import { API_BASE } from '@shared/http/base';
import { buscarPerfil } from '@shared/onboarding/api';
import type { Perfil } from '@shared/onboarding/tipos';
import { getToken } from '../lib/auth';
import { diaCurto, legenda, type Nota } from './dados';
import { LOGO_PATHS, LOGO_VIEWBOX } from './logo';
import { Desenho, Frase, Icone } from './pecas';

type Tema = 'noite' | 'menta' | 'claro';
type Formato = 'post' | 'story';

const TEMAS: [Tema, string][] = [['noite', 'Escuro'], ['menta', 'Menta'], ['claro', 'Claro']];
const FORMATOS: { k: Formato; nome: string; d: string }[] = [
  { k: 'post', nome: 'Post', d: 'M5 4h14a1 1 0 011 1v14a1 1 0 01-1 1H5a1 1 0 01-1-1V5a1 1 0 011-1zM4 15l4.5-4.5 5 5L16 13l4 4M15.5 8v.3' },
  { k: 'story', nome: 'Stories', d: 'M12 8.5v7M8.5 12h7M9.5 3.4a9 9 0 015 0M18.4 5.7a9 9 0 012.4 4.4M20.8 14a9 9 0 01-2.4 4.4M14.5 20.6a9 9 0 01-5 0M5.6 18.4A9 9 0 013.2 14M3.2 10a9 9 0 012.4-4.4' },
];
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

export default function Compartilhar({ nota, temaInicial, aoFechar, aoAvisar }: {
  nota: Nota;
  temaInicial: Tema;
  aoFechar: () => void;
  aoAvisar: (texto: string) => void;
}) {
  const [tema, setTema] = useState<Tema>(temaInicial);
  const [formato, setFormato] = useState<Formato>('post');
  const [assinar, setAssinar] = useState(true);
  const [texto, setTexto] = useState<string | null>(null);
  const [editando, setEditando] = useState(false);
  const [pronta, setPronta] = useState<{ chave: string; arquivo: File | null } | null>(null);
  const [eu, setEu] = useState<Perfil | null>(null);
  const molde = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let vivo = true;
    void meuPerfil().then((p) => { if (vivo) setEu(p); });
    return () => { vivo = false; };
  }, []);

  const padrao = legenda(nota);
  const leg = texto ?? padrao;
  const nome = eu?.name?.trim() ?? '';
  const crm = eu?.crm && eu.crm_state ? `CRM-${eu.crm_state} ${eu.crm}` : '';
  const assinatura = assinar && nome ? { nome, crm } : null;
  const { w, h } = TAMANHO[formato];
  const altura = 300;
  const escala = altura / h;

  // Tudo o que muda a imagem. A legenda não entra: vai à parte.
  const chave = [nota.id, tema, formato, assinatura?.nome ?? '', assinatura?.crm ?? ''].join('|');
  useEffect(() => {
    let vivo = true;
    // Espera o molde pintar com a escolha nova (e não gera a cada toque seguido).
    const t = setTimeout(() => {
      if (!molde.current) return;
      gerarImagem(molde.current, w, h, `radar-360-${nota.id}.png`)
        .catch(() => null)
        .then((arquivo) => { if (vivo) setPronta({ chave, arquivo }); });
    }, 250);
    return () => { vivo = false; clearTimeout(t); };
  }, [chave, w, h, nota.id]);

  const atual = pronta?.chave === chave ? pronta : null;
  const gerando = atual == null;

  // Sem `await` antes do `share`: é o que mantém a permissão do toque.
  function compartilhar() {
    if (!atual) return;
    const arquivo = atual.arquivo;
    if (!arquivo) {
      aoAvisar('Não deu para gerar a imagem agora.');
      return;
    }
    // O Instagram ignora o texto que vai junto da imagem: a legenda vai copiada
    // para colar no post. Antes do `share`, que gasta a permissão do toque.
    const copia = navigator.clipboard?.writeText(leg).then(() => true, () => false) ?? Promise.resolve(false);
    if (navigator.canShare?.({ files: [arquivo] })) {
      navigator.share({ files: [arquivo] }).then(
        async () => {
          if (await copia) aoAvisar('Legenda copiada: é só colar no post.');
          aoFechar();
        },
        async (e: unknown) => {
          if (e instanceof DOMException && e.name === 'AbortError') return;
          // Iframe sem permissão de compartilhar: cai para baixar.
          baixar(arquivo);
          aoAvisar((await copia) ? 'Imagem baixada e legenda copiada.' : 'Imagem baixada.');
          aoFechar();
        },
      );
      return;
    }
    baixar(arquivo);
    void copia.then((copiou) => {
      aoAvisar(copiou ? 'Imagem baixada e legenda copiada.' : 'Imagem baixada.');
      aoFechar();
    });
  }

  return (
    <div className="kx" role="dialog" aria-modal="true" aria-label="Compartilhar">
      <header className="rd-hdr">
        <button type="button" className="ib" aria-label="Fechar" onClick={aoFechar}><Icone n="x" /></button>
        <b style={{ fontSize: 16 }}>Compartilhar</b>
      </header>
      <div className="rn-pv">
        <span />
        <div className="rn-pvb" style={{ width: w * escala, height: altura }}>
          <div style={{ transform: `scale(${escala})` }}>
            <Peca n={nota} formato={formato} tema={tema} assinatura={assinatura} />
          </div>
        </div>
        <div className="rn-sw">
          {TEMAS.map(([k, l]) => (
            <button type="button" key={k} className={tema === k ? 'on' : ''} aria-label={'Cor do card: ' + l}
              aria-pressed={tema === k} onClick={() => setTema(k)}><i className={'rn-' + k} /></button>
          ))}
        </div>
      </div>
      <button type="button" className="rn-r" onClick={() => setEditando(true)}>
        <Icone n="edit" s={18} /><span>{leg.split('\n')[0]}</span><em>Editar</em>
      </button>
      {nome && (
        <button type="button" className="rn-r" role="switch" aria-checked={assinar} onClick={() => setAssinar(!assinar)}>
          <Icone n="user" s={18} /><span>{crm ? 'Assinar com nome e CRM' : 'Assinar com seu nome'}</span>
          <span className={'rd-sw' + (assinar ? ' on' : '')} />
        </button>
      )}
      <div className="rn-ds">
        {FORMATOS.map((x) => (
          <button type="button" key={x.k} className={formato === x.k ? 'on' : ''} aria-pressed={formato === x.k} onClick={() => setFormato(x.k)}>
            <i><svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round"><path d={x.d} /></svg></i>
            {x.nome}
          </button>
        ))}
      </div>
      <div className="rn-acts" style={{ paddingTop: 6 }}>
        <button type="button" className="rn-b g" style={{ flex: 1 }} onClick={compartilhar} disabled={gerando}>
          <Icone n="share" s={19} />{gerando ? 'Preparando a imagem…' : 'Compartilhar'}
        </button>
      </div>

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
