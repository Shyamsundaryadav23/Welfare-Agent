/** Convert an HTML date input (YYYY-MM-DD) into an explicit timestamp.
 * A date selected as today means “when I am reporting this change”, not midnight
 * at the start of today. Older dates mean local midnight on that calendar day.
 * Using Date constructors (rather than appending Z) preserves the browser timezone.
 */
export function dateInputToEffectiveAt(value: string, now: Date = new Date()): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    throw new Error("Enter a valid effective date.");
  }
  const [year, month, day] = value.split("-").map(Number);
  const selected = new Date(year, month - 1, day, 0, 0, 0, 0);
  if (selected.getFullYear() !== year || selected.getMonth() !== month - 1 || selected.getDate() !== day) {
    throw new Error("Enter a valid calendar date.");
  }
  const isToday = selected.getFullYear() === now.getFullYear()
    && selected.getMonth() === now.getMonth()
    && selected.getDate() === now.getDate();
  if (isToday) return now.toISOString();
  return selected.toISOString();
}
