// Display helpers. Indian formats throughout (lakh/crore grouping, IST times).

const TZ = "Asia/Kolkata";

export function money(value: number | null | undefined, currency = "INR", decimals = 0): string {
  if (value === null || value === undefined) return "–";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency,
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(value);
}

/** Compact money for stat tiles: ₹41.7K, ₹1.5L, ₹2.3Cr. */
export function moneyCompact(value: number | null | undefined, currency = "INR"): string {
  if (value === null || value === undefined) return "–";
  if (Math.abs(value) < 1000) return money(value, currency);
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency,
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(value);
}

export function num(value: number | null | undefined, decimals = 0): string {
  if (value === null || value === undefined) return "–";
  return new Intl.NumberFormat("en-IN", { maximumFractionDigits: decimals, minimumFractionDigits: decimals }).format(value);
}

/** 0.0178 -> "1.78%" */
export function pct(ratio: number | null | undefined, decimals = 1): string {
  if (ratio === null || ratio === undefined) return "–";
  return `${(ratio * 100).toFixed(decimals)}%`;
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "–";
  return new Intl.DateTimeFormat("en-IN", { timeZone: TZ, dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));
}

export function shortDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  // Plain dates ("2026-12-15") are calendar dates: format them without a timezone shift.
  const d = /^\d{4}-\d{2}-\d{2}$/.test(iso) ? new Date(`${iso}T00:00:00Z`) : new Date(iso);
  return new Intl.DateTimeFormat("en-IN", { timeZone: /T/.test(iso) ? TZ : "UTC", day: "numeric", month: "short" }).format(d);
}

/** Relative change between two values; null when there is no fair comparison. */
export function change(current: number | null | undefined, previous: number | null | undefined): number | null {
  if (current === null || current === undefined || !previous) return null;
  return (current - previous) / previous;
}

const ACRONYMS: Record<string, string> = { cpl: "CPL", ctr: "CTR", cpc: "CPC", ai: "AI", llm: "AI", pii: "contact details" };

export function humanize(key: string): string {
  const s = key
    .replace(/_/g, " ")
    .split(" ")
    .map((w) => ACRONYMS[w.toLowerCase()] ?? w)
    .join(" ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}
