/**
 * C10 (plano-correcoes-2): o link de descadastro não prende o médico.
 *
 * O link do e-mail abre `/preferencias`. Antes, salvar ou cancelar voltava à
 * fase de feed com a URL ainda em `/preferencias`: `AbrirTemas` disparava de
 * novo e a tela de temas reabria, sem saída.
 *
 * Mora aqui porque o `noticias-app` não tem runner de teste unitário (mesmo
 * padrão de `noticias-sessao.test.ts`). A tela de temas e o feed são trocados
 * por dublês: o assunto é a navegação entre eles.
 */
import { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';

vi.mock('../../../noticias-app/src/pages/TemasPage', () => ({
  TemasPage: ({ aoConcluir, aoCancelar }: { aoConcluir: () => void; aoCancelar?: () => void }) => (
    <div>
      <p>Tela de temas</p>
      <button onClick={aoConcluir}>Salvar</button>
      {aoCancelar && <button onClick={aoCancelar}>Cancelar</button>}
    </div>
  ),
}));
vi.mock('../../../noticias-app/src/components/HighlightsMagazine', () => ({
  default: () => <p>Feed de destaques</p>,
}));

const { Conteudo } = await import('../../../noticias-app/src/Rotas');

function Endereco() {
  return <output data-testid="endereco">{useLocation().pathname}</output>;
}

/** O pedaço do `App` que importa aqui: a fase entre feed e temas. */
function AppDeTeste({ temasDeInicio = null }: { temasDeInicio?: { primeiraVez: boolean } | null }) {
  const [temas, setTemas] = useState(temasDeInicio);
  return (
    <>
      <Conteudo
        temas={temas}
        aoEditarTemas={() => setTemas({ primeiraVez: false })}
        aoSairDosTemas={() => setTemas(null)}
      />
      <Endereco />
    </>
  );
}

function abrir(caminho: string, temasDeInicio: { primeiraVez: boolean } | null = null) {
  return render(
    <MemoryRouter initialEntries={[caminho]}>
      <AppDeTeste temasDeInicio={temasDeInicio} />
    </MemoryRouter>,
  );
}

describe('link de preferências do e-mail', () => {
  it('abre a tela de temas', async () => {
    abrir('/preferencias');
    expect(await screen.findByText('Tela de temas')).toBeInTheDocument();
  });

  it('salvar leva ao feed e a tela de temas não reabre', async () => {
    abrir('/preferencias');
    fireEvent.click(await screen.findByText('Salvar'));

    expect(await screen.findByText('Feed de destaques')).toBeInTheDocument();
    expect(screen.queryByText('Tela de temas')).not.toBeInTheDocument();
    expect(screen.getByTestId('endereco')).toHaveTextContent(/^\/$/);
  });

  it('cancelar também leva ao feed', async () => {
    abrir('/preferencias');
    fireEvent.click(await screen.findByText('Cancelar'));

    expect(await screen.findByText('Feed de destaques')).toBeInTheDocument();
    expect(screen.queryByText('Tela de temas')).not.toBeInTheDocument();
  });

  it('na primeira escolha de temas não há como cancelar', async () => {
    abrir('/', { primeiraVez: true });
    expect(await screen.findByText('Tela de temas')).toBeInTheDocument();
    expect(screen.queryByText('Cancelar')).not.toBeInTheDocument();
  });
});
