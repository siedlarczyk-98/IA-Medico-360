/**
 * Do que a API devolve para o que o Radar desenha.
 *
 * O card vem pronto do backend (`app/news/services/news_card.py`): o redator
 * preenche os campos, o sistema confere os números contra o abstract e o
 * revisor confere o texto. Aqui só se traduz para o desenho. Post sem card
 * (publicado antes do Radar) vira "só a frase", com o título.
 */
import type { ArticleDetail, CardRadar, Compartilhamento, Highlight } from '../api/news';

export interface Revista {
  slug: string;
  curta: string;
  longa: string;
  /** Dia da semana em que sai (0 = domingo, como o `getDay()`). */
  dia: number;
}

export const REVISTAS: Revista[] = [
  { slug: 'lancet', curta: 'The Lancet', longa: 'The Lancet', dia: 1 },
  { slug: 'jama', curta: 'JAMA', longa: 'JAMA', dia: 2 },
  { slug: 'nature_medicine', curta: 'Nature Medicine', longa: 'Nature Medicine', dia: 3 },
  { slug: 'nejm', curta: 'NEJM', longa: 'New England Journal of Medicine', dia: 4 },
  { slug: 'bmj', curta: 'The BMJ', longa: 'The BMJ', dia: 5 },
];

export function revista(slug: string): Revista {
  return REVISTAS.find((r) => r.slug === slug) ?? { slug, curta: slug, longa: slug, dia: -1 };
}

/** O desenho do card, já no formato que as peças desenham. */
export type Figura =
  | { tipo: 'anel' | 'corte'; n: number; grande: string; legenda: string }
  | { tipo: 'duplo'; n: number; n2: number; t1: string; t2: string; medida: string; nomes: [string, string] }
  | { tipo: 'troca'; linhas: { seta: 'up' | 'down' | 'eq'; texto: string; alerta: boolean }[] }
  | { tipo: 'frase'; legenda: string };

export interface Nota {
  id: number;
  /** Frase com o trecho em destaque no meio: [antes, destaque, depois]. */
  frase: [string, string, string];
  tituloCurto: string;
  achado: string;
  pontos: { rotulo: string; texto: string }[];
  figura: Figura;
  /** Rótulo de cima do card: o tema que casou ou, sem ele, a revista. */
  assunto: string;
  revista: Revista;
  /** Dia local da publicação no app, `AAAA-MM-DD`. */
  dia: string;
  data: Date;
  preenchimento: boolean;
  fonte: string | null;
}

const pct = (v: number) => Math.max(0, Math.min(100, v));

const SETA = { aumentou: 'up', diminuiu: 'down', sem_diferenca: 'eq' } as const;

export function figuraDoCard(card: CardRadar): Figura {
  switch (card.figura) {
    case 'proporcao':
    case 'reducao_relativa':
      if (card.valor != null && card.valor_texto) {
        return {
          tipo: card.figura === 'proporcao' ? 'anel' : 'corte',
          n: pct(card.valor),
          grande: card.valor_texto,
          legenda: card.legenda ?? '',
        };
      }
      break;
    case 'dois_grupos': {
      const [a, b] = card.grupos ?? [];
      if (a && b) {
        return {
          tipo: 'duplo', n: pct(a.valor), n2: pct(b.valor), t1: a.valor_texto, t2: b.valor_texto,
          medida: card.medida ?? '', nomes: [a.nome, b.nome],
        };
      }
      break;
    }
    case 'melhora_piora':
      if (card.itens?.length) {
        return {
          tipo: 'troca',
          linhas: card.itens.map((i) => ({ seta: SETA[i.direcao] ?? 'eq', texto: i.texto, alerta: i.alerta })),
        };
      }
      break;
  }
  return { tipo: 'frase', legenda: card.legenda ?? '' };
}

function diaLocal(d: Date): string {
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export const hoje = () => diaLocal(new Date());

/** Primeira frase do resumo, para a linha de baixo da lista de quem não tem card. */
function primeiraFrase(texto: string | null): string {
  if (!texto) return '';
  const frase = texto.split(/(?<=[.!?])\s/)[0] ?? texto;
  return frase.length > 110 ? frase.slice(0, 107).trimEnd() + '…' : frase;
}

interface Base {
  id: number;
  journal_slug: string;
  rewritten_title: string | null;
  source_url: string | null;
  published_date: string | null;
  visible_at: string | null;
  card?: CardRadar | null;
}

function montar(a: Base, extra: { assunto?: string; resumo: string | null; preenchimento: boolean }): Nota {
  const titulo = a.rewritten_title ?? '(sem título)';
  const data = new Date(a.visible_at ?? a.published_date ?? Date.now());
  const rev = revista(a.journal_slug);
  const card = a.card;
  return {
    id: a.id,
    frase: card ? card.frase : [titulo, '', ''],
    tituloCurto: card?.titulo_curto ?? titulo,
    achado: card?.achado ?? primeiraFrase(extra.resumo),
    pontos: card?.pontos ?? [],
    figura: card ? figuraDoCard(card) : { tipo: 'frase', legenda: '' },
    assunto: extra.assunto ?? rev.curta,
    revista: rev,
    dia: diaLocal(data),
    data,
    preenchimento: extra.preenchimento,
    fonte: a.source_url,
  };
}

export const notaDoFeed = (h: Highlight): Nota =>
  montar(h, { assunto: h.temas[0]?.nome_pt, resumo: h.resumo, preenchimento: h.preenchimento });

export const notaDoArtigo = (a: ArticleDetail | Compartilhamento): Nota =>
  montar(a, { assunto: ('assunto' in a ? a.assunto : null) ?? undefined, resumo: null, preenchimento: false });

const DIAS = ['Domingo', 'Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado'];
const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'];

const deDia = (dia: string) => {
  const [a, m, d] = dia.split('-').map(Number);
  return new Date(a, m - 1, d);
};

/** "Quarta, 23 dez" */
export function rotuloDia(dia: string): string {
  const d = deDia(dia);
  return `${DIAS[d.getDay()]}, ${d.getDate()} ${MESES[d.getMonth()]}`;
}

/** "23 dez" */
export const diaCurto = (d: Date) => `${d.getDate()} ${MESES[d.getMonth()]}`;

/** "Amanhã é dia de NEJM." — ou segunda, quando amanhã é fim de semana. */
export function proximaEdicao(dia: string): string {
  const d = deDia(dia);
  for (let k = 1; k <= 7; k++) {
    const r = REVISTAS.find((x) => x.dia === (d.getDay() + k) % 7);
    if (r) return `${k === 1 ? 'Amanhã' : DIAS[(d.getDay() + k) % 7]} é dia de ${r.curta}.`;
  }
  return '';
}

export interface Edicao {
  dia: string;
  revistas: string;
  notas: Nota[];
}

/** Agrupa por dia, do mais recente para o mais antigo. */
export function porDia(notas: Nota[]): Edicao[] {
  const mapa = new Map<string, Nota[]>();
  for (const n of [...notas].sort((a, b) => b.data.getTime() - a.data.getTime())) {
    mapa.set(n.dia, [...(mapa.get(n.dia) ?? []), n]);
  }
  return [...mapa].map(([dia, lista]) => ({
    dia,
    revistas: [...new Set(lista.map((n) => n.revista.curta))].join(' e '),
    notas: lista,
  }));
}

/** Legenda do compartilhamento: a frase, o achado e a fonte, como no design. */
export function legenda(n: Nota): string {
  const frase = n.frase.join('').replace(/\s+/g, ' ').trim();
  const ponto = (s: string) => (/[.?!]$/.test(s) ? s : s + '.');
  const linhas = [ponto(frase)];
  if (n.achado) linhas.push(ponto(n.achado));
  linhas.push('', `${n.revista.longa}, ${diaCurto(n.data)} ${n.data.getFullYear()}.`, 'Resumo no Radar 360, do Médico 360.');
  return linhas.join('\n');
}
