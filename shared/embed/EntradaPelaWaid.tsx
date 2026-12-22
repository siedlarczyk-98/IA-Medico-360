/**
 * Entrada pelo embed da Waid: a página `/embed-auth` do chat e das calculadoras.
 *
 * A identidade vem por handshake com a Waid (`identidade.ts`), não mais pelo
 * `?email=` da URL — que não provava nada: quem soubesse o e-mail de um colega
 * recebia a sessão dele.
 *
 * SEM FALLBACK, DE PROPÓSITO. Se o handshake falhar, a tela mostra o erro e
 * oferece o login por e-mail (OTP), que é porta legítima, não o caminho
 * inseguro. Um fallback silencioso para o `?email=` faria o piloto parecer um
 * sucesso mesmo quebrado.
 *
 * POR QUE EM `shared/`
 * Eram duas cópias, uma por app (C34 do plano-correcoes-2), e a regra de
 * descarte da sessão teve de ser corrigida nas duas. Cada app passa só o que é
 * dele: as funções da própria sessão e para onde ir depois de entrar. Sem
 * react-router: quem troca de tela é a função `ir` que o app passa.
 */

import { useEffect } from 'react';

import * as s from '../onboarding/estilos';
import { montarOrigensWaid, temIframe, useIdentidadeWaid, type RespostaSessao } from './identidade';
import { mensagemDaIdentidade, TelaDeEspera } from './TelaDeEspera';

/**
 * Duas origens, não uma: o embed no navegador responde do portal da Waid; o
 * app nativo responde do domínio público. Ver `montarOrigensWaid`.
 */
const ORIGENS_WAID = montarOrigensWaid(
  import.meta.env.VITE_WAID_ORIGIN ?? 'https://www.medico360.app',
);

export interface SessaoDoApp {
  getToken: () => string | null;
  setToken: (token: string) => void;
  isTokenExpired: () => boolean;
  /** Apaga a sessão deste navegador. Ver `descartarSessaoDesteNavegador`. */
  descartar: () => void;
}

interface Props {
  apiBase: string;
  sessao: SessaoDoApp;
  /** Para onde ir depois de entrar. Chamada uma vez, quando a sessão é criada. */
  destino: (resposta: RespostaSessao) => string;
  /** Troca de tela. O roteador é do app. */
  ir: (caminho: string) => void;
}

export function EntradaPelaWaid({ apiBase, sessao, destino, ir }: Props) {
  const { fase, erro } = useIdentidadeWaid({
    apiBase,
    waidOrigin: ORIGENS_WAID,
    aoAutenticar: resposta => {
      sessao.setToken(resposta.access_token);
      ir(destino(resposta));
    },
  });

  // Identidade não confirmada DENTRO do iframe: a sessão que já estava no
  // navegador não pode ser herdada (estação compartilhada).
  //
  // "Dentro do iframe" é `temIframe()`, e não "erro diferente de `sem_iframe`".
  // Até 22/09 as duas coisas coincidiam, porque o app nativo sempre dava
  // `sem_iframe`. Desde que a ponte da Waid passou a responder no app, ele cai
  // em `timeout` quando a Waid demora — e a regra antiga apagava o token do
  // login por e-mail num aparelho pessoal, que é exatamente o que ela deveria
  // poupar.
  const tipoDoErro = fase === 'erro' ? erro?.tipo : undefined;
  useEffect(() => {
    if (tipoDoErro && temIframe()) sessao.descartar();
    // `sessao` é estável por app; a regra só depende do erro.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tipoDoErro]);

  // Fora do iframe (app nativo, URL direta) a Waid não respondeu, mas a sessão
  // que já estava aqui ainda vale: é do dono do aparelho, segue com ela.
  const seguirComASessao =
    fase === 'erro' && !temIframe() && !!sessao.getToken() && !sessao.isTokenExpired();
  useEffect(() => {
    if (seguirComASessao) ir('/');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seguirComASessao]);

  // Esperando a Waid, ou já entrando: a mesma tela nos três apps.
  if (fase !== 'erro' || seguirComASessao) {
    return <TelaDeEspera mensagem={mensagemDaIdentidade(fase === 'erro' ? 'pronto' : fase)} />;
  }

  // Recusa (conta desativada, identidade de outra pessoa): a frase do servidor
  // já diz o que fazer, e o login por e-mail não é saída.
  const recusado = erro?.tipo === 'recusado';
  return (
    <div className="m360-ob-fundo" style={s.fundo}>
      <style>{s.CSS_GLOBAL}</style>
      <div className="m360-ob-cartao" style={{ ...s.cartao, maxWidth: 400, textAlign: 'center' }}>
        <p style={{ ...s.subtitulo, color: s.CORES.ink, fontWeight: 600, margin: '0 0 8px' }}>
          {erro?.mensagem}
        </p>
        {!recusado && (
          <>
            {/* A tela precisa dizer o que FAZER, não só que falhou. */}
            <p style={s.subtitulo}>
              {erro?.tipo === 'sem_iframe'
                // Caso conhecido: os aplicativos da Waid abrem a seção sem
                // iframe, e ali a plataforma não tem como nos dizer quem é o
                // médico. O login por e-mail não é contorno — é o caminho.
                ? 'No aplicativo, entre pelo seu e-mail. Pelo navegador, o acesso é automático.'
                : 'Você pode entrar pelo seu e-mail enquanto isso.'}
            </p>
            <button
              type="button"
              className="m360-ob-botao"
              onClick={() => ir('/login')}
              style={s.botao(true)}
            >
              Entrar por e-mail
            </button>
          </>
        )}
      </div>
    </div>
  );
}
