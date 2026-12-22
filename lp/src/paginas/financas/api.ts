import type { FinanceInterestInput } from './finance-interest-schema'
import { getLead } from '@/lib/lead'
import { API_BASE } from '@shared/http/base'

export async function checkAlreadySubmitted(email: string) {
  const response = await fetch(
    `${API_BASE}/api/v1/landing-pages/finance/check?email=${encodeURIComponent(email)}`,
  )
  if (!response.ok) return false
  const data = (await response.json()) as { already_submitted: boolean }
  return data.already_submitted
}

export async function submitFinanceInterest(data: FinanceInterestInput) {
  const lead = getLead()

  const response = await fetch(`${API_BASE}/api/v1/landing-pages/finance/submit`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      name: lead.name,
      email: lead.email,
      email_missing: lead.emailMissing,
      career_stage: data.careerStage,
      main_pain_point: data.painPoint,
    }),
  })

  if (!response.ok) {
    return { ok: false as const, message: 'Não foi possível salvar seu cadastro agora.' }
  }

  return { ok: true as const }
}
