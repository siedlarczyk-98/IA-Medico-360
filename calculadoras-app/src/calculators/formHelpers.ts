import type { CalculatorField } from '../api/calculators';

/** Erros "campo obrigatório" para os campos requeridos e visíveis (todos, se `visibleKeys` for omitido). */
export function validateRequired(
  values: Record<string, unknown>,
  fields: CalculatorField[],
  visibleKeys?: Set<string>
): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const f of fields) {
    if (!f.required) continue;
    if (visibleKeys && !visibleKeys.has(f.key)) continue;
    const v = values[f.key];
    if (v === undefined || v === null || v === '') {
      errors[f.key] = 'Campo obrigatório';
    }
  }
  return errors;
}
