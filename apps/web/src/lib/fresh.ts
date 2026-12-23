/**
 * How long a result page may say "just now", on the phone's own clock. Kept per result for the whole visit: the back
 * button brings a page back exactly as it was first drawn, with the seconds it had left then, and must not start anew.
 */
const ends = new Map<string, number>();

/** Is the time of this result over already, before the page is drawn? */
export const isOver = (id: string): boolean => (ends.get(id) ?? Infinity) <= Date.now();

/**
 * Calls `onOver` once `seconds` have passed since this result was first opened. Two clocks can say so: the timer, which
 * goes on when the phone's time is set back, and the phone's time, which goes on while the phone sleeps and no timer
 * runs (looked at when the page comes back). Returns how to stop.
 */
export function whenOver(id: string, seconds: number, onOver: () => void): () => void {
  const end = Math.min(ends.get(id) ?? Infinity, Date.now() + seconds * 1000);
  ends.set(id, end);
  const over = () => { ends.set(id, 0); onOver(); };        // 0: over for good, also for the next visit
  const look = () => { if (Date.now() >= end) over(); };
  look();
  const timer = setTimeout(over, Math.max(0, end - Date.now()));
  document.addEventListener("visibilitychange", look);
  window.addEventListener("pageshow", look);
  return () => {
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", look);
    window.removeEventListener("pageshow", look);
  };
}
