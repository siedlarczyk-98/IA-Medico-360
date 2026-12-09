/**
 * Copia texto para a área de transferência, também dentro do iframe da Waid.
 *
 * POR QUE NÃO SÓ `navigator.clipboard.writeText`
 * ---------------------------------------------
 * Dentro de um iframe de outra origem, a API de clipboard só funciona se a
 * página que embute declarar `allow="clipboard-write"` no `<iframe>` — e o
 * iframe é da Waid, não nosso. Sem isso a promessa rejeita (NotAllowedError) e
 * o botão "não faz nada". O `execCommand('copy')` com uma `<textarea>`
 * temporária não passa por essa política: é obsoleto, mas segue funcionando em
 * todos os navegadores e WebViews que atendemos.
 *
 * A ordem é: `execCommand` primeiro, e SÍNCRONO. O Safari só aceita o comando
 * dentro do gesto do usuário; depois de um `await` (esperando a API moderna
 * falhar) ele já não vale mais. A API moderna fica como segunda tentativa, para
 * o dia em que algum navegador remover o `execCommand`.
 */
export async function copiarTexto(texto: string): Promise<boolean> {
  if (copiarPorSelecao(texto)) return true;
  try {
    await navigator.clipboard.writeText(texto);
    return true;
  } catch {
    return false;
  }
}

function copiarPorSelecao(texto: string): boolean {
  const area = document.createElement('textarea');
  area.value = texto;
  // `readonly` evita o teclado virtual subir no celular; 16px evita o zoom do
  // iOS ao focar; fora da tela para não piscar nada.
  area.setAttribute('readonly', '');
  area.style.position = 'fixed';
  area.style.top = '0';
  area.style.left = '-9999px';
  area.style.fontSize = '16px';
  area.style.opacity = '0';
  document.body.appendChild(area);

  // Guarda o foco para devolvê-lo: copiar não pode tirar o cursor do campo de pergunta.
  const focoAnterior = document.activeElement as HTMLElement | null;
  try {
    area.focus({ preventScroll: true });
    area.select();
    area.setSelectionRange(0, texto.length); // iOS ignora o `select()`
    return document.execCommand('copy');
  } catch {
    return false;
  } finally {
    document.body.removeChild(area);
    focoAnterior?.focus?.({ preventScroll: true });
  }
}

/**
 * Texto da resposta para colar fora daqui.
 *
 * O modelo escreve Markdown. Colado num prontuário ou no WhatsApp, `**Conduta:**`
 * e `## Diagnóstico` viram ruído. Tira só o que é inequívoco — marcadores de
 * negrito e de título — e deixa o resto como está: listas com `-` e números já
 * leem bem em texto puro, e as tabelas ficam com `|`, que ainda se lê melhor do
 * que uma tabela achatada sem separador. Itálico com um `*` só NÃO sai: o
 * asterisco sozinho aparece em dose e conta ("2 * 500 mg") e não dá para
 * distinguir com segurança.
 */
export function textoParaCopiar(markdown: string): string {
  return markdown
    .replace(/\*\*(.+?)\*\*/g, '$1')
    .replace(/__(.+?)__/g, '$1')
    .replace(/^#{1,6}\s+/gm, '')
    .trim();
}
