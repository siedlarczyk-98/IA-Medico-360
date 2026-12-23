/**
 * Cliente da API de notícias.
 *
 * Todas as chamadas vão autenticadas. A versão anterior deste app identificava
 * o aluno por `?email=` na query string — aceitável quando ele só listava posts
 * públicos do WordPress, inviável agora que o feed é personalizado: um
 * identificador forjável significaria ler e alterar os temas de outra pessoa.
 */
import { getToken, sessaoExpirou } from '../lib/auth';
import { API_BASE, bearer } from '@shared/http/base';

export interface TemaCasado {
  slug: string;
  nome_pt: string;
}

export interface Tema {
  id: string;
  slug: string;
  nome_pt: string;
}

export interface TemaSugerido extends Tema {
  /** Titulos reais que o tema traria, mostrados no hover da linha. */
  amostra: string[];
  /** Fracao de colegas da especialidade que acompanham. So vem no modo social. */
  percentual: number | null;
}

/**
 * De onde vem a sugestao de temas.
 *
 * `curadoria` -> "Selecionamos para quem e de Cardiologia"
 * `social`    -> "O que os colegas de Cardiologia mais acompanham"
 *
 * A troca e automatica quando ha colegas suficientes da especialidade. Enquanto
 * nao ha, afirmar o que os colegas acompanham seria estatistica inventada.
 */
export type OrigemSugestao = 'curadoria' | 'social';

/**
 * Card do Radar 360 (formato em `app/news/services/news_card.py`). O redator
 * preenche, o sistema confere os números contra o abstract e o revisor confere
 * o texto. Nulo nos posts publicados antes do Radar.
 */
export interface CardRadar {
  figura: 'proporcao' | 'reducao_relativa' | 'dois_grupos' | 'melhora_piora' | 'so_frase';
  /** [antes, destaque, depois] */
  frase: [string, string, string];
  titulo_curto: string;
  achado: string;
  pontos: { rotulo: string; texto: string }[];
  valor?: number;
  valor_texto?: string;
  legenda?: string;
  medida?: string;
  grupos?: { nome: string; valor: number; valor_texto: string }[];
  itens?: { direcao: 'aumentou' | 'diminuiu' | 'sem_diferenca'; texto: string; alerta: boolean }[];
}

export interface Highlight {
  id: number;
  journal_slug: string;
  rewritten_title: string | null;
  /** Texto puro das primeiras linhas, para o card. O corpo só vem em /articles/{id}. */
  resumo: string | null;
  source_url: string | null;
  published_date: string | null;
  visible_at: string | null;
  /** Temas do usuário que casaram — o "por que estou vendo isto?" do card. */
  temas: TemaCasado[];
  /** Palavras-chave do usuario que casaram com o TEXTO deste artigo. */
  palavras: string[];
  /**
   * Item que entrou só para a tela não ficar vazia, vindo de temas adjacentes
   * à especialidade. Precisa ser exibido COMO TAL: é a diferença entre o
   * usuário confiar e não confiar no filtro.
   */
  preenchimento: boolean;
  /**
   * Relevância para os temas do usuário (0 a 1). Não é exibido: serve para a
   * tela escolher o destaque de capa.
   *
   * Opcional para a janela de deploy: um backend anterior à mudança não manda
   * este campo, e aí todos os itens ficam com 0 e a capa acaba sendo o
   * primeiro da lista — o mais recente, já que a lista é cronológica. É uma
   * degradação aceitável e temporária (a capa fica boa, só não é a mais
   * relevante), e é melhor do que a tela ficar sem capa nenhuma.
   */
  score?: number;
  /** Opcional pela janela de deploy: um backend anterior ao Radar não manda. */
  card?: CardRadar | null;
}

/** `sem_conteudo` = não publicaram nada. `sem_match` = os temas estão estreitos. */
export type MotivoVazio = 'sem_conteudo' | 'sem_match';

export interface Feed {
  itens: Highlight[];
  motivo_vazio: MotivoVazio | null;
}

export interface ArticleDetail {
  id: number;
  journal_slug: string;
  rewritten_title: string | null;
  rewritten_body: string | null;
  source_url: string | null;
  doi: string | null;
  authors: string | null;
  published_date: string | null;
  visible_at: string | null;
  card?: CardRadar | null;
}

/** O card de uma notícia, para a página de compartilhar fora do app (sem sessão). */
export interface Compartilhamento {
  id: number;
  journal_slug: string;
  rewritten_title: string | null;
  source_url: string | null;
  published_date: string | null;
  visible_at: string | null;
  card?: CardRadar | null;
  assunto: string | null;
}

export interface MeusTemas {
  ja_escolheu: boolean;
  selecionados: Tema[];
  sugeridos: TemaSugerido[];
  disponiveis: Tema[];
  origem_sugestao: OrigemSugestao;
  especialidade: string | null;
  /**
   * Primeiro nome, para a tela cumprimentar a pessoa. Pode ser null: o SSO de
   * embed cria o usuario so com e-mail, e o nome so existe para quem passou
   * pelo onboarding do app principal.
   */
  primeiro_nome: string | null;
}

export interface PalavraChave {
  termo: string;
  /** Quantos destaques o termo traz hoje. Zero fica VISIVEL, nao silencioso. */
  destaques: number;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(init.headers as Record<string, string> | undefined),
  };
  const token = getToken();
  Object.assign(headers, bearer(token));

  const res = await fetch(`${API_BASE}/api/v1${path}`, { ...init, headers });
  // 401 é sessão que acabou: entra de novo em vez de mostrar "Token expirado".
  if (res.status === 401) sessaoExpirou();
  if (!res.ok) {
    const detalhe = await res.json().catch(() => null);
    throw new Error(detalhe?.detail ?? `Erro ${res.status}`);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export function buscarFeed(limite = 30, todos = false): Promise<Feed> {
  if (limite === PRIMEIRA_PAGINA && !todos) {
    const adiantado = consumirFeedAdiantado();
    if (adiantado) return adiantado;
  }
  return request<Feed>(`/news/highlights?limite=${limite}&todos=${todos}`);
}

// ── Primeira página do feed adiantada (C24 do plano-correcoes-2) ────────────
//
// O app buscava os temas do médico, esperava, e só então montava o feed e
// pedia os destaques: duas idas ao servidor em fila. `adiantarFeed` dispara a
// primeira página (30, "Para você") junto com os temas, e o feed, ao montar,
// recebe essa mesma busca.
//
// Vale UMA vez e por pouco tempo: se o médico foi primeiro à escolha de temas,
// o feed pedido antes já não é o dele quando voltar.

const PRIMEIRA_PAGINA = 30;
const VALIDADE_ADIANTADO_MS = 30_000;
let feedAdiantado: { promessa: Promise<Feed>; em: number } | null = null;

export function adiantarFeed(): void {
  const promessa = request<Feed>(`/news/highlights?limite=${PRIMEIRA_PAGINA}&todos=false`);
  // Ninguém pode estar esperando ainda: sem isto, uma falha antes de o feed
  // montar vira rejeição solta. Quem consumir recebe a promessa original.
  promessa.catch(() => {});
  feedAdiantado = { promessa, em: Date.now() };
}

function consumirFeedAdiantado(): Promise<Feed> | null {
  const adiantado = feedAdiantado;
  feedAdiantado = null;
  if (!adiantado || Date.now() - adiantado.em > VALIDADE_ADIANTADO_MS) return null;
  return adiantado.promessa;
}

export function buscarArtigo(id: number): Promise<ArticleDetail> {
  return request<ArticleDetail>(`/news/articles/${id}`);
}

/**
 * Token para abrir a peça no navegador do celular. No app da Waid o Radar roda
 * numa WebView, sem folha de compartilhar; no navegador interno do app ela existe.
 */
export function pedirLinkDeCompartilhar(articleId: number): Promise<{ token: string }> {
  return request<{ token: string }>(`/news/articles/${articleId}/compartilhar`, { method: 'POST' });
}

/** Público: a página de compartilhar não tem a sessão do app. */
export function buscarCompartilhamento(token: string): Promise<Compartilhamento> {
  return request<Compartilhamento>(`/news/compartilhar/${encodeURIComponent(token)}`);
}

export function buscarMeusTemas(): Promise<MeusTemas> {
  return request<MeusTemas>('/news/me/topics');
}

export function salvarMeusTemas(topicIds: string[]): Promise<MeusTemas> {
  // Temas novos, feed novo: o adiantado foi pedido com os antigos.
  feedAdiantado = null;
  return request<MeusTemas>('/news/me/topics', {
    method: 'PUT',
    body: JSON.stringify({ topic_ids: topicIds }),
  });
}

export type Frequencia = 'diario' | 'semanal';
export type Faixa = 'manha' | 'tarde' | 'noite';

/** Quando o médico quer receber o digest. `dia_semana` só vale no semanal
 *  (0 = segunda, como o `weekday()` do Python). */
export interface AgendaDigest {
  frequencia: Frequencia;
  dia_semana: number;
  faixa: Faixa;
}

export interface PreferenciasNoticias {
  email: boolean;
  /** Opcional de propósito: um backend anterior à agenda por usuário não manda o
   *  campo. No deploy os frontends costumam entrar no ar ANTES do backend (que
   *  baixa o spaCy no build), e ler `agenda.frequencia` de `undefined` deixava a
   *  tela de temas em branco durante o descompasso (item 79). */
  agenda?: AgendaDigest;
}

export function buscarPreferencias(): Promise<PreferenciasNoticias> {
  return request<PreferenciasNoticias>('/news/me/preferences');
}

/** `agenda` é opcional: mandando só `email`, o backend PRESERVA a agenda que a
 *  pessoa já tinha. É o que impede o botão de desligar de zerar o horário
 *  escolhido — quem religasse depois passaria a receber noutra hora sem nunca
 *  ter pedido. */
export function salvarPreferencias(
  email: boolean,
  agenda?: AgendaDigest,
): Promise<PreferenciasNoticias> {
  return request<PreferenciasNoticias>('/news/me/preferences', {
    method: 'PUT',
    body: JSON.stringify(agenda ? { email, agenda } : { email }),
  });
}

export function buscarFavoritos(): Promise<{ article_ids: number[] }> {
  return request<{ article_ids: number[] }>('/news/favorites');
}

export function alternarFavorito(articleId: number): Promise<{ article_ids: number[] }> {
  return request<{ article_ids: number[] }>('/news/favorites/toggle', {
    method: 'POST',
    body: JSON.stringify({ article_id: articleId }),
  });
}

/**
 * "Não é do meu interesse". É a única fonte de dado real para corrigir o
 * mapeamento tema<->especialidade — sem ela, ajustar a taxonomia vira palpite.
 */
export function naoInteressa(articleId: number, topicSlug?: string): Promise<void> {
  return request<void>('/news/feedback/nao-interessa', {
    method: 'POST',
    body: JSON.stringify({ article_id: articleId, topic_slug: topicSlug ?? null }),
  });
}

// ── Palavras-chave ──────────────────────────────────────────────────────────

export function buscarPalavras(): Promise<PalavraChave[]> {
  return request<PalavraChave[]>('/news/me/keywords');
}

/**
 * Quantos destaques o termo traria, ANTES de salvar.
 *
 * E o que impede a palavra-chave de ser um ato de fe: quem digita "IC" ve zero
 * na hora e corrige, em vez de descobrir em duas semanas que nunca chegou nada.
 */
export function preverPalavra(termo: string): Promise<{ termo: string; destaques: number }> {
  return request<{ termo: string; destaques: number }>(
    `/news/keywords/preview?termo=${encodeURIComponent(termo)}`
  );
}

export function adicionarPalavra(termo: string): Promise<PalavraChave[]> {
  return request<PalavraChave[]>('/news/me/keywords', {
    method: 'POST',
    body: JSON.stringify({ termo }),
  });
}

export function removerPalavra(termo: string): Promise<PalavraChave[]> {
  return request<PalavraChave[]>(`/news/me/keywords/${encodeURIComponent(termo)}`, {
    method: 'DELETE',
  });
}
