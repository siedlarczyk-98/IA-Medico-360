/**
 * C24 (plano-correcoes-2): as páginas de captação mostravam o esqueleto até o
 * handshake com a Waid terminar, e no app nativo sem resposta isso levava os
 * 30 s do teto. Agora o formulário libera em ~4 s; se a identidade chegar
 * depois, ela entra no envio do mesmo jeito (`getLead` é lido na hora de
 * enviar).
 *
 * As três LPs são um app só (`lp/`, C34) e dividem o mesmo `lead.ts`.
 */
import { act, renderHook } from '@testing-library/react';

type Identidade = { nome: string | null; email: string };
let aoIdentificar: ((i: Identidade) => void) | null = null;
vi.mock('@shared/embed/identidade', () => ({
  montarOrigensWaid: (o: string) => [o],
  useIdentidadeSimplesWaid: (opcoes: { aoIdentificar: (i: Identidade) => void }) => {
    aoIdentificar = opcoes.aoIdentificar;
    return { fase: 'pedindo', erro: null };
  },
}));

async function carregar() {
  vi.resetModules();
  return import('../../../lp/src/lib/lead');
}

beforeEach(() => {
  vi.useFakeTimers();
  aoIdentificar = null;
});

afterEach(() => vi.useRealTimers());

it('libera o formulário em 4 s mesmo sem resposta da Waid', async () => {
  const { useLead } = await carregar();
  const { result } = renderHook(() => useLead());
  expect(result.current.pronto).toBe(false);

  act(() => vi.advanceTimersByTime(4_000));

  expect(result.current.pronto).toBe(true);
  expect(result.current.lead.emailMissing).toBe(true);
});

it('a identidade que chega depois entra no lead e no envio', async () => {
  const { useLead, getLead } = await carregar();
  const { result } = renderHook(() => useLead());
  act(() => vi.advanceTimersByTime(4_000));

  act(() => aoIdentificar!({ nome: 'Ana', email: 'ana@exemplo.com' }));

  expect(result.current.lead.email).toBe('ana@exemplo.com');
  expect(getLead()).toMatchObject({ email: 'ana@exemplo.com', name: 'Ana', emailMissing: false });
});

it('a conferência de "já respondeu" nunca desfaz um envio', async () => {
  const { statusAposConferir } = await carregar();

  expect(statusAposConferir('checking', null)).toBe('idle');
  expect(statusAposConferir('checking', true)).toBe('done');
  // Identidade chegou com o formulário aberto: quem já respondeu vê isso.
  expect(statusAposConferir('idle', true)).toBe('done');
  expect(statusAposConferir('idle', false)).toBe('idle');
  // Enviando ou enviado (sem e-mail, antes de a identidade chegar): fica.
  expect(statusAposConferir('sending', false)).toBe('sending');
  expect(statusAposConferir('done', false)).toBe('done');
  expect(statusAposConferir('done', null)).toBe('done');
});
