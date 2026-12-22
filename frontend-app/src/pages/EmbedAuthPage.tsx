import { useNavigate } from 'react-router-dom';
import { EntradaPelaWaid, type SessaoDoApp } from '@shared/embed/EntradaPelaWaid';
import { API_BASE } from '@shared/http/base';
import { descartarSessaoDesteNavegador, getToken, isTokenExpired, setToken } from '../lib/auth';

const SESSAO: SessaoDoApp = {
  getToken,
  setToken,
  isTokenExpired,
  descartar: descartarSessaoDesteNavegador,
};

/**
 * Entrada pelo embed da Waid. A troca de identidade e as regras de sessão são
 * as compartilhadas (`shared/embed/EntradaPelaWaid`); aqui fica só o que é do
 * chat: quem não terminou o onboarding vai para ele.
 */
export function EmbedAuthPage() {
  const navigate = useNavigate();
  return (
    <EntradaPelaWaid
      apiBase={API_BASE}
      sessao={SESSAO}
      destino={resposta => (resposta.onboarding_complete ? '/' : '/onboarding')}
      ir={caminho => navigate(caminho, { replace: true })}
    />
  );
}
