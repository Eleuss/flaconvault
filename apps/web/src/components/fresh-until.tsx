"use client";
import { useEffect, useState, type ReactNode } from "react";
import { isOver, whenOver } from "@/lib/fresh";

/**
 * Shows `now` until `seconds` have passed, then `later`: a page left open must not go on saying "Seal genuine". Both
 * come from the server, so the change needs no connection.
 */
export function FreshUntil({ id, seconds, now, later }: { id: string; seconds: number; now: ReactNode; later: ReactNode }) {
  const [over, setOver] = useState(() => isOver(id));
  useEffect(() => whenOver(id, seconds, () => setOver(true)), [id, seconds]);
  return over ? later : now;
}
