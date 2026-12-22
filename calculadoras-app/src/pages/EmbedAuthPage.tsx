import { useNavigate } from 'react-router-dom';
import { EntradaPelaWaid, type SessaoDoApp } from '@shared/embed/EntradaPelaWaid';
import { API_BASE } from '../api/base';
import {
  descartarSessaoDesteNavegador,
  destinoAposEntrar,
  getToken,
  isTokenExpired,
  setToken,
} from '../lib/auth';

const SESSAO: SessaoDoApp = {
  getToken,
  setToken,
  isTokenExpired,
  descartar: descartarSessaoDesteNavegador,
};

/**
 * Entrada pelo embed da Waid. A troca de identidade e as regras de sessão são
 * as compartilhadas (`shared/embed/EntradaPelaWaid`); aqui fica só o que é das
 * calculadoras: volta para a calculadora onde a sessão caiu.
 *
 * O onboarding NÃO decide o destino, ao contrário do chat: ele é tratado depois,
 * dentro do `RequireAuth`, por um `OnboardingGate` em modo "avisar" — bloquear
 * uma calculadora de creatinina porque falta cadastro seria hostil.
 */
export function EmbedAuthPage() {
  const navigate = useNavigate();
  return (
    <EntradaPelaWaid
      apiBase={API_BASE}
      sessao={SESSAO}
      destino={() => destinoAposEntrar()}
      ir={caminho => navigate(caminho, { replace: true })}
    />
  );
}
