/**
 * As telas de login abrem com a logo animada: a do chat, a das calculadoras e
 * a compartilhada (`shared/embed/LoginOtp`, usada pelo Radar).
 *
 * Importa as calculadoras pelo caminho: fica fora do `tsc` do build (ver o
 * `exclude` do `tsconfig.app.json`), porque o Docker copia só este app.
 */
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { LoginOtp } from '@shared/embed/LoginOtp';
import { LoginPage } from '../pages/LoginPage';
import { LoginPage as LoginCalculadoras } from '../../../calculadoras-app/src/pages/LoginPage';

afterEach(() => {
  delete window.__m360Inicio;
});

it('chat: a logo é o título da tela', () => {
  render(<MemoryRouter><LoginPage /></MemoryRouter>);

  const titulo = screen.getByRole('heading', { level: 1, name: 'Médico 360' });
  expect(titulo.querySelector('svg.m360')).not.toBeNull();
});

it('calculadoras: a logo, com o nome do módulo embaixo', () => {
  render(<MemoryRouter><LoginCalculadoras /></MemoryRouter>);

  expect(screen.getByRole('img', { name: 'Médico 360' })).toBeTruthy();
  expect(screen.getByRole('heading', { level: 1, name: 'Calculadoras Clínicas' })).toBeTruthy();
});

it('login compartilhado: a logo acima do título, continuando a da espera', () => {
  window.__m360Inicio = performance.now() - 900;
  render(<LoginOtp apiBase="http://api.teste" titulo="Radar 360" aoAutenticar={() => {}} />);

  const logo = screen.getByRole('img', { name: 'Médico 360' });
  expect(parseInt(logo.style.getPropertyValue('--m360-dec'), 10)).toBeLessThanOrEqual(-900);
  expect(logo.classList.contains('girando')).toBe(false);
  expect(screen.getByRole('heading', { level: 1, name: 'Radar 360' })).toBeTruthy();
});
