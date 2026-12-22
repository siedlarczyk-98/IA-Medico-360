import { conferirSessao, getToken } from '../lib/auth';
import { API_BASE, bearer } from './base';

export interface UserResponse {
  id: string;
  email: string;
  name: string | null;
  crm: string | null;
  crm_state: string | null;
  role: string;
  onboarding_complete: boolean;
}

export async function getMe(): Promise<UserResponse> {
  const token = getToken();
  const res = await fetch(`${API_BASE}/api/v1/auth/me`, {
    credentials: 'include',
    headers: bearer(token),
  });
  if (!res.ok) {
    conferirSessao(res);
    throw new Error('Unauthorized');
  }
  return res.json() as Promise<UserResponse>;
}
