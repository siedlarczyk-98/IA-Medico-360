/**
 * As peças do card: anel, corte, dois anéis, setas e a frase.
 * Portadas do design (RnRing, RnTroca, RnFig, RnFrase em m360-noticias-uma.jsx).
 */
import type { Figura, Nota } from './dados';

const ICONES = {
  chevL: 'M15 6l-6 6 6 6',
  chevR: 'M9 6l6 6-6 6',
  chevD: 'M6 9l6 6 6-6',
  share: 'M12 15V3M8 7l4-4 4 4M5 12v7a1 1 0 001 1h12a1 1 0 001-1v-7',
  ext: 'M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 01-1 1H5a1 1 0 01-1-1V7a1 1 0 011-1h5',
  heart: 'M12 20s-7-4.4-7-10a4 4 0 017-2.6A4 4 0 0119 10c0 5.6-7 10-7 10z',
  bino: 'M6 18a3 3 0 100-6 3 3 0 000 6zM18 18a3 3 0 100-6 3 3 0 000 6zM9 14h6M4 13l2-8h3l1 7M20 13l-2-8h-3l-1 7',
  sliders: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4',
  x: 'M6 6l12 12M18 6L6 18',
  edit: 'M4 20h4L19 9l-4-4L4 16zM13 7l4 4',
  user: 'M12 4a4 4 0 110 8 4 4 0 010-8zM4 21a8 8 0 0116 0',
  up: 'M12 19V5M5 12l7-7 7 7',
  copy: 'M9 9h10a1 1 0 011 1v10a1 1 0 01-1 1H9a1 1 0 01-1-1V10a1 1 0 011-1zM16 9V5a1 1 0 00-1-1H5a1 1 0 00-1 1v10a1 1 0 001 1h3',
} as const;

export function Icone({ n, s = 20, cheio = false }: { n: keyof typeof ICONES; s?: number; cheio?: boolean }) {
  return (
    <svg aria-hidden="true" width={s} height={s} viewBox="0 0 24 24" fill={cheio ? 'currentColor' : 'none'}
      stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round">
      <path d={ICONES[n]} />
    </svg>
  );
}

type Seta = 'up' | 'down' | 'eq';

function Arco({ k, alerta, s }: { k: Seta; alerta?: boolean; s?: number }) {
  const cor = alerta ? 'var(--c-warn)' : k === 'eq' ? 'var(--c-arc2)' : 'var(--c-arc)';
  const d = k === 'down' ? 'M11 6A43 43 0 0054 49' : k === 'up' ? 'M6 49A43 43 0 0049 6' : 'M6 20H54M6 40H54';
  return (
    <svg aria-hidden="true" viewBox="0 0 60 60" width={s} height={s} fill="none" style={{ stroke: cor }} strokeWidth={k === 'eq' ? 11 : 14}>
      <path d={d} />
    </svg>
  );
}

// As cores vêm das variáveis do tema (`var(--c-arc)`). Na exportação para PNG
// elas são resolvidas antes (ver `Compartilhar`), senão o anel sumia da imagem.
export function Anel({ f, s = 190, num = 46 }: { f: Figura; s?: number; num?: number }) {
  if (f.tipo !== 'anel' && f.tipo !== 'corte' && f.tipo !== 'duplo') return null;
  const g = 28, g2 = 18;
  const arco = (r: number, len: number, cor: string, w: number) => (
    <circle className="rn-a" cx="100" cy="100" r={r} fill="none" style={{ stroke: cor }} strokeWidth={w}
      pathLength="100" strokeDasharray={`${len} 100`} transform="rotate(-90 100 100)" />
  );
  const trilho = (r: number, w: number) => <circle cx="100" cy="100" r={r} fill="none" style={{ stroke: 'var(--c-track)' }} strokeWidth={w} />;

  let tamanho = num;
  if (f.tipo === 'duplo') tamanho = num * (Math.max(f.t1.length, f.t2.length) > 3 ? 0.54 : 0.62);
  else if (f.tipo === 'corte') tamanho = num * 0.8;
  else if (f.grande.length > 3) tamanho = num * 0.72;

  return (
    <span className="rn-ring" style={{ width: s, height: s }}>
      <svg aria-hidden="true" viewBox="0 0 200 200">
        {f.tipo === 'anel' && <>{trilho(84, g)}{arco(84, f.n, 'var(--c-arc)', g)}</>}
        {f.tipo === 'duplo' && <>{trilho(88, g2)}{arco(88, f.n, 'var(--c-arc)', g2)}{trilho(64, g2)}{arco(64, f.n2, 'var(--c-arc2)', g2)}</>}
        {f.tipo === 'corte' && (
          <>
            <circle cx="100" cy="100" r="82" fill="none" style={{ stroke: 'var(--c-track)' }} strokeWidth={g} pathLength="100"
              strokeDasharray={`${100 - f.n} 100`} transform={`rotate(${-90 + f.n * 3.6} 100 100)`} />
            <g transform={`translate(${Math.sin((f.n * Math.PI) / 100) * 9} ${-Math.cos((f.n * Math.PI) / 100) * 9})`}>
              {arco(82, f.n, 'var(--c-arc)', g)}
            </g>
          </>
        )}
      </svg>
      <span className="rn-num" style={{ fontSize: tamanho }}>
        {f.tipo === 'duplo'
          ? <><span style={{ color: 'var(--c-arc)' }}>{f.t1}</span><span style={{ color: 'var(--c-n2, var(--c-arc2))' }}>{f.t2}</span></>
          : f.grande}
      </span>
    </span>
  );
}

export function Troca({ f }: { f: Figura }) {
  if (f.tipo !== 'troca') return null;
  return (
    <span className="rn-tr">
      {f.linhas.map((l) => <span key={l.texto}><Arco k={l.seta} alerta={l.alerta} />{l.texto}</span>)}
    </span>
  );
}

/** O desenho com a legenda, como aparece no story. */
export function Desenho({ f, s, num }: { f: Figura; s?: number; num?: number }) {
  if (f.tipo === 'troca') return <span className="rn-fig"><Troca f={f} /></span>;
  if (f.tipo === 'frase') return null;
  return (
    <span className="rn-fig">
      <Anel f={f} s={s} num={num} />
      {f.tipo === 'duplo' ? (
        <>
          {f.medida && <span className="rn-cap">{f.medida}</span>}
          <span className="rn-cap rn-cap2">
            <span><u style={{ background: 'var(--c-arc)' }} />{f.nomes[0]}</span>
            <span><u style={{ background: 'var(--c-arc2)' }} />{f.nomes[1]}</span>
          </span>
        </>
      ) : <span className="rn-cap">{f.legenda}</span>}
    </span>
  );
}

export function Frase({ n, como: Tag = 'span' }: { n: Nota; como?: 'span' | 'h1' }) {
  return <Tag className="rn-fr">{n.frase[0]}{n.frase[1] && <em>{n.frase[1]}</em>}{n.frase[2]}</Tag>;
}

/** O miolo do story: frase e desenho, ou a frase grande quando não há número. */
export function Miolo({ n }: { n: Nota }) {
  if (n.figura.tipo === 'frase') {
    return (
      <span className="rn-big">
        <Frase n={n} />
        {n.figura.legenda && <span className="rn-cap">{n.figura.legenda}</span>}
      </span>
    );
  }
  return <><Frase n={n} /><Desenho f={n.figura} /></>;
}
