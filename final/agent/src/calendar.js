// NYSE trading calendar helpers for the weekly rebalance rule (PLAN.md: signal at Wednesday
// close, trade at Thursday close, or the next trading day if Thursday is a holiday).

// NYSE full-day closures, 2026-2027.
export const NYSE_HOLIDAYS = new Set([
  '2026-01-01', '2026-01-19', '2026-02-16', '2026-04-03', '2026-05-25', '2026-06-19',
  '2026-07-03', '2026-09-07', '2026-11-26', '2026-12-25',
  '2027-01-01', '2027-01-18', '2027-02-15', '2027-03-26', '2027-05-31', '2027-06-18',
  '2027-07-05', '2027-09-06', '2027-11-25', '2027-12-24',
]);

export const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

export function isIsoDate(value) {
  if (typeof value !== 'string' || !DATE_RE.test(value)) return false;
  const d = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(d.getTime()) && d.toISOString().slice(0, 10) === value;
}

export function addDays(date, n) {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

// 0 = Sunday ... 3 = Wednesday ... 6 = Saturday.
export function weekday(date) {
  return new Date(`${date}T00:00:00Z`).getUTCDay();
}

export function isTradingDay(date) {
  const w = weekday(date);
  return w !== 0 && w !== 6 && !NYSE_HOLIDAYS.has(date);
}

export function nextTradingDay(date) {
  let d = addDays(date, 1);
  while (!isTradingDay(d)) d = addDays(d, 1);
  return d;
}

// The first Wednesday strictly after `date`.
export function nextWednesday(date) {
  let d = addDays(date, 1);
  while (weekday(d) !== 3) d = addDays(d, 1);
  return d;
}

// The trade date for a Wednesday signal: Thursday, or the next trading day after it.
export function tradeDateForSignal(wednesday) {
  const thursday = addDays(wednesday, 1);
  return isTradingDay(thursday) ? thursday : nextTradingDay(thursday);
}

export function tradingDays(start, end) {
  const days = [];
  for (let d = start; d <= end; d = addDays(d, 1)) if (isTradingDay(d)) days.push(d);
  return days;
}
