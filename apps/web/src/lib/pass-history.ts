/**
 * The history on a pass, in plain words: what happened to the bottle's seal, newest first. Equal checks of one day are
 * one line ("Seal checked 4 times"). Only entries of the pass itself appear here; attempts that failed and the orders of
 * the wallet market are no part of it.
 */
import { EventType, Indicator, SealKind, Tier } from "@flaconvault/proof";
import type { PassportEvent } from "./api";
import { longDate } from "./dates";

export interface HistoryLine { key: string; date: string; title: string; note: string | null }

/** Reports anybody can send without a tap: only the newest few are listed, so they can't bury the history. */
export const MAX_REPORTS_SHOWN = 3;
const REPORT = "A visitor reported that the seal doesn't answer. Not checked yet.";

const read = (code: unknown): boolean => code === Indicator.INTACT || code === Indicator.TRIGGERED;

/** The words for one entry; null for one that doesn't belong in the history. */
function titleOf(e: PassportEvent): string | null {
  const p = e.payload ?? {};
  switch (e.type) {
    case EventType.MINT: return "Pass created";
    case EventType.SEAL_ATTACH: return p.kind === SealKind.BOX || p.kindName === "BOX" ? "Seal attached to the carton" : "Seal attached to the neck of the bottle";
    case EventType.SEAL_DEAD: return e.status === "reported" ? REPORT : "Seal taken out of use, pass closed";
    case EventType.SCAN: {
      const claimed = (p.attester ?? {}) as Record<string, unknown>;
      const tier = p.tier ?? claimed.tier;
      if (p.purpose === "BIRTH" || tier === Tier.BIRTH) return "First check after sealing";
      if (p.purpose === "PRE_SHIP" || p.kind === "pre_ship") return "Seal checked before shipping";
      if (p.purpose === "RECEIPT" || p.kind === "receipt") return "Seal checked on arrival";
      const card = (p.indicators ?? {}) as Record<string, unknown>;
      if (!read(card.heat) && !read(card.humidity)) return "Seal checked";
      // a partner's name only from an entry the partner itself has signed; before that the entry merely claims it
      if (e.status === "confirmed" && e.scanBy === "PARTNER") return `Condition checked by ${e.actorLabel ?? "a partner"}`;
      return "Condition checked by a visitor";
    }
    default: return null;
  }
}

/** `payload.seed`: a made-up entry of the demo data. */
const noteOf = (e: PassportEvent): string | null =>
  e.payload?.seed === true ? "Example entry" : e.status === "pending" ? "Not confirmed yet" : null;

const times = (title: string, n: number): string => (n === 1 ? title : `${title} ${n === 2 ? "twice" : `${n} times`}`);

export function passHistory(events: PassportEvent[]): { lines: HistoryLine[]; olderReports: number } {
  const newestFirst = [...events].sort((a, b) => b.ts - a.ts || b.id - a.id);
  const lines: Array<HistoryLine & { count: number }> = [];
  let reports = 0;
  for (const e of newestFirst) {
    const title = e.status === "failed" ? null : titleOf(e);
    if (!title) continue;
    if (title === REPORT && ++reports > MAX_REPORTS_SHOWN) continue;
    const date = longDate(e.ts), note = noteOf(e);
    const same = e.type === EventType.SCAN ? lines.find((l) => l.date === date && l.title === title && l.note === note) : undefined;
    if (same) same.count++;
    else lines.push({ key: String(e.id), date, title, note, count: 1 });
  }
  return {
    lines: lines.map(({ count, ...l }) => ({ ...l, title: times(l.title, count) })),
    olderReports: Math.max(0, reports - MAX_REPORTS_SHOWN),
  };
}

const genuineChecks = (events: PassportEvent[]) => events.filter((e) => e.type === EventType.SCAN && e.status === "confirmed");

/** When a seal of this bottle last answered; null while nobody has checked it. */
export const lastChecked = (events: PassportEvent[]): number | null =>
  genuineChecks(events).reduce<number | null>((max, e) => (max == null || e.ts > max ? e.ts : max), null);

/** A report that a seal doesn't answer, and that seal hasn't answered since. */
export function hasOpenReport(events: PassportEvent[]): boolean {
  const checks = genuineChecks(events);
  return events.some((r) => r.type === EventType.SEAL_DEAD && r.status === "reported"
    && !checks.some((c) => c.ts > r.ts && (!r.sealUidHash || !c.sealUidHash || c.sealUidHash === r.sealUidHash)));
}

/** Who sealed the bottle: the name our own records hold for whoever attached the seal, never one that was sent to us. */
export const sealedBy = (events: PassportEvent[]): string | null =>
  events.find((e) => e.type === EventType.SEAL_ATTACH && e.status === "confirmed")?.actorLabel ?? null;
