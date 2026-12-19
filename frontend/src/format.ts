// Display helpers. Money is never parsed into a JS number: the API sends decimal strings
// (Decimal / NUMERIC(12,2) on the server) and this only inserts separators and the sign.

const DECIMAL = /^(-?)(\d+)(?:\.(\d+))?$/;

export function formatUsd(amount: string): string {
  const match = DECIMAL.exec(amount.trim());
  if (!match) return amount;
  const [, sign, whole, fraction = ""] = match;
  const grouped = whole!.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}$${grouped}.${fraction.padEnd(2, "0")}`;
}

const DATE_TIME = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?(Z|[+-]\d{2}:\d{2})?$/;

/** "2027-03-01T10:30:00+01:00" -> "2027-03-01 10:30 (UTC+01:00)": the provider's local time
 * with its offset, not converted to the browser's time zone. */
export function formatDateTime(value: string): string {
  const match = DATE_TIME.exec(value);
  if (!match) return value;
  const [, date, time, offset] = match;
  const zone = offset === undefined ? "" : offset === "Z" ? " (UTC)" : ` (UTC${offset})`;
  return `${date} ${time}${zone}`;
}
