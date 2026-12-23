"use client";
import { useEffect, useState, type ReactNode } from "react";

/**
 * When each result opened in this visit stops being "just now", on the phone's own clock. Kept outside the component:
 * the back button brings a result page back exactly as it was first drawn, with the seconds it had left then.
 */
const ends = new Map<string, number>();

/**
 * Shows `now` until `seconds` have passed, then `later`: a page left open must not go on saying "Seal genuine". Both
 * come from the server, so the change needs no connection. A phone that slept looks at the clock when it wakes up.
 */
export function FreshUntil({ id, seconds, now, later }: { id: string; seconds: number; now: ReactNode; later: ReactNode }) {
  const [over, setOver] = useState(() => (ends.get(id) ?? Infinity) <= Date.now());
  useEffect(() => {
    const end = Math.min(ends.get(id) ?? Infinity, Date.now() + seconds * 1000);
    ends.set(id, end);
    const look = () => { if (Date.now() >= end) setOver(true); };
    look();
    const timer = setTimeout(look, Math.max(0, end - Date.now()) + 50);
    document.addEventListener("visibilitychange", look);
    window.addEventListener("pageshow", look);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", look);
      window.removeEventListener("pageshow", look);
    };
  }, [id, seconds]);
  return over ? later : now;
}
