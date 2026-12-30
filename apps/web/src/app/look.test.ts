/** Light and dark mode, from the colours in globals.css. The pages follow the device; there is no switch and nothing is stored. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Logo } from "@/components/logo";
import tailwind from "../../tailwind.config";

const SRC = resolve(__dirname, "..");
const css = readFileSync(join(SRC, "app/globals.css"), "utf8");
const tokens = (block: string) => Object.fromEntries([...block.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
const LIGHT = tokens(/^:root,\n\.paper \{\n([\s\S]*?)\n\}/m.exec(css)?.[1] ?? "");
const DARK = tokens(/@media \(prefers-color-scheme: dark\) \{\n {2}:root \{\n([\s\S]*?)\n {2}\}/.exec(css)?.[1] ?? "");

/** Linear red, green and blue of `#rrggbb` or `oklch(l c h)`. */
function linear(colour: string): number[] {
  const hex = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/.exec(colour);
  if (hex) return hex.slice(1).map((v) => parseInt(v, 16) / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  const [l, c, h] = (/^oklch\(([\d.]+) ([\d.]+) ([\d.]+)\)$/.exec(colour) ?? assert.fail(`not a colour this test can read: ${colour}`)).slice(1).map(Number);
  const [a, b] = [c * Math.cos((h * Math.PI) / 180), c * Math.sin((h * Math.PI) / 180)];
  const [x, y, z] = [l + 0.3963377774 * a + 0.2158037573 * b, l - 0.1055613458 * a - 0.0638541728 * b, l - 0.0894841775 * a - 1.291485548 * b].map((v) => v ** 3);
  return [4.0767416621 * x - 3.3077115913 * y + 0.2309699292 * z, -1.2684380046 * x + 2.6097574011 * y - 0.3413193965 * z, -0.0041960863 * x - 0.7034186147 * y + 1.707614701 * z]
    .map((v) => Math.min(1, Math.max(0, v)));
}
/** WCAG contrast. */
function contrast(a: string, b: string): number {
  const [hi, lo] = [a, b].map((c) => { const [r, g, bl] = linear(c); return 0.2126 * r + 0.7152 * g + 0.0722 * bl; }).sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}
const MODES = [["light", LIGHT], ["dark", DARK]] as const;
const STATUS = ["--ok", "--warn", "--bad", "--none"];

/** A colour that is written out: as numbers, or by one of Tailwind's own names. It would not turn in dark mode. */
const FIXED = /(?<!&)#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})(?![\w-])|\b(?:rgb|hsl|hwb|oklch|oklab|lab|lch)a?\(|\b(?:bg|text|border(?:-[trblxyse])?|divide|outline|ring(?:-offset)?|fill|stroke|from|via|to|decoration|accent|caret|shadow|placeholder)-(?:white|black|(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d+)(?![\w-])/gi;

test("every colour has its value for dark mode, and every class takes its colour from there", () => {
  assert.ok(Object.keys(LIGHT).length > 15);
  assert.deepEqual(Object.keys(DARK), Object.keys(LIGHT));
  assert.match(css, /color-scheme: light dark;/, "scroll bars and form controls go along");
  const values = (o: object): string[] => Object.values(o).flatMap((v) => (typeof v === "string" ? [v] : values(v)));
  const { colors, borderColor } = tailwind.theme?.extend ?? {};
  assert.deepEqual([...values(colors ?? {}), ...values(borderColor ?? {})].sort(), Object.keys(LIGHT).map((t) => `var(${t})`).sort());
  assert.deepEqual(borderColor, { DEFAULT: "var(--edge)" }, "an edge without a colour of its own turns too");
  const rules = css.replace(/\/\*[\s\S]*?\*\//g, "").replace(/--[\w-]+:[^;]+;/g, "");
  assert.deepEqual(rules.match(FIXED), null, "no rule in globals.css writes a colour of its own");
});

test("every text reads on the grounds it stands on, in both modes (WCAG AA)", () => {
  const PAIRS: Array<[string, string[]]> = [
    ["--ink", ["--bg", "--surface", "--second", "--line"]],
    ["--muted", ["--bg", "--surface", "--second"]],
    ["--link", ["--bg", "--surface"]],
    ["--on-brand", ["--brand", "--brand-hover"]],
    ...STATUS.map((t): [string, string[]] => [t, [`${t}-tint`, "--bg", "--surface"]]),
  ];
  for (const [mode, set] of MODES) {
    for (const [text, grounds] of PAIRS) for (const ground of grounds) {
      const k = contrast(set[text], set[ground]);
      assert.ok(k >= 4.5, `${mode}: ${text} on ${ground} is ${k.toFixed(2)}:1`);
    }
    assert.ok(contrast(set["--mark"], set["--bg"]) >= 3, `${mode}: the logo shows`);
    for (const t of STATUS) assert.ok(!["--brand", "--brand-hover", "--link", "--mark"].some((b) => set[b] === set[t]), `${mode}: ${t} is not the brand's colour`);
  }
});

test("what shows on its ground in light mode shows in dark mode too", () => {
  const GROUNDS = ["--bg", "--surface", "--second", "--line"];
  for (const [i, a] of GROUNDS.entries()) for (const b of GROUNDS.slice(i + 1)) {
    const [light, dark] = MODES.map(([, set]) => contrast(set[a], set[b]));
    assert.ok(dark >= light, `${b} on ${a}: ${dark.toFixed(3)}:1 in dark mode, ${light.toFixed(3)}:1 in light mode`);
  }
});

test("the browser's own bar wears the page's ground in both modes", () => {
  const layout = readFileSync(join(SRC, "app/layout.tsx"), "utf8");
  assert.ok(layout.includes(`{ media: "(prefers-color-scheme: light)", color: "${LIGHT["--bg"]}" }`));
  assert.ok(layout.includes(`{ media: "(prefers-color-scheme: dark)", color: "${DARK["--bg"]}" }`));
  assert.ok(layout.includes('colorScheme: "light dark"'));
});

test("the logo is one flat colour that turns with the mode, the keyhole cut out", () => {
  const html = renderToStaticMarkup(createElement(Logo));
  const file = readFileSync(resolve(SRC, "../public/logo-mark.svg"), "utf8");
  assert.equal(/ d="([^"]+)"/.exec(html)?.[1], /<path[^>]* d="([^"]+)"/.exec(file)?.[1], "the designer's shape");
  assert.match(html, /<svg [^>]*aria-hidden="true" class="[^"]*\btext-mark\b/);
  assert.match(html, /<path fill="currentColor" fill-rule="evenodd"/);
  assert.equal(html.match(/<path/g)?.length, 1, "no second shape over the keyhole");
});

test("no page writes a colour of its own, but for these", () => {
  const files = (dir: string): string[] => readdirSync(dir, { withFileTypes: true })
    .flatMap((e) => (e.isDirectory() ? files(join(dir, e.name)) : /(?<!\.test)\.tsx?$/.test(e.name) ? [join(dir, e.name)] : []));
  const found = files(SRC).flatMap((f) => {
    const colours = readFileSync(f, "utf8").match(FIXED);
    return colours ? [[f.slice(SRC.length + 1), colours.join(" ")]] : [];
  });
  assert.deepEqual(Object.fromEntries(found), {
    "app/layout.tsx": "#f5f2ec #121110", // the browser's bar, a value for each mode: it can't read a variable
    "app/manifest.ts": "#f5f2ec #f5f2ec", // an installed app's first screen: there is one value for both modes
    "components/scan-flow.tsx": "rgba( border-white #141414 text-white", // over the camera's picture, or drawn into it
    "components/vision-lab.tsx": "#b7791f #2f7a4f #b3261e #b7791f #2f7a4f #b3261e #8a938c", // drawn onto the photo of the card
    "lib/card.ts": "#000 #000", // the card as it is printed
    "lib/dev-wallet.ts": "#171C19 #A6651B", // the test wallet's own picture
  });
});
