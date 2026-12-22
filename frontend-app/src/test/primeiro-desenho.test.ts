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
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import MedicoLogoAnimada from '@shared/design/MedicoLogoAnimada';

const APPS = [
  'frontend-app', 'calculadoras-app', 'noticias-app', 'dea-app',
  // As três páginas de captação: um app só, um `index.html` (C34).
  'lp',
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

  it('a espera é a logo se montando, igual à da TelaDeEspera', () => {
    // Cópia literal do que o componente desenha: se a logo mudar, este teste
    // aponta os index.html que ficaram para trás. As landing pages têm fundo
    // escuro.
    const variante = app === 'lp' ? 'escuro' : 'claro';
    const logo = renderToStaticMarkup(createElement(MedicoLogoAnimada, {
      idBase: 'm360-espera', girando: true, width: 200, variante,
    }));
    expect(html(app)).toContain(logo);
    expect(html(app)).not.toContain('m360-espera-giro');
  });

  it('marca quando a logo começou, para o React continuar dali', () => {
    const doc = new DOMParser().parseFromString(html(app), 'text/html');
    const script = doc.querySelector('#root > .m360-espera script');
    expect(script?.textContent).toBe('window.__m360Inicio=performance.now()');
  });

  it('não bloqueia a pintura no CSS do Google Fonts', () => {
    expect(html(app)).not.toContain('fonts.googleapis.com');
  });

  it('abre a conexão com a API antes do JavaScript pedir', () => {
    const doc = new DOMParser().parseFromString(html(app), 'text/html');
    const link = doc.querySelector('link[rel="preconnect"][href="%VITE_API_URL%"]');
    expect(link).not.toBeNull();
    // A conexão só é reaproveitada se o modo de credenciais bater com o das
    // chamadas: as calculadoras mandam cookie (`credentials: 'include'`).
    const modo = app === 'calculadoras-app' ? 'use-credentials' : '';
    expect(link?.getAttribute('crossorigin')).toBe(modo);
  });

  it('traz a fonte no bundle', () => {
    const main = readFileSync(resolve(__dirname, '../../..', app, 'src/main.tsx'), 'utf-8');
    expect(main).toContain("import '@fontsource-variable/plus-jakarta-sans'");
  });
});
