import { conferirSessao, getToken } from '../lib/auth';
import type { components } from '@shared/api/esquema';
import { API_BASE, bearer } from './base';

/** Gerado do OpenAPI da API (C44), o mesmo do chat. */
export type UserResponse = components['schemas']['UserResponse'];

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
