/**
 * O primeiro desenho dos sete apps, antes do JavaScript (C23 do
 * plano-correcoes-2).
 *
 * Dentro da Waid o iframe ficava branco até o bundle chegar e, no chat, até a
 * rota preguiçosa chegar também (`Suspense fallback={null}`). Três coisas
 * atrasavam a primeira pintura: `#root` vazio, o CSS do Google Fonts (que
 * bloqueia a renderização e sai para outro domínio) e a conexão com a API, só
 * aberta quando o JavaScript pedia.
 *
 * Lê os `index.html` pelo caminho: fica fora do `tsc` do build (ver o
 * `exclude` do `tsconfig.app.json`), porque o Docker copia só este app.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const APPS = [
  'frontend-app', 'calculadoras-app', 'noticias-app', 'dea-app',
  'lp-contabilidade', 'lp-financas', 'lp-parceiros',
];

function html(app: string): string {
  return readFileSync(resolve(__dirname, '../../..', app, 'index.html'), 'utf-8');
}

describe.each(APPS)('%s/index.html', (app) => {
  it('desenha a espera dentro de #root, sem depender do JavaScript', () => {
    const doc = new DOMParser().parseFromString(html(app), 'text/html');
    const espera = doc.querySelector('#root > .m360-espera[role="status"]');
    expect(espera).not.toBeNull();
    expect(doc.querySelector('style')?.textContent).toContain('.m360-espera');
  });

  it('não bloqueia a pintura no CSS do Google Fonts', () => {
    expect(html(app)).not.toContain('fonts.googleapis.com');
  });

  it('traz a fonte no bundle', () => {
    const main = readFileSync(resolve(__dirname, '../../..', app, 'src/main.tsx'), 'utf-8');
    expect(main).toContain("import '@fontsource-variable/plus-jakarta-sans'");
  });
});
