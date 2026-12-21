/**
 * A tela de espera compartilhada pelos apps (`shared/embed/TelaDeEspera`).
 */
import { render, screen } from '@testing-library/react';
import { TelaDeEspera } from '@shared/embed/TelaDeEspera';

it('usa a fonte do produto, e não a que o app deixou no body', () => {
  // O Radar não define fonte no body: a tela herdava a serifada do navegador.
  render(<TelaDeEspera mensagem="Confirmando sua identidade…" />);

  expect(screen.getByRole('status').style.fontFamily).toContain('Plus Jakarta Sans');
});
