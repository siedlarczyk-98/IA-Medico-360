/**
 * A fonte da peça, embutida UMA vez por sessão. Sem isto o html-to-image, a
 * cada imagem, relia todas as folhas de estilo e embutia as quatro variantes
 * da Plus Jakarta (latin, latin-ext, cirílico, vietnamita): era a maior parte
 * da espera de "Preparando a imagem…" no celular. O português cabe no latin.
 */
const fonteLatina = new URL('./plus-jakarta-sans-latin.woff2', import.meta.url).href;
let fontes: Promise<string> | null = null;
export function fonteEmbutida(): Promise<string> {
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

/** Chamado quando o Radar abre: a fonte já chega antes do primeiro toque em Compartilhar. */
export function aquecerFonte() {
  void fonteEmbutida().catch(() => {});
}
