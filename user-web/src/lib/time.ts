import { format } from 'date-fns';

/** Beijing has no DST, so a fixed offset is exact. */
const BEIJING_OFFSET_MS = 8 * 60 * 60 * 1000;

export const BEIJING_TIME_ZONE = 'Asia/Shanghai';

/**
 * Zone-less server datetimes: the backend serializes UTC without an offset
 * (`utcnow()` and AgentScope's `datetime.now()` inside the UTC container).
 * `new Date()` would read those as browser-local, showing UTC wall time.
 */
const NAIVE_DATETIME_RE = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(?:\.\d+)?)?$/;

/**
 * Parse a server timestamp, anchoring zone-less strings to UTC. Strings
 * that already carry `Z` or an offset (client-generated ones) pass through
 * unchanged. Returns `null` for empty or unparseable input.
 */
export function parseServerDate(value: string | Date | null | undefined): Date | null {
	if (value === null || value === undefined || value === '') return null;
	if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value;

	const normalized = NAIVE_DATETIME_RE.test(value) ? `${value.replace(' ', 'T')}Z` : value;
	const parsed = new Date(normalized);
	return Number.isNaN(parsed.getTime()) ? null : parsed;
}

/**
 * Shift an instant so date-fns / `toLocale*` render its Beijing wall clock
 * regardless of the browser's own timezone.
 */
export function toBeijingWallClock(date: Date): Date {
	return new Date(date.getTime() + BEIJING_OFFSET_MS + date.getTimezoneOffset() * 60_000);
}

/** Format a timestamp (parsed as {@link parseServerDate}) in Beijing time. */
export function formatBeijing(
	value: string | Date | null | undefined,
	pattern: string,
	fallback = '',
): string {
	const date = parseServerDate(value);
	return date ? format(toBeijingWallClock(date), pattern) : fallback;
}

/** Whether an instant falls on the current Beijing calendar day. */
export function isBeijingToday(value: string | Date | null | undefined): boolean {
	const date = parseServerDate(value);
	if (!date) return false;
	return formatBeijing(date, 'yyyy-MM-dd') === formatBeijing(new Date(), 'yyyy-MM-dd');
}

/** `toLocaleDateString` fixed to Beijing time. */
export function beijingLocaleDate(
	value: string | Date | null | undefined,
	locale?: string,
	options: Intl.DateTimeFormatOptions = {},
): string {
	const date = parseServerDate(value);
	return date ? date.toLocaleDateString(locale, { ...options, timeZone: BEIJING_TIME_ZONE }) : '';
}

/** `toLocaleString` fixed to Beijing time. */
export function beijingLocaleString(
	value: string | Date | null | undefined,
	locale?: string,
	options: Intl.DateTimeFormatOptions = {},
): string {
	const date = parseServerDate(value);
	return date ? date.toLocaleString(locale, { ...options, timeZone: BEIJING_TIME_ZONE }) : '';
}
