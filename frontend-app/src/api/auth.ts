import { conferirSessao, getToken } from '../lib/auth';
import { API_BASE, bearer } from '@shared/http/base';
import type { components } from '@shared/api/esquema';

// Gerados do OpenAPI da API (C44): ver `scripts/exportar_openapi.py`. Antes
// eram escritos à mão aqui e no calculadoras-app, e as duas cópias divergiam
// entre si e do backend. `specialty_source` diz de onde veio a especialidade
// (`cadastro` | `waid_grupo` | `cfm` | `declarado` | `admin`) e
// `specialty_editavel` é FALSO quando veio de fonte automática.
export type TokenResponse = components['schemas']['TokenResponse'];
export type UserResponse = components['schemas']['UserResponse'];

export interface OnboardingData {
  name: string;
  phone_number: string;
  med_status: string;
  crm?: string;
  crm_state?: string;
  specialty?: string;
  enrollment_year?: number;
  /** Obrigatorio: o backend recusa o onboarding sem aceite e grava em consent_logs. */
  terms_accepted: boolean;
}

async function post<T>(path: string, body: unknown, auth = false): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (auth) {
    const token = getToken();
    Object.assign(headers, bearer(token));
  }
  const res = await fetch(`${API_BASE}/api/v1${path}`, {
    method: 'POST',
    headers,
    credentials: 'include',
    body: JSON.stringify(body),
  });
  // Só com token: sem ele, 401 é resposta de negócio (código de e-mail errado).
  if (auth) conferirSessao(res);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? 'Erro desconhecido');
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

async function patch<T>(path: string, body: unknown): Promise<T> {
  const token = getToken();
  const res = await fetch(`${API_BASE}/api/v1${path}`, {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
      ...bearer(token),
    },
    credentials: 'include',
    body: JSON.stringify(body),
  });
  conferirSessao(res);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? 'Erro desconhecido');
  }
  return res.json() as Promise<T>;
}

async function del(path: string, body: unknown): Promise<void> {
  const token = getToken();
  const res = await fetch(`${API_BASE}/api/v1${path}`, {
    method: 'DELETE',
    headers: {
      'Content-Type': 'application/json',
      ...bearer(token),
    },
    credentials: 'include',
    body: JSON.stringify(body),
  });
  conferirSessao(res);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? 'Erro desconhecido');
  }
}

async function get<T>(path: string): Promise<T> {
  const token = getToken();
  const res = await fetch(`${API_BASE}/api/v1${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...bearer(token),
    },
    credentials: 'include',
  });
  conferirSessao(res);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? 'Erro desconhecido');
  }
  return res.json() as Promise<T>;
}

export function registerBeta(email: string): Promise<void> {
  return post<void>('/auth/register', { email });
}

export function acceptInvite(token: string, email?: string): Promise<TokenResponse> {
  return post<TokenResponse>('/auth/invite/accept', { token, email });
}

export function completeOnboarding(data: OnboardingData): Promise<TokenResponse> {
  return post<TokenResponse>('/auth/onboarding', data, true);
}

export function getMe(): Promise<UserResponse> {
  return get<UserResponse>('/auth/me');
}

export function updateProfile(
  data: { name?: string; email?: string; specialty_slug?: string },
): Promise<TokenResponse> {
  // `specialty_slug` só é aceito enquanto `specialty_editavel` for true; caso
  // contrário o servidor responde 409. A tela usa o flag para nem oferecer.
  return patch<TokenResponse>('/auth/me', data);
}

export interface Especialidade {
  slug: string;
  nome: string;
}

/** Lista canônica servida pelo backend — não mais hardcoded em componente algum. */
export function listarEspecialidades(): Promise<Especialidade[]> {
  return fetch(`${API_BASE}/api/v1/meta/especialidades`).then(r => r.json());
}

export function deleteAccount(confirmName: string): Promise<void> {
  return del('/auth/me', { confirm_name: confirmName });
}
