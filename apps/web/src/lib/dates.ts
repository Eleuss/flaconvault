/**
 * Dates on the public pages, written out: "6 October 2026". One fixed time zone, so the server and every phone show the
 * same day for the same entry. Only the time of an earlier result follows the phone's own clock (components/local-time).
 */
const ZONE = "Europe/Berlin";

const day = (timeZone?: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone });
const clock = (timeZone?: string) => new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone });
const inZone = { day: day(ZONE), clock: clock(ZONE) };

/** "6 October 2026" for a time in unix seconds. Two times on the same day give the same text. */
export const longDate = (ts: number): string => inZone.day.format(new Date(ts * 1000));

/** "23 December 2026, 14:02", in the fixed zone or (`local`) in the zone of the device this runs on. */
export function longDateTime(ts: number, local = false): string {
  const at = new Date(ts * 1000);
  const f = local ? { day: day(), clock: clock() } : inZone;
  return `${f.day.format(at)}, ${f.clock.format(at)}`;
}
