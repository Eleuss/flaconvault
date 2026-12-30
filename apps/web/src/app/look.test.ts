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
const LIGHT = tokens(/^:root \{\n([\s\S]*?)\n\}/m.exec(css)?.[1] ?? "");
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
/** WCAG contrast, to one decimal. */
function contrast(a: string, b: string): number {
  const [hi, lo] = [a, b].map((c) => { const [r, g, bl] = linear(c); return 0.2126 * r + 0.7152 * g + 0.0722 * bl; }).sort((x, y) => y - x);
  return Math.round(((hi + 0.05) / (lo + 0.05)) * 10) / 10;
}

test("every colour has its value for dark mode", () => {
  assert.ok(Object.keys(LIGHT).length > 15);
  assert.deepEqual(Object.keys(DARK), Object.keys(LIGHT));
  assert.match(css, /color-scheme: light dark;/, "scroll bars and form controls go along");
  assert.deepEqual(tailwind.theme?.extend?.borderColor, { DEFAULT: "var(--edge)" }, "an edge without a colour of its own turns too");
});

test("every text reads on the grounds it stands on, in both modes (WCAG AA)", () => {
  const PAIRS: Array<[string, string[]]> = [
    ["--ink", ["--bg", "--surface", "--second", "--line"]],
    ["--muted", ["--bg", "--surface"]],
    ["--link", ["--bg", "--surface"]],
    ["--on-brand", ["--brand", "--brand-hover"]],
    ...["--ok", "--warn", "--bad", "--none"].map((t): [string, string[]] => [t, [`${t}-tint`, "--surface"]]),
  ];
  for (const [mode, set] of [["light", LIGHT], ["dark", DARK]] as const) {
    for (const [text, grounds] of PAIRS) for (const ground of grounds) {
      const k = contrast(set[text], set[ground]);
      assert.ok(k >= 4.5, `${mode}: ${text} on ${ground} is ${k}:1`);
    }
    assert.ok(contrast(set["--mark"], set["--bg"]) >= 3, `${mode}: the logo shows`);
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

test("no page writes a colour of its own: a fixed one would not turn in dark mode", () => {
  const files = (dir: string): string[] => readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? files(join(dir, e.name)) : /\.tsx$/.test(e.name) ? [join(dir, e.name)] : []));
  // What lies over a camera picture or is drawn onto one does not turn: the picture doesn't either.
  const ON_A_PICTURE = ["components/scan-flow.tsx", "components/vision-lab.tsx"];
  const found = files(SRC).filter((f) => !ON_A_PICTURE.some((p) => f.endsWith(p)))
    .flatMap((f) => [...readFileSync(f, "utf8").matchAll(/\b(?:bg|text|border|fill|stroke|ring|from|to|via)-(?:white|black|\[#)[^\s"'`]*|#[0-9a-f]{6}\b/gi)].map((m) => `${f.slice(SRC.length + 1)}: ${m[0]}`));
  assert.deepEqual(found, ["app/layout.tsx: #f5f2ec", "app/layout.tsx: #121110"], "only the browser's bar, which can't read a variable");
});
