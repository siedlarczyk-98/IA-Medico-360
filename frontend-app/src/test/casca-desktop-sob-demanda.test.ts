/**
 * C47: a casca desktop é carregada sob demanda, como a mobile.
 *
 * Quem usa no celular não baixa Sidebar, Topbar e companhia; quem usa no
 * computador pede o pedaço já na carga do módulo, sem esperar o React montar
 * para descobrir que precisa dele (cascata de rede). Teste de fonte, de
 * propósito: o que ele protege é o que o bundler enxerga.
 */
import fonteDoApp from '../App.tsx?raw';

describe('casca desktop sob demanda', () => {
  it('App não importa a casca desktop de forma estática', () => {
    expect(fonteDoApp).not.toMatch(/^import\s+\{[^}]*DesktopShell[^}]*\}\s+from/m);
    expect(fonteDoApp).toMatch(/import\('\.\/shell\/desktop\/DesktopShell'\)/);
  });

  it('pede o código da casca desktop na carga, quando ela é a que vai aparecer', () => {
    expect(fonteDoApp).toMatch(/layoutAtual\(\)\s*===\s*'desktop'[\s\S]{0,80}carregarCascaDesktop\(\)/);
  });
});
