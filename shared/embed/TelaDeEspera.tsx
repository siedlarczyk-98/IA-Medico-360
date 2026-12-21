/**
 * A tela de espera da entrada — igual nos três apps (chat, calculadoras,
 * notícias).
 *
 * Cada app tinha a sua: o chat e as calculadoras, um spinner com
 * "Confirmando sua identidade…" (duas cópias que já tinham começado a divergir);
 * as notícias, só um "Carregando…" em texto puro, que nem dizia o que estava
 * acontecendo. É a primeira coisa que o médico vê ao abrir qualquer seção do
 * Médico 360 dentro da Waid — tinha de ser uma só.
 *
 * No lugar de um spinner, a logo se montando; depois de pronta, o "360" segue
 * dando voltas, para uma espera longa não parecer tela travada. O `index.html`
 * de cada app desenha a mesma logo antes do JavaScript e marca quando ela
 * começou (`window.__m360Inicio`); aqui a animação continua dali, e a troca do
 * HTML estático pelo React não faz a logo recomeçar.
 *
 * As cores vêm dos tokens do app com reserva (`var(--fill2, #f5f7f6)`): as
 * notícias não definem essas variáveis.
 */

import { useState } from 'react';
import MedicoLogoAnimada, { tempoDesdeAChegada } from '../design/MedicoLogoAnimada';
import { FONTE } from '../onboarding/estilos';
import type { FaseIdentidade } from './identidade';

/** O que dizer enquanto o handshake com a Waid acontece. */
export function mensagemDaIdentidade(fase: FaseIdentidade): string {
  return fase === 'trocando' ? 'Confirmando sua identidade…' : 'Autenticando…';
}

export function TelaDeEspera({ mensagem }: { mensagem: string }) {
  // Medido uma vez: a cada render a logo voltaria no tempo.
  const [desde] = useState(tempoDesdeAChegada);
  return (
    <div
      role="status"
      aria-live="polite"
      style={{
        minHeight: '100vh',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 16,
        background: 'var(--fill2, #f5f7f6)',
        // Fonte própria: o Radar não define fonte no body, e a tela herdava a
        // serifada padrão do navegador.
        fontFamily: FONTE,
      }}
    >
      <MedicoLogoAnimada width={200} girando desde={desde} />
      <p style={{ margin: 0, fontSize: 'var(--texto-apoio, 14px)', color: 'var(--pen2, #6b7a80)' }}>
        {mensagem}
      </p>
    </div>
  );
}
