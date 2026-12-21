/**
 * A logo animada compartilhada (`shared/design/MedicoLogoAnimada`): as opções
 * das telas de espera. Os usos de antes (chat vazio, calculadoras, hero das
 * landing pages) não passam nenhuma e continuam iguais.
 */
import { render, screen } from '@testing-library/react';
import MedicoLogoAnimada, { tempoDesdeAChegada } from '@shared/design/MedicoLogoAnimada';

afterEach(() => {
  delete window.__m360Inicio;
});

it('sem opções, monta uma vez e para, como sempre', () => {
  render(<MedicoLogoAnimada />);
  const logo = screen.getByRole('img', { name: 'Médico 360' });
  expect(logo.getAttribute('class')).toBe('m360');
  expect(logo.getAttribute('style')).toBeNull();
});

it('girando: o "360" segue dando voltas depois de montado', () => {
  render(<MedicoLogoAnimada girando />);
  const logo = screen.getByRole('img', { name: 'Médico 360' });
  expect(logo.classList.contains('girando')).toBe(true);
  expect(logo.querySelector('style')?.textContent).toMatch(/\.m360\.girando \.n\{[^}]*m360-volta[^}]*infinite/);
});

it('desde: continua de onde a logo do HTML parou, sem recomeçar', () => {
  render(<MedicoLogoAnimada desde={812.4} />);
  const logo = screen.getByRole('img', { name: 'Médico 360' });
  expect(logo.style.getPropertyValue('--m360-dec')).toBe('-812ms');
});

it('idBase fixa os ids das máscaras (a versão do index.html não tem React)', () => {
  const { container } = render(<MedicoLogoAnimada idBase="m360-espera" />);
  expect(container.querySelector('#m360-espera-mk1')).not.toBeNull();
  expect(container.querySelector('g[mask="url(#m360-espera-mk1)"]')).not.toBeNull();
});

it('mede o tempo desde que a logo do HTML começou', () => {
  expect(tempoDesdeAChegada()).toBe(0);
  window.__m360Inicio = performance.now() - 500;
  expect(tempoDesdeAChegada()).toBeGreaterThanOrEqual(500);
});
