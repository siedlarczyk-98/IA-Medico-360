import { useNavigate } from 'react-router-dom';
import { LoginOtp } from '@shared/embed/LoginOtp';
import { API_BASE } from '../api/base';
import { destinoAposEntrar, setToken } from '../lib/auth';

/**
 * Entrada por código de e-mail. O formulário é o compartilhado (o mesmo do
 * chat e do Radar); aqui fica só o que é das calculadoras: o nome do módulo e
 * a volta para a tela pedida antes do login.
 */
export function LoginPage() {
  const navigate = useNavigate();
  return (
    <LoginOtp
      apiBase={API_BASE}
      titulo="Calculadoras Clínicas"
      aoAutenticar={token => {
        setToken(token);
        navigate(destinoAposEntrar(), { replace: true });
      }}
    />
  );
}
