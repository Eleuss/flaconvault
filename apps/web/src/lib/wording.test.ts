/** The wording rules for everything a visitor reads here (the marketplace's docs/03-design-system.md has the same ones). */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import * as texts from "./seal-texts";
import * as saving from "./public-record";
import * as links from "./links";
import { sealResult } from "./seal-result";
import { daysLater, pass, tap, TAPPED_AT } from "@/test/samples";

const strings = (v: unknown): string[] =>
  typeof v === "string" ? [v] : Array.isArray(v) ? v.flatMap(strings) : v && typeof v === "object" ? Object.values(v).flatMap(strings) : [];
const results = ["VALID", "NO_RESPONSE", "REPLAY", "INVALID", "UNREGISTERED"].flatMap((verdict) =>
  [pass({ concentration: "EDP", volumeMl: 100, testPhase: true }), pass({ void: true }), null].flatMap((p) => ([null, "open", "done"] as const).flatMap((sealing) =>
    [TAPPED_AT, daysLater(2)].map((nowS) => sealResult({ tap: tap({ verdict, sealing }), pass: p, nowS })))));
/** Every sentence of the pages after a tap; a state name such as "not_loaded" is no sentence. */
const SAID = [...strings(Object.values(texts)), ...texts.howChecked(18), ...texts.howChecked(null), ...results.flatMap(strings), ...strings(Object.values(links))]
  .filter((s) => /[A-Z ]/.test(s) && !s.startsWith("https:"));
const PAGES = ["app/t/page.tsx", "app/page.tsx", "app/p/[serial]/page.tsx", "app/not-found.tsx", "app/p/[serial]/not-found.tsx", "app/error.tsx", "app/global-error.tsx", "app/layout.tsx", "app/manifest.ts",
  "app/privacy/page.tsx", "components/privacy-expert.tsx", "components/result-page.tsx", "components/tap-gate.tsx", "components/site-header.tsx", "components/site-footer.tsx", "components/chain-copy.tsx",
  "lib/seal-texts.ts", "lib/seal-result.ts", "lib/pass-history.ts"];
/** A page without its comments: what is left is code and the words it shows. */
const page = (file: string) => readFileSync(resolve(__dirname, "..", file), "utf8").replace(/\/\*[\s\S]*?\*\/|\{\/\*[\s\S]*?\*\/\}|(?<!:)\/\/.*$/gm, "");

/** Words that belong to a chain, and words that promise more than a seal can show. */
const CHAIN = /blockchain|solana|on[- ]chain|wallet|\bNFTs?\b|\btokens?\b|crypto|anchored/i;
const PROMISE = /authentic|guarantee|escrow|insur|trustless|tamper-?proof|counterfeit-?proof|100 ?%|\bproves?\b/i;
/** Drawn only with NEXT_PUBLIC_EXPERT_PAGES (app/seal-pages.test.ts and app/expert-pass.test.ts look at that). */
const EXPERT_PARTS = ["components/privacy-expert.tsx", "components/chain-copy.tsx"];
/** Public pages name a chain in one place: where the privacy page says that the copies of the test phase can't be deleted. */
const COPIES_MADE = /<PrivacySection title="Checks from our test phase">[\s\S]*?<\/PrivacySection>/;

/** The words written straight into a page's markup: between two tags, with nothing in them that only code has. */
const markup = (file: string) => [...page(file).replace(/&\w+;/g, "'").matchAll(/>([^<>{}=;()]*[A-Za-z][^<>{}=;()]*)(?=[<{])/g)].map((m) => m[1].trim());

test("the sentences after a tap need no chain word", () => {
  assert.ok(SAID.length > 60, `found ${SAID.length}`);
  for (const s of [...SAID, ...strings(Object.values(saving)).filter((x) => x !== saving.ADVANCED)]) assert.doesNotMatch(s, CHAIN, s);
});

test("no public page names a chain or promises too much: header, footer, titles and the pages' own sentences", () => {
  assert.match(page("app/privacy/page.tsx"), COPIES_MADE);
  for (const f of PAGES.filter((f) => !EXPERT_PARTS.includes(f))) {
    const words = page(f).replace(COPIES_MADE, "");
    assert.doesNotMatch(words, CHAIN, f);
    // the only "genuine" outside a comment is the verdict itself
    assert.doesNotMatch(words, PROMISE, f);
  }
});

test("nothing promises more than a seal can show", () => {
  for (const s of SAID) {
    assert.doesNotMatch(s, PROMISE, s);
    // "genuine" is a word about the seal, and only about the seal
    if (/genuine/i.test(s)) assert.equal(s, "Seal genuine");
  }
});

test("a page that couldn't check says that this means nothing about the bottle", () => {
  for (const m of [texts.DOWN, texts.BUSY, texts.FAILED, texts.NOT_LOADED, texts.PASS_NOT_LOADED, texts.PAGE_NOT_LOADED]) assert.match(m.text, /^This says nothing about the bottle\./, m.title);
});

test("the house style: no middle dots, no arrows, no exclamation marks, no words in capitals, the pass is a pass", () => {
  const CAPS = /\b(?!FAQ|NFC|GPS|JSON|IP|XS|SN|EDP)[A-Z]{3,}\b/;
  for (const s of SAID) {
    assert.doesNotMatch(s, /[·→›»!]/, s);
    assert.doesNotMatch(s, CAPS, s);
    assert.doesNotMatch(s, /passport|anchor|damaged|sorry|please|oops/i, s);
  }
  assert.ok(markup("app/privacy/page.tsx").some((w) => w.includes("No account, no cookies")), "the markup is really read");
  for (const f of PAGES) {
    assert.doesNotMatch(page(f), /[·→›»]/, f);
    for (const words of markup(f)) assert.doesNotMatch(words, /passport|damaged|sorry|please/i, `${f}: ${words}`);
    assert.doesNotMatch(page(f), /font-serif|\bamber\b|uppercase/, `${f}: the old look`);
  }
});
