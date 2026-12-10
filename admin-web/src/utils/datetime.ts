import dayjs from 'dayjs';
import utc from 'dayjs/plugin/utc';

dayjs.extend(utc);

const HAS_OFFSET = /(?:Z|[+-]\d{2}:?\d{2})$/i;

/**
 * Render an API timestamp in the browser's local timezone.
 *
 * The backend stores naive UTC datetimes and serialises them with
 * `.isoformat()`, so most values carry no `Z`/offset. Parsing those as local
 * time would silently shift them; values with an explicit offset are parsed
 * as-is. Invalid input falls back to the raw string rather than showing
 * "Invalid Date".
 */
export function formatDateTime(value?: string | null): string {
  if (!value) return '-';
  const parsed = HAS_OFFSET.test(value) ? dayjs(value) : dayjs.utc(value);
  return parsed.isValid() ? parsed.local().format('YYYY-MM-DD HH:mm:ss') : value;
}
