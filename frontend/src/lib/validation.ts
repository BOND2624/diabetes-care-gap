/** Small checks shared by the campaign, settings, user and password forms. */

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function isValidEmail(value: string): boolean {
  return EMAIL_PATTERN.test(value.trim());
}

/** Parses text such as "5" into a whole number between min and max, or null if it is not one. */
export function parseWholeNumber(text: string, min: number, max: number): number | null {
  if (!/^\d+$/.test(text.trim())) return null;
  const value = Number(text);
  return value >= min && value <= max ? value : null;
}

export function isValidTime(value: string): boolean {
  return /^([01]\d|2[0-3]):[0-5]\d$/.test(value);
}

/** Both are HH:mm, so comparing the strings compares the times. */
export function isWindowOrdered(start: string, end: string): boolean {
  return start < end;
}
