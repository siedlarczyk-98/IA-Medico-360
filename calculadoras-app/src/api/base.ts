import { baseDaApi } from '@shared/http/base';

export { bearer } from '@shared/http/base';

/**
 * Base da API do calculadoras-app. É a única exceção à regra de
 * `shared/http/base.ts`: sem `VITE_API_URL` o caminho fica relativo, e o proxy
 * do Vite leva ao backend em dev (sem CORS). Em produção a variável aponta
 * para o domínio do backend.
 */
export const API_BASE = baseDaApi(import.meta.env.VITE_API_URL, '');
