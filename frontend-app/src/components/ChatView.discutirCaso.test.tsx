/**
 * Convite para levar a busca rápida ao Raciocínio Clínico.
 *
 * A busca rápida (sonar-pro) responde a pergunta geral, mas deixava de dar o
 * alerta que muda a conduta num paciente específico (gravidade, idade, remédio
 * em uso): 5 de 14 casos na avaliação clínica. Pedir no prompt não resolveu, o
 * modelo ignorava. O convite é da tela, não do modelo: aparece sempre embaixo
 * da resposta da busca e leva a pergunta para o Raciocínio Clínico, onde o
 * médico completa o caso.
 */
import { act, fireEvent, render, screen } from '@testing-library/react';
import { ChatView } from './ChatView';
import type { Message } from '../api/orquestrador';

const ROTULO = /Discutir um paciente no Raciocínio Clínico/;

const BUSCA: Message[] = [
  { role: 'user', content: 'Dose de dipirona em gotas para criança de 20 kg' },
  { role: 'assistant', content: '1 gota/kg até 4x ao dia.', mode: 'busca' },
];

describe('ChatView — convite para o Raciocínio Clínico', () => {
  it('aparece embaixo da busca rápida e leva a pergunta', async () => {
    const onDiscutirCaso = vi.fn();
    render(<ChatView messages={BUSCA} onDiscutirCaso={onDiscutirCaso} />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: ROTULO })); });
    expect(onDiscutirCaso).toHaveBeenCalledWith('Dose de dipirona em gotas para criança de 20 kg');
  });

  it('não aparece nos outros modos', () => {
    const raciocinio: Message[] = [BUSCA[0], { ...BUSCA[1], mode: 'raciocinio' }];
    render(<ChatView messages={raciocinio} onDiscutirCaso={vi.fn()} />);
    expect(screen.queryByRole('button', { name: ROTULO })).toBeNull();
  });

  it('não aparece enquanto a resposta ainda chega', () => {
    render(<ChatView messages={BUSCA} streaming onDiscutirCaso={vi.fn()} />);
    expect(screen.queryByRole('button', { name: ROTULO })).toBeNull();
  });

  it('não aparece sem quem trate o toque', () => {
    render(<ChatView messages={BUSCA} />);
    expect(screen.queryByRole('button', { name: ROTULO })).toBeNull();
  });
});
