/**
 * A tela de espera compartilhada pelos apps (`shared/embed/TelaDeEspera`).
 */
import { render, screen } from '@testing-library/react';
import { TelaDeEspera } from '@shared/embed/TelaDeEspera';

afterEach(() => {
  delete window.__m360Inicio;
});

it('usa a fonte do produto, e não a que o app deixou no body', () => {
  // O Radar não define fonte no body: a tela herdava a serifada do navegador.
  render(<TelaDeEspera mensagem="Confirmando sua identidade…" />);

  expect(screen.getByRole('status').style.fontFamily).toContain('Plus Jakarta Sans');
});

it('mostra a logo se montando e girando, com a mensagem embaixo', () => {
  render(<TelaDeEspera mensagem="Confirmando sua identidade…" />);

  const logo = screen.getByRole('img', { name: 'Médico 360' });
  expect(logo.classList.contains('girando')).toBe(true);
  expect(screen.getByRole('status').textContent).toContain('Confirmando sua identidade…');
});

it('continua a animação que o index.html começou, em vez de recomeçar', () => {
  window.__m360Inicio = performance.now() - 1500;
  render(<TelaDeEspera mensagem="Carregando…" />);

  const atraso = screen.getByRole('img', { name: 'Médico 360' }).style.getPropertyValue('--m360-dec');
  expect(parseInt(atraso, 10)).toBeLessThanOrEqual(-1500);
});
