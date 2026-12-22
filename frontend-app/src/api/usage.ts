import { conferirSessao, getToken } from '../lib/auth';
import { API_BASE, bearer } from '@shared/http/base';

export interface UsageResponse {
  has_limit: boolean;
  usage_percentage: number | null;
  week_reset_at: string | null;
}

export async function getUserUsage(): Promise<UsageResponse> {
  const token = getToken();
  const res = await fetch(`${API_BASE}/api/v1/users/usage`, {
    headers: bearer(token),
  });
  conferirSessao(res);
  if (!res.ok) throw new Error('Failed to fetch usage');
  return res.json();
}
