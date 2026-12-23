"use client";
import { useEffect, useState } from "react";
import { longDateTime } from "@/lib/dates";

/** A time in the phone's own zone. The first paint has the server's, so the page also reads right without JavaScript. */
export function LocalTime({ ts }: { ts: number }) {
  const [text, setText] = useState(() => longDateTime(ts));
  useEffect(() => { setText(longDateTime(ts, true)); }, [ts]);
  return <time dateTime={new Date(ts * 1000).toISOString()}>{text}</time>;
}
