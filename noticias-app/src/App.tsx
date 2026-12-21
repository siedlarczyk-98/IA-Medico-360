/**
 * App de notícias do Médico 360.
 *
 * Pensado para abrir dentro de um <iframe> no LMS. A identidade vem do SSO de
 * embed (`/auth/embed/token`), o mesmo que o app principal usa: o LMS monta a
 * URL com `?email=`, trocamos por um JWT de verdade, e daí em diante toda
 * chamada vai autenticada.
 *
 * O `?email=` NÃO é mais a identidade — é só a semente da troca. A diferença
 * importa: o feed é personalizado, e aceitar um e-mail cru como identidade
 * permitiria a qualquer um ler e alterar os temas de outra pessoa.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Conteudo } from './Rotas';
import { adiantarFeed, buscarMeusTemas } from './api/news';
import { OnboardingGate } from '@shared/onboarding/OnboardingGate';
import { montarOrigensWaid, temIframe, useIdentidadeWaid } from '@shared/embed/identidade';
import { useSessaoViva } from '@shared/embed/sessao';
import { LoginOtp } from '@shared/embed/LoginOtp';
import { mensagemDaIdentidade, TelaDeEspera } from '@shared/embed/TelaDeEspera';
import {
  aoPrecisarDeLogin,
  clearToken,
  descartarSessaoDesteNavegador,
  getToken,
  getTokenPayload,
  isTokenExpired,
  sessaoExpirou,
  setToken,
} from './lib/auth';

const API_BASE = (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(/\/$/, '');
const WAID_ORIGIN =
  import.meta.env.VITE_WAID_ORIGIN ?? 'https://www.medico360.app';

/**
 * Duas origens, não uma: o embed no navegador responde do portal da Waid; o
 * app nativo responde do domínio público. Ver `montarOrigensWaid`.
 */
const ORIGENS_WAID = montarOrigensWaid(WAID_ORIGIN);

type Estado =
  | { fase: 'carregando' }
  | { fase: 'login'; motivo: string }
  | { fase: 'erro'; mensagem: string }
  | { fase: 'temas'; primeiraVez: boolean }
  | { fase: 'feed' };

/**
 * O médico chegou por um link que pede uma tela específica (`/artigo/153` do
 * digest, `/preferencias` do descadastro)?
 *
 * Lê `window.location` e não o roteador de propósito: isto roda no fluxo de
 * autenticação, que vive FORA das rotas (ver o comentário em `conteudo`).
 * Usar `useLocation` aqui exigiria mover o handshake para dentro do roteador,
 * e aí `/artigo/:id` viraria uma rota alcançável sem sessão.
 */
/** Dono do token, sem depender do que está guardado. */
function donoDe(token: string): string | null {
  try {
    return (JSON.parse(atob(token.split('.')[1])) as { sub?: string }).sub ?? null;
  } catch {
    return null;
  }
}

function temEntradaDireta(): boolean {
  const caminho = window.location.pathname;
  return caminho.startsWith('/artigo/') || caminho === '/preferencias';
}

export default function App() {
  const [estado, setEstado] = useState<Estado>({ fase: 'carregando' });

  // Já entrou com a sessão guardada, sem esperar o handshake (C24). A partir
  // daí a Waid só confirma em segundo plano: não decide mais a tela.
  const entrouSemEsperar = useRef(false);
  // Muda quando a sessão guardada é recusada, para o efeito do erro do
  // handshake rodar de novo: sem ponte nenhuma ele já tinha rodado na montagem.
  const [sessaoGuardadaRecusada, setSessaoGuardadaRecusada] = useState(false);

  // Renova o token antes de vencer; se o app volta do segundo plano com ele já
  // vencido, recarrega para refazer a entrada. Ver `shared/embed/sessao.ts`.
  useSessaoViva({ apiBase: API_BASE, getToken, setToken, aoExpirar: sessaoExpirou });

  // Quando a reentrada pela Waid acabou de falhar (trava contra laço em
  // `sessaoExpirou`), a saída é a tela de código. Sem isto o app ficava mudo:
  // sem token, sem login, cada toque recusado.
  useEffect(() => {
    aoPrecisarDeLogin(() => setEstado({
      fase: 'login',
      motivo: 'Não foi possível renovar sua sessão pela plataforma. Entre com o código enviado ao seu e-mail.',
    }));
    return () => aoPrecisarDeLogin(null);
  }, []);

  /** Com sessão em mãos, decide entre a escolha de temas e o feed. */
  const carregarConteudo = useCallback(async () => {
    try {
      // A tela de escolha só aparece a quem nunca escolheu. Quem decidiu não
      // marcar nada não pode ser reapresentado a ela toda visita — daí o
      // marcador ser "já escolheu", e não "tem temas".
      // A primeira página do feed sai junto, em vez de esperar os temas (C24).
      adiantarFeed();
      const temas = await buscarMeusTemas();

      // QUEM VEIO POR UM LINK DE DESTAQUE VAI PARA O DESTAQUE, mesmo sendo a
      // primeira visita.
      //
      // O link do digest abre FORA do iframe (é um clique no cliente de
      // e-mail), então o handshake com a Waid é impossível e o médico costuma
      // passar pelo login por código antes de chegar aqui. Sem esta checagem,
      // `/artigo/153` sobrevivia na barra de endereços mas era ignorado: ele
      // digitava o código e caía no feed genérico, tendo de procurar de novo o
      // destaque que tinha escolhido ler. Era o passo que faltava para o link
      // do e-mail funcionar de ponta a ponta.
      //
      // A escolha de temas não se perde: ela continua acessível pelo próprio
      // feed, e volta a aparecer sozinha na próxima visita sem link.
      if (temEntradaDireta()) {
        setEstado({ fase: 'feed' });
        return;
      }

      setEstado(temas.ja_escolheu ? { fase: 'feed' } : { fase: 'temas', primeiraVez: true });
    } catch (e) {
      setEstado({ fase: 'erro', mensagem: e instanceof Error ? e.message : 'Erro ao iniciar' });
    }
  }, []);

  // A identidade vem do handshake com a Waid, não mais do `?email=` da URL.
  //
  // O token guardado NÃO é mais apagado na montagem. Apagar era a proteção contra
  // herdar a sessão de outro médico, mas cobrava de quem não tinha nada a ver com
  // o risco: nos aplicativos da Waid a seção abre SEM iframe, o handshake é
  // impossível, e o médico digitava um código por e-mail A CADA ABERTURA. A
  // proteção continua, só que mirada (ver o efeito de `identidade.fase` abaixo):
  // o token só é usado depois que o handshake se resolve, e é descartado quando a
  // plataforma deveria ter dito quem é o médico e não disse.
  const identidade = useIdentidadeWaid({
    apiBase: API_BASE,
    waidOrigin: ORIGENS_WAID,
    aoAutenticar: resposta => {
      const anterior = getTokenPayload()?.sub;
      setToken(resposta.access_token);
      // Já entrou com a sessão guardada e a Waid confirmou o MESMO médico: troca
      // o token e não mexe na tela (ele pode estar no meio da escolha de temas).
      // Médico diferente: o conteúdo na tela é do outro, recarrega.
      if (entrouSemEsperar.current && anterior && anterior === donoDe(resposta.access_token)) return;
      entrouSemEsperar.current = false;
      void carregarConteudo();
    },
  });

  // FORA de iframe, com sessão válida, entra na hora (C24). No aplicativo da
  // Waid a ponte nativa existe, então o handshake roda e podia levar até 30 s,
  // e só depois disso o efeito abaixo aceitava a mesma sessão guardada. Ele
  // segue em segundo plano (ver `aoAutenticar`).
  //
  // Dentro de iframe, não: a sessão pode ser de quem usou a máquina antes, e
  // só vale depois que a Waid disser quem é o médico.
  useEffect(() => {
    if (temIframe() || !getToken() || isTokenExpired()) return;
    entrouSemEsperar.current = true;
    adiantarFeed();
    buscarMeusTemas()
      .then(temas => {
        if (!entrouSemEsperar.current) return;
        setEstado(temEntradaDireta() || temas.ja_escolheu
          ? { fase: 'feed' }
          : { fase: 'temas', primeiraVez: true });
      })
      .catch(() => {
        if (!entrouSemEsperar.current) return;
        // Sessão recusada pelo servidor: descarta e volta a depender da Waid,
        // que ainda pode responder. Se ela também falhar, o efeito abaixo pede
        // o código por e-mail.
        entrouSemEsperar.current = false;
        clearToken();
        setSessaoGuardadaRecusada(true);
      });
  }, []);

  useEffect(() => {
    if (identidade.fase !== 'erro') return;
    // Já entrou sem esperar: a falha do handshake em segundo plano não muda nada.
    if (entrouSemEsperar.current) return;
    const semIframe = identidade.erro?.tipo === 'sem_iframe';
    // Recusa do servidor (conta desativada, identidade de outra pessoa): a frase
    // dele diz o que fazer, e é ela que o médico precisa ler.
    const recusa = identidade.erro?.tipo === 'recusado' ? identidade.erro.mensagem : null;

    const pedirLogin = () => setEstado({
      fase: 'login',
      motivo: recusa ?? (semIframe
        ? 'No aplicativo, entre pelo seu e-mail. Pelo navegador, o acesso é automático.'
        : 'Não conseguimos confirmar sua identidade com a plataforma.'),
    });

    if (temIframe()) {
      // DENTRO do iframe e sem identidade confirmada: a sessão que estava neste
      // navegador pode ser de quem usou a máquina antes. Não se herda.
      //
      // `temIframe()`, e não "erro diferente de `sem_iframe`": desde 22/09 a
      // ponte da Waid responde no app nativo, que então cai em `timeout` quando
      // a Waid demora — e a regra antiga apagava ali o login por e-mail de um
      // aparelho pessoal.
      descartarSessaoDesteNavegador();
      pedirLogin();
      return;
    }

    // Fora de iframe — o aplicativo da Waid (com ou sem ponte) ou a URL direta,
    // aparelho pessoal. Se o login por e-mail de antes ainda vale, é ele que
    // entra; só pede código de novo quando a sessão venceu.
    if (!getToken() || isTokenExpired()) {
      clearToken();
      pedirLogin();
      return;
    }
    adiantarFeed();
    buscarMeusTemas()
      // Mesma regra de `carregarConteudo`: link de destaque manda no destino.
      .then(temas => setEstado(
        temEntradaDireta() || temas.ja_escolheu
          ? { fase: 'feed' }
          : { fase: 'temas', primeiraVez: true },
      ))
      .catch(() => {
        // O servidor recusou (sessão revogada por um "Sair" em outro lugar).
        clearToken();
        pedirLogin();
      });
  }, [identidade.fase, identidade.erro, sessaoGuardadaRecusada]);

  if (estado.fase === 'carregando') {
    // Mesma tela de espera do chat e das calculadoras. Enquanto a Waid não
    // respondeu, diz que está confirmando quem é o médico; depois, que está
    // buscando as notícias dele.
    const esperandoWaid = identidade.fase === 'pedindo' || identidade.fase === 'trocando';
    return <TelaDeEspera mensagem={esperandoWaid ? mensagemDaIdentidade(identidade.fase) : 'Carregando o Radar 360…'} />;
  }

  if (estado.fase === 'erro') {
    return <div style={{ ...aviso, color: '#a13a12' }}>{estado.mensagem}</div>;
  }

  if (estado.fase === 'login') {
    return (
      <LoginOtp
        apiBase={API_BASE}
        titulo="Radar 360"
        aviso={estado.motivo}
        aoAutenticar={token => {
          setToken(token);
          setEstado({ fase: 'carregando' });
          void carregarConteudo();
        }}
      />
    );
  }

  // A ROTA SÓ DECIDE O QUE MOSTRAR DEPOIS DA SESSÃO.
  //
  // Tudo acima (handshake, login, carregamento) acontece antes e fora do
  // roteador, de propósito: se `/artigo/153` fosse uma rota que qualquer um
  // alcança, o link do e-mail entraria direto no conteúdo sem passar pela
  // autenticação. O que a URL faz é escolher entre feed, artigo e temas — não
  // dar acesso.
  //
  // `primeiraVez` continua vindo do ESTADO, não da URL: é o backend que diz se
  // a pessoa já escolheu temas alguma vez, e isso não é endereçável.
  const conteudo = (
    <Conteudo
      temas={estado.fase === 'temas' ? { primeiraVez: estado.primeiraVez } : null}
      aoEditarTemas={() => setEstado({ fase: 'temas', primeiraVez: false })}
      aoSairDosTemas={() => setEstado({ fase: 'feed' })}
    />
  );

  // O gate vem ANTES da escolha de temas, de proposito: a TemasPage pre-marca
  // os temas a partir da especialidade, e sem ela cai num fallback generico.
  // Completar o perfil primeiro e o que faz aquela tela chegar ja preenchida.
  // Mesma tela dos outros dois apps, importada de `shared/` — o medico preenche
  // uma vez, em qualquer porta de entrada, e serve para todos.
  return (
    <OnboardingGate
      apiBase={API_BASE}
      token={getToken()}
      aoConcluir={t => { setToken(t); window.location.reload(); }}
    >
      {conteudo}
    </OnboardingGate>
  );
}

const aviso: React.CSSProperties = {
  padding: 48,
  textAlign: 'center',
  fontFamily: "'Plus Jakarta Sans Variable', 'Plus Jakarta Sans', -apple-system, 'Segoe UI', sans-serif",
  color: '#014751',
};
