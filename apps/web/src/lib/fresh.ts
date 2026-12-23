/**
 * How long a result page may say "just now", on the phone's own clock. Kept per result for the whole visit: the back
 * button brings a page back exactly as it was first drawn, with the seconds it had left then, and must not start anew.
 */
const ends = new Map<string, number>();

/** Is the time of this result over already, before the page is drawn? */
export const isOver = (id: string): boolean => (ends.get(id) ?? Infinity) <= Date.now();

/**
 * Calls `onOver` once `seconds` have passed since this result was first opened. Also after the phone has slept: timers
 * stand still then, so it looks at the clock when the page comes back. Returns how to stop.
 */
export function whenOver(id: string, seconds: number, onOver: () => void): () => void {
  const end = Math.min(ends.get(id) ?? Infinity, Date.now() + seconds * 1000);
  ends.set(id, end);
  const look = () => { if (Date.now() >= end) onOver(); };
  look();
  const timer = setTimeout(look, Math.max(0, end - Date.now()) + 50);
  document.addEventListener("visibilitychange", look);
  window.addEventListener("pageshow", look);
  return () => {
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", look);
    window.removeEventListener("pageshow", look);
  };
}
