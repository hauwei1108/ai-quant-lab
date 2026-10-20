// Exchange calendar, clock and synthetic 60-second marks for the preview fixture.
// Pure functions only: no account, database, market feed or network reader.

export const previewToday = "2026-08-26";
export const firstPaperDate = "2026-07-06";
// TAIFEX closures inside the preview window (rules/calendars/taifex-2026.json); weekends are closed too.
const closures = new Set(["2026-07-10"]);

const minute = 60_000;
const dayMilliseconds = 86_400_000;
const taipeiOffset = 8 * 3_600_000;

const dateValue = (date: string) => Date.parse(date + "T00:00:00Z");
const dateText = (value: number) => new Date(value).toISOString().slice(0, 10);

export function addDays(date: string, days: number): string {
  return dateText(dateValue(date) + days * dayMilliseconds);
}

export function isTradingDate(date: string): boolean {
  const weekday = new Date(dateValue(date)).getUTCDay();
  return weekday !== 0 && weekday !== 6 && !closures.has(date);
}

export function calendarDates(from: string, to: string): string[] {
  const dates: string[] = [];
  for (let date = from; date <= to; date = addDays(date, 1)) dates.push(date);
  return dates;
}

export function previousTradingDate(date: string): string {
  let candidate = addDays(date, -1);
  while (!isTradingDate(candidate)) candidate = addDays(candidate, -1);
  return candidate;
}

function nextTradingDate(date: string): string {
  let candidate = addDays(date, 1);
  while (!isTradingDate(candidate)) candidate = addDays(candidate, 1);
  return candidate;
}

// Taipei wall clock to an instant, and an instant back to RFC 3339 in Taipei.
export function at(date: string, clock: string): number {
  return Date.parse(`${date}T${clock}+08:00`);
}

export function iso(instant: number): string {
  return new Date(instant + taipeiOffset).toISOString().slice(0, 19) + "+08:00";
}

export type Session = "day" | "night";

// A night session belongs to the next trading date: Thursday night before a closed
// Friday, and Friday night, both belong to the following Monday.
export function sessionWindow(date: string, session: Session): { open: number; close: number } {
  if (session === "day") return { open: at(date, "08:45:00"), close: at(date, "13:45:00") };
  const previous = previousTradingDate(date);
  return { open: at(previous, "15:00:00"), close: at(addDays(previous, 1), "05:00:00") };
}

// The exchange trading date of an instant inside an open session, or null when closed.
export function tradingDateAt(instant: number): string | null {
  const local = new Date(instant + taipeiOffset);
  const date = dateText(local.getTime() - (local.getTime() % dayMilliseconds));
  const clock = local.getUTCHours() * 60 + local.getUTCMinutes();
  if (clock >= 8 * 60 + 45 && clock < 13 * 60 + 45) return isTradingDate(date) ? date : null;
  if (clock >= 15 * 60) return isTradingDate(date) ? nextTradingDate(date) : null;
  if (clock < 5 * 60) {
    const opened = addDays(date, -1);
    return isTradingDate(opened) ? nextTradingDate(opened) : null;
  }
  return null;
}

// Monthly TMF contracts expire on the third Wednesday.
export function frontContract(date: string): string {
  const month = date.slice(0, 7);
  const first = new Date(dateValue(month + "-01")).getUTCDay();
  const expiry = month + "-" + String(1 + ((3 - first + 7) % 7) + 14).padStart(2, "0");
  const contractMonth = date <= expiry ? month : addDays(month + "-28", 7).slice(0, 7);
  return "TMF" + contractMonth.replace("-", "");
}

// Deterministic noise so every request and every test run sees the same fixture.
export function random(seed: string): () => number {
  let state = 2166136261;
  for (const character of seed) state = Math.imul(state ^ character.charCodeAt(0), 16777619);
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let value = Math.imul(state ^ (state >>> 15), 1 | state);
    value = (value + Math.imul(value ^ (value >>> 7), 61 | value)) ^ value;
    return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
  };
}

export function between(next: () => number, low: number, high: number): number {
  return low + Math.floor(next() * (high - low + 1));
}

function gaussian(next: () => number): number {
  return Math.sqrt(-2 * Math.log(1 - next())) * Math.cos(2 * Math.PI * next());
}

export interface Mark { at: number; price: number }

// Broker position polls every 60 seconds while a position is held, only inside open
// sessions. The price is a Brownian bridge through the anchors (entry, session closes,
// exit), so recorded fills sit exactly on the line. A long never trades through its stop
// before the exit anchor (reflection), and polls inside `gaps` are missing.
export function holdingMarks(seed: string, anchors: Array<[number, number]>, side: 1 | -1, stop: number, gaps: Array<[number, number]> = []): Mark[] {
  const next = random(seed);
  const start = anchors[0][0];
  const end = anchors[anchors.length - 1][0];
  const times: number[] = [];
  for (let instant = start; instant <= end; instant += minute) if (tradingDateAt(instant)) times.push(instant);
  // Each anchor binds the last poll at or before it (a session close binds 13:44, 04:59).
  const anchorIndex = anchors.map(([instant]) => times.reduce((found, time, index) => (time <= instant ? index : found), 0));
  const prices = new Array<number>(times.length).fill(0);
  for (let segment = 0; segment + 1 < anchors.length; segment++) {
    const from = anchorIndex[segment];
    const to = anchorIndex[segment + 1];
    const walk = [0];
    for (let index = from + 1; index <= to; index++) {
      const resumed = times[index] - times[index - 1] > 5 * minute;
      const sigma = resumed ? 55 : isNight(times[index]) ? 9 : 14;
      walk.push(walk[walk.length - 1] + sigma * gaussian(next));
    }
    const steps = Math.max(to - from, 1);
    const [fromPrice, toPrice] = [anchors[segment][1], anchors[segment + 1][1]];
    for (let index = from; index <= to; index++) {
      const share = (index - from) / steps;
      prices[index] = fromPrice + walk[index - from] - share * walk[to - from] + share * (toPrice - fromPrice);
    }
  }
  const floor = stop + side * 6;
  return times.flatMap((time, index) => {
    if (gaps.some(([from, to]) => time >= from && time < to)) return [];
    let price = prices[index];
    if (index < times.length - 1 && (price - floor) * side < 0) price = 2 * floor - price;
    return [{ at: time, price: Math.round(price) }];
  });
}

function isNight(instant: number): boolean {
  const hour = new Date(instant + taipeiOffset).getUTCHours();
  return hour >= 15 || hour < 5;
}
