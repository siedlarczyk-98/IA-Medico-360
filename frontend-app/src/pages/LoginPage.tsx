import { useNavigate } from 'react-router-dom';
import { API_BASE } from '@shared/http/base';
import { LoginOtp } from '@shared/embed/LoginOtp';
import { setToken } from '../lib/auth';

/**
 * Entrada por código de e-mail. O formulário é o compartilhado (o mesmo das
 * calculadoras e do Radar); aqui fica só o que é do chat: sem título de módulo,
 * a logo é o título, e quem não terminou o onboarding vai para ele.
 */
export function LoginPage() {
  const navigate = useNavigate();
  return (
    <LoginOtp
      apiBase={API_BASE}
      aoAutenticar={(token, resposta) => {
        setToken(token);
        navigate(resposta.onboarding_complete ? '/' : '/onboarding', { replace: true });
      }}
    />
  );
}
