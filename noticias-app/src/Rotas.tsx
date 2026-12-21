/**
 * O que o app mostra depois da sessão: a tela de temas ou as rotas do feed.
 *
 * Separado do `App` para dar para testar sem o handshake da Waid, o login e
 * a API (ver `frontend-app/src/test/noticias-preferencias.test.tsx`).
 */
import { useEffect } from 'react';
import { Route, Routes, useNavigate, useParams } from 'react-router-dom';
import HighlightsMagazine from './components/HighlightsMagazine';
import { TemasPage } from './pages/TemasPage';

export function Conteudo({
  temas,
  aoEditarTemas,
  aoSairDosTemas,
}: {
  /** `null` mostra o feed; com valor, a tela de temas. */
  temas: { primeiraVez: boolean } | null;
  aoEditarTemas: () => void;
  aoSairDosTemas: () => void;
}) {
  return temas
    ? (
      <TemasPage
        primeiraVez={temas.primeiraVez}
        aoConcluir={aoSairDosTemas}
        // Sair sem salvar so faz sentido para quem ja tem um feed para voltar.
        aoCancelar={temas.primeiraVez ? undefined : aoSairDosTemas}
      />
    )
    : <Rotas aoEditarTemas={aoEditarTemas} />;
}

/**
 * As rotas do app, todas atrás da sessão (ver o comentário em `conteudo`, no App).
 *
 *   /                -> feed
 *   /artigo/:id      -> feed com aquele destaque aberto
 *   /preferencias    -> tela de temas (é o link de descadastro do e-mail)
 *   qualquer outra   -> feed, sem 404
 *
 * Não há 404 de propósito: o único jeito de chegar num caminho estranho aqui é
 * por link antigo de e-mail, e mandar o médico para o feed é melhor do que
 * mostrar um erro por um endereço que nós mesmos mudamos.
 */
function Rotas({ aoEditarTemas }: { aoEditarTemas: () => void }) {
  const navegar = useNavigate();
  const feed = (artigo: number | null) => (
    <HighlightsMagazine
      aoEditarTemas={aoEditarTemas}
      artigoInicial={artigo}
      // `replace` para o "voltar" do navegador sair do app em vez de reabrir o
      // modal que a pessoa acabou de fechar.
      aoFecharArtigo={() => navegar('/', { replace: true })}
    />
  );

  return (
    <Routes>
      <Route path="/artigo/:id" element={<Artigo>{feed}</Artigo>} />
      <Route path="/preferencias" element={<AbrirTemas aoEditarTemas={aoEditarTemas} />} />
      <Route path="*" element={feed(null)} />
    </Routes>
  );
}

/** Lê o `:id` da URL. Id não numérico cai no feed, em vez de quebrar. */
function Artigo({ children }: { children: (artigo: number | null) => React.ReactNode }) {
  const { id } = useParams();
  const numero = Number(id);
  return <>{children(Number.isInteger(numero) && numero > 0 ? numero : null)}</>;
}

/**
 * `/preferencias` não renderiza nada próprio: manda o app para a fase de temas,
 * que é onde a tela vive. Efeito e não chamada direta no corpo, senão seria um
 * setState durante o render do pai.
 */
function AbrirTemas({ aoEditarTemas }: { aoEditarTemas: () => void }) {
  const navegar = useNavigate();
  useEffect(() => {
    // A URL sai de `/preferencias` ao ABRIR os temas, e não ao sair deles.
    // Sem isto o link de descadastro prendia o médico: salvar voltava ao feed
    // com a URL ainda aqui, este efeito disparava de novo e os temas reabriam.
    // Trocar a URL só na saída não basta: no React Router 7 a navegação roda
    // como transição, e o feed renderiza antes dela, ainda em `/preferencias`.
    // `replace` para o "voltar" do navegador não trazer o link de volta.
    navegar('/', { replace: true });
    aoEditarTemas();
  }, [aoEditarTemas, navegar]);
  return <div style={aviso}>Abrindo suas preferências…</div>;
}
const aviso: React.CSSProperties = {
  padding: 48,
  textAlign: 'center',
  fontFamily: "'Plus Jakarta Sans Variable', 'Plus Jakarta Sans', -apple-system, 'Segoe UI', sans-serif",
  color: '#014751',
};
