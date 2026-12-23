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
const REPORT = "A visitor reported that the seal doesn't answer";

const read = (code: unknown): boolean => code === Indicator.INTACT || code === Indicator.TRIGGERED;
/** The readings of the card that sits with the bottle; empty for a tap. */
const cardOf = (e: PassportEvent) => (e.payload?.indicators ?? {}) as Record<string, unknown>;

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
      const heat = read(cardOf(e).heat), humidity = read(cardOf(e).humidity);
      if (!heat && !humidity) return "Seal checked";
      // a partner's name only from an entry the partner itself has signed; before that the entry merely claims it
      const by = e.status === "confirmed" && e.scanBy === "PARTNER" ? e.actorLabel ?? "a partner" : "a visitor";
      return `${heat && humidity ? "Heat and humidity" : heat ? "Heat" : "Humidity"} checked by ${by}`;
    }
    default: return null;
  }
}

/** What the card had recorded by then: a field that has turned stays turned, and a buyer has to see it. */
function recorded(e: PassportEvent): string | null {
  const card = cardOf(e);
  const turned = [["heat", "above 40 °C"], ["humidity", "above 60 % humidity"], ["uv", "UV light"]].filter(([field]) => card[field] === Indicator.TRIGGERED).map(([, words]) => words);
  return turned.length ? `Recorded: ${turned.join(", ")}` : null;
}

/** `payload.seed`: a made-up entry of the demo data. */
function noteOf(e: PassportEvent, events: PassportEvent[]): string | null {
  if (isReport(e)) return { open: "Not checked yet", answered: "It has answered since", "out of use": null }[afterReport(e, events)];
  const notes = [e.payload?.seed === true ? "Example entry" : e.status === "pending" ? "Not confirmed yet" : null, e.type === EventType.SCAN ? recorded(e) : null];
  return notes.filter(Boolean).join(". ") || null;
}

const times = (title: string, n: number): string => (n === 1 ? title : `${title} ${n === 2 ? "twice" : `${n} times`}`);

/** `correctedAt`: a correction is no event, the pass only says when the last one was. */
export function passHistory(events: PassportEvent[], correctedAt: number | null = null): { lines: HistoryLine[]; olderReports: number } {
  const newestFirst = [...events].sort((a, b) => b.ts - a.ts || b.id - a.id);
  const lines: Array<HistoryLine & { count: number; ts: number }> = [];
  let reports = 0;
  for (const e of newestFirst) {
    const title = e.status === "failed" ? null : titleOf(e);
    if (!title) continue;
    if (title === REPORT && ++reports > MAX_REPORTS_SHOWN) continue;
    const date = longDate(e.ts), note = noteOf(e, events);
    const same = e.type === EventType.SCAN ? lines.find((l) => l.date === date && l.title === title && l.note === note) : undefined;
    if (same) same.count++;
    else lines.push({ key: String(e.id), date, title, note, count: 1, ts: e.ts });
  }
  if (correctedAt != null) {
    const before = lines.findIndex((l) => l.ts <= correctedAt);
    lines.splice(before < 0 ? lines.length : before, 0, { key: "corrected", date: longDate(correctedAt), title: "Details corrected", note: null, count: 1, ts: correctedAt });
  }
  return {
    lines: lines.map(({ key, date, title, note, count }) => ({ key, date, title: times(title, count), note })),
    olderReports: Math.max(0, reports - MAX_REPORTS_SHOWN),
  };
}

const genuineChecks = (events: PassportEvent[]) => events.filter((e) => e.type === EventType.SCAN && e.status === "confirmed");

/** When a seal of this bottle last answered; null while nobody has checked it. */
export const lastChecked = (events: PassportEvent[]): number | null =>
  genuineChecks(events).reduce<number | null>((max, e) => (max == null || e.ts > max ? e.ts : max), null);

const isReport = (e: PassportEvent): boolean => e.type === EventType.SEAL_DEAD && e.status === "reported";

/** What became of a report: we took that seal out of use ourselves, it has answered a tap since, or nothing so far. */
function afterReport(report: PassportEvent, events: PassportEvent[]): "out of use" | "answered" | "open" {
  const sameSeal = (e: PassportEvent) => !report.sealUidHash || !e.sealUidHash || e.sealUidHash === report.sealUidHash;
  if (events.some((e) => e.type === EventType.SEAL_DEAD && e.status === "confirmed" && sameSeal(e))) return "out of use";
  return genuineChecks(events).some((c) => c.ts > report.ts && sameSeal(c)) ? "answered" : "open";
}

/** A report that a seal doesn't answer, and nobody has settled it: neither the seal by answering nor we. */
export const hasOpenReport = (events: PassportEvent[]): boolean => events.some((e) => isReport(e) && afterReport(e, events) === "open");

/** Who sealed the bottle: the name our own records hold for whoever attached the seal, never one that was sent to us. */
export const sealedBy = (events: PassportEvent[]): string | null =>
  events.find((e) => e.type === EventType.SEAL_ATTACH && e.status === "confirmed")?.actorLabel ?? null;
