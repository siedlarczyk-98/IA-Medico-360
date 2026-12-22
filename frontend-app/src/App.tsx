import { lazy, Suspense, useEffect } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { OnboardingGate } from '@shared/onboarding/OnboardingGate';
import { hospedadoNaWaid } from '@shared/embed/sessao';
import { TelaDeEspera } from '@shared/embed/TelaDeEspera';
import { consumirRetomada, getToken, isAuthenticated, isTokenExpired, sessaoExpirou, setToken } from './lib/auth';
import { useSessaoViva } from './lib/useSessaoViva';
import { alterarRascunho, lerRascunho } from './chat/rascunho';
import { useChatController } from './chat/useChatController';
import { cascaMovelDisponivel, layoutAtual, useLayout } from './shell/layout';
import { API_BASE } from '@shared/http/base';

// Mesma convenção dos módulos de `api/`: o backend por env, sem barra final.

// Páginas de auth são carregadas sob demanda (não fazem parte da rota principal).
const LoginPage = lazy(() => import('./pages/LoginPage').then(m => ({ default: m.LoginPage })));
const InvitePage = lazy(() => import('./pages/InvitePage').then(m => ({ default: m.InvitePage })));
const OnboardingPage = lazy(() => import('./pages/OnboardingPage').then(m => ({ default: m.OnboardingPage })));
const RegisterPage = lazy(() => import('./pages/RegisterPage').then(m => ({ default: m.RegisterPage })));
const EmbedAuthPage = lazy(() => import('./pages/EmbedAuthPage').then(m => ({ default: m.EmbedAuthPage })));
// Tela técnica, sem link em lugar nenhum: só é alcançada por quem digita a rota
// ou por uma seção da Waid apontada para ela. Ver o docblock do arquivo.
const DiagnosticoEmbedPage = lazy(() => import('./pages/DiagnosticoEmbedPage').then(m => ({ default: m.DiagnosticoEmbedPage })));

// Casca mobile sob demanda: quem só usa no computador não baixa o código dela.
const carregarCascaMovel = () => import('./shell/mobile/MobileShell');
const MobileShell = lazy(carregarCascaMovel);

// E o contrário (C47): quem usa no celular não baixa a casca desktop. Quem usa
// no computador pede o código dela AGORA, na carga deste módulo, em paralelo com
// o resto — esperar o React montar para descobrir que precisa dela seria uma
// ida à rede a mais antes da primeira tela.
const carregarCascaDesktop = () => import('./shell/desktop/DesktopShell').then(m => ({ default: m.DesktopShell }));
const DesktopShell = lazy(carregarCascaDesktop);
if (typeof window !== 'undefined' && layoutAtual() === 'desktop') {
  void carregarCascaDesktop();
}

// Pré-carrega quando o navegador estiver ocioso. Sem isto, a primeira rotação
// do celular (ou o primeiro redimensionar da janela) mostraria a tela em branco
// enquanto o código da casca chega pela rede.
if (cascaMovelDisponivel() && typeof window !== 'undefined') {
  const ocioso = window.requestIdleCallback ?? ((fn: () => void) => setTimeout(fn, 1500));
  ocioso(() => { void carregarCascaMovel(); });
}

/**
 * Para onde vai quem está sem sessão válida.
 *
 * Dentro da Waid (app nativo ou iframe) o handshake devolve a sessão sem o
 * médico fazer nada — mandar para o login por e-mail ali era pedir código a
 * quem só minimizou o app por uma hora. Fora da Waid não há quem responda.
 */
function rotaDeEntrada(): string {
  return hospedadoNaWaid() ? '/embed-auth' : '/login';
}

function RequireAuth({ children }: { children: React.ReactNode }) {
  if (!isAuthenticated() || isTokenExpired()) {
    return <Navigate to={rotaDeEntrada()} replace />;
  }
  return <>{children}</>;
}

/**
 * O estado do chat mora AQUI, acima da casca, e não dentro dela. Ver o docblock
 * de `useChatController`: a casca pode ser trocada (desktop ↔ mobile) sem que a
 * resposta em andamento morra junto.
 *
 * O `Suspense` também fica aqui, ABAIXO do controller. Sem ele, a casca
 * (as duas são carregadas sob demanda) suspenderia até o `Suspense` das rotas, que esconde o
 * app inteiro — conversa e stream incluídos — até o código chegar.
 */
function MainApp() {
  // Renova o token ao voltar do segundo plano; se ele já venceu (o app ficou
  // parado mais de uma hora) ou o servidor o recusou (Sair em outro aparelho),
  // entra de novo — pela Waid, quando hospedado. `sessaoExpirou`, e não uma
  // navegação do roteador: ela limpa o token e trava o laço de reentrada. Leva
  // junto a conversa aberta e o que estava no campo, para voltar como estava.
  const chat = useChatController();
  useSessaoViva(() => sessaoExpirou({ conversaId: chat.activeConvId, pergunta: lerRascunho().texto }));

  // Depois de uma reentrada: devolve a conversa que estava aberta e a pergunta
  // que não chegou a ir. Ver `sessaoExpirou`.
  const { handleSelectConversation } = chat;
  useEffect(() => {
    const retomada = consumirRetomada();
    if (!retomada) return;
    if (retomada.pergunta) alterarRascunho({ texto: retomada.pergunta });
    if (retomada.conversaId) void handleSelectConversation(retomada.conversaId);
  }, [handleSelectConversation]);
  const layout = useLayout();
  return (
    <Suspense fallback={<TelaDeEspera mensagem="Carregando…" />}>
      {layout === 'mobile' ? <MobileShell chat={chat} /> : <DesktopShell chat={chat} />}
    </Suspense>
  );
}

function App() {
  return (
    <Suspense fallback={<TelaDeEspera mensagem="Carregando…" />}>
      <Routes>
        <Route path="/cadastro" element={<RegisterPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/invite" element={<InvitePage />} />
        <Route path="/onboarding" element={<OnboardingPage />} />
        <Route path="/embed-auth" element={<EmbedAuthPage />} />
        <Route path="/diagnostico-embed" element={<DiagnosticoEmbedPage />} />
        <Route path="/" element={
          <RequireAuth>
            {/*
              O gate lê `onboarding_pendencias` do servidor — nenhum app decide
              o que falta. Fica AQUI, e não só no /login, porque antes a decisão
              acontecia apenas no momento do login: bastava navegar direto para
              "/" para pular o onboarding inteiro.
            */}
            <OnboardingGate
              apiBase={API_BASE}
              token={getToken()}
              aoConcluir={t => { setToken(t); window.location.reload(); }}
            >
              <MainApp />
            </OnboardingGate>
          </RequireAuth>
        } />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  );
}

export default App;
