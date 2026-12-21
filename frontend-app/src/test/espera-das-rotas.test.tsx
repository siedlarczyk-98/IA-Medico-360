/**
 * Enquanto uma rota preguiçosa chega pela rede, o médico vê a tela de espera,
 * e não um iframe branco (C23 do plano-correcoes-2). O `Suspense` do App tinha
 * `fallback={null}`: o spinner estático do `index.html` sumia quando o React
 * montava, e o que vinha depois era nada até o código da página chegar.
 */
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import App from '../App';

it('mostra a tela de espera enquanto a página de login carrega', () => {
  render(
    <MemoryRouter initialEntries={['/login']}>
      <App />
    </MemoryRouter>,
  );

  expect(screen.getByRole('status')).toHaveTextContent('Carregando…');
});
