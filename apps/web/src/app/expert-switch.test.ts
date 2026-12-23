/** NEXT_PUBLIC_EXPERT_PAGES off, as in production: nothing of the wallet pages answers, and no public page loads them. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { NextRequest } from "next/server";
import { EXPERT_PAGES } from "@/lib/config";
import * as actionsJson from "./actions.json/route";
import * as confirm from "./api/actions/verify-buy/confirm/route";
import * as verifyBuy from "./api/actions/verify-buy/route";

const SRC = resolve(__dirname, "..");
const APP = join(SRC, "app");
const files = (dir: string): string[] => readdirSync(dir).flatMap((f) => { const p = join(dir, f); return statSync(p).isDirectory() ? files(p) : [p]; });
const source = (file: string) => readFileSync(file, "utf8");

test("the switch is off unless it says exactly true", () => {
  assert.equal(EXPERT_PAGES, false);
  // read on its source, because the value is fixed when the module loads: "false", "1" and "TRUE" must stay off
  assert.match(source(join(SRC, "lib/config.ts")), /^export const EXPERT_PAGES = process\.env\.NEXT_PUBLIC_EXPERT_PAGES === "true";$/m);
});

test("the Solana Action endpoints answer 404 and ask nobody", async (t) => {
  const asked = t.mock.method(globalThis, "fetch", async () => new Response("{}"));
  const url = "https://app.example/api/actions/verify-buy?serial=SN-1";
  const post = () => new NextRequest(url, { method: "POST", body: JSON.stringify({ account: "11111111111111111111111111111111" }) });
  for (const r of [actionsJson.GET(), actionsJson.OPTIONS(), verifyBuy.GET(new NextRequest(url)), verifyBuy.POST(post()), verifyBuy.OPTIONS(), confirm.POST(post()), confirm.OPTIONS()]) {
    assert.equal((await r).status, 404);
    assert.equal((await r).headers.get("access-control-allow-origin"), null);
  }
  assert.equal(asked.mock.callCount(), 0);
});

test("the layout above the wallet pages refuses them all, and every one of them sits under it", () => {
  const layout = source(join(APP, "(expert)/layout.tsx"));
  assert.match(layout, /if \(!EXPERT_PAGES\) notFound\(\);/);
  const pages = files(APP).filter((f) => f.endsWith("page.tsx")).map((f) => relative(APP, dirname(f)));
  assert.deepEqual(pages.filter((p) => !p.startsWith("(expert)")).sort(), ["", "dev", "dev/vision", "p/[serial]", "privacy", "t"]);
  assert.match(source(join(APP, "dev/page.tsx")), /if \(!DEV_SIMULATOR\) notFound\(\)/);
  assert.match(source(join(APP, "dev/vision/page.tsx")), /if \(!EXPERT_PAGES && !DEV_SIMULATOR\) notFound\(\)/);
});

test("what opens after a tap loads no wallet and no chain code (only on request, or never)", () => {
  /** The files a page pulls in with plain imports; `import()` loads later, and `import type` not at all. */
  const reach = (file: string, seen = new Set<string>()): Set<string> => {
    if (seen.has(file)) return seen;
    seen.add(file);
    for (const [, clause, from] of source(file).matchAll(/(?<=^|;[ \t]*)(?:import|export)\s+((?!type\b)[^;]*?\bfrom\s+)?"([^"]+)";/gm)) {
      if (clause && /^\{\s*(?:type\s+\w+(?:\s+as\s+\w+)?\s*,?\s*)+\}\s*from/.test(clause)) continue;
      const base = from.startsWith("@/") ? join(SRC, from.slice(2)) : from.startsWith(".") ? resolve(dirname(file), from) : null;
      if (!base) { seen.add(from); continue; }
      const hit = [base, `${base}.ts`, `${base}.tsx`, join(base, "index.ts")].find((p) => existsSync(p) && statSync(p).isFile());
      assert.ok(hit, `${relative(SRC, file)} imports ${from}`);
      reach(hit, seen);
    }
    return seen;
  };
  for (const page of ["layout.tsx", "page.tsx", "t/page.tsx", "p/[serial]/page.tsx", "not-found.tsx", "error.tsx", "global-error.tsx", "privacy/page.tsx"]) {
    const reached = [...reach(join(APP, page))];
    assert.ok(reached.length > 3, page);
    const chain = reached.filter((f) => /solana|metaplex|anchor-lang|wallet|solana-providers|lib\/flacon|lib\/chain-copy/.test(f.replace(SRC, "")));
    assert.deepEqual(chain, [], `${page} pulls in ${chain.join(", ")}`);
  }
});
