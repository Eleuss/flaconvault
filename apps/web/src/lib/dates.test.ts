import { test } from "node:test";
import assert from "node:assert/strict";
import { longDate, longDateTime } from "./dates";

const utc = (...a: [number, number, number, number?, number?]) => Date.UTC(...a) / 1000;

test("dates are written out and follow one time zone, whatever the server's own is", () => {
  assert.equal(longDate(utc(2026, 9, 6, 12)), "6 October 2026");
  // 23:30 UTC is already the next day in Berlin, in summer and in winter
  assert.equal(longDate(utc(2026, 6, 1, 22, 30)), "2 July 2026");
  assert.equal(longDate(utc(2026, 11, 31, 23, 30)), "1 January 2027");
});

test("a time has the date and the clock, with midnight as 00", () => {
  assert.equal(longDateTime(utc(2026, 11, 23, 13, 2)), "23 December 2026, 14:02");
  assert.equal(longDateTime(utc(2026, 11, 22, 23, 5)), "23 December 2026, 00:05");
  assert.match(longDateTime(utc(2026, 11, 23, 13, 2), true), /^2[34] December 2026, \d\d:\d\d$/);
});
