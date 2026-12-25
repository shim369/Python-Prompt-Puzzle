import { format, type Dictionary } from "@/lib/i18n";

/** The translated message for an error code, falling back to a generic one. */
export function errorMessage(t: Dictionary, code: string): string {
  const messages: Record<string, string> = t.errors;
  return format(messages[code] ?? t.errors.unknown, { max: 500 });
}

/** The translated reason for a submission result, or the API's English text if unknown. */
export function reasonMessage(t: Dictionary, code: string, fallback: string): string {
  const reasons: Record<string, string> = t.reasons;
  return reasons[code] ?? fallback;
}
