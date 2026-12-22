import { Component, type ErrorInfo, type ReactNode } from 'react';

import * as s from '../onboarding/estilos';
import { relatarErro } from './relatar';

interface Props {
  children: ReactNode;
}

interface Estado {
  quebrou: boolean;
}

/**
 * Tela quebrada vira um cartão com saída, e o erro é relatado (C45).
 *
 * Sem isto, um erro de render desmontava o app inteiro: o médico via a tela
 * branca, sem botão nenhum, e nós não ficávamos sabendo. Envolve o app todo no
 * `main.tsx`; a saída é recarregar, que resolve o caso comum (estado
 * inconsistente depois de um deploy, por exemplo).
 */
export class LimiteDeErro extends Component<Props, Estado> {
  state: Estado = { quebrou: false };

  static getDerivedStateFromError(): Estado {
    return { quebrou: true };
  }

  componentDidCatch(erro: Error, info: ErrorInfo): void {
    relatarErro(erro, 'render', info.componentStack ?? '');
  }

  render(): ReactNode {
    if (!this.state.quebrou) return this.props.children;
    return (
      <div className="m360-ob-fundo" style={s.fundo} role="alert">
        <style>{s.CSS_GLOBAL}</style>
        <div className="m360-ob-cartao" style={{ ...s.cartao, maxWidth: 400, textAlign: 'center' }}>
          <p style={{ ...s.subtitulo, color: s.CORES.ink, fontWeight: 600, margin: '0 0 8px' }}>
            Algo deu errado nesta tela.
          </p>
          <p style={s.subtitulo}>A equipe já foi avisada. Recarregar costuma resolver.</p>
          <button
            type="button"
            className="m360-ob-botao"
            onClick={() => window.location.reload()}
            style={s.botao(true)}
          >
            Recarregar
          </button>
        </div>
      </div>
    );
  }
}
