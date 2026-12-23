import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import nextConfig, { contentSecurityPolicy, securityHeaders, workspaceRoot } from "../next.config.mjs";

const env = { NODE_ENV: "production", NEXT_PUBLIC_VERIFY_URL: "https://verify.flaconvault.com", NEXT_PUBLIC_SOLANA_RPC: "https://rpc.example.org/key-path" } as NodeJS.ProcessEnv;
/** One directive of the report-only policy. */
const directive = (e: NodeJS.ProcessEnv) => (name: string) => contentSecurityPolicy(e).split("; ").find((d) => d.startsWith(`${name} `)) ?? "";
const header = (k: string) => securityHeaders(env).find((h) => h.key === k)?.value;

test("enforced headers (A7)", async () => {
  assert.equal(header("X-Frame-Options"), "DENY");
  assert.equal(header("Content-Security-Policy"), "frame-ancestors 'none'");
  assert.equal(header("X-Content-Type-Options"), "nosniff");
  assert.equal(header("Referrer-Policy"), "strict-origin-when-cross-origin");
  assert.match(header("Permissions-Policy") ?? "", /camera=\(self\)/);
  assert.equal(nextConfig.poweredByHeader, false);
  const rules = await nextConfig.headers!();
  assert.equal(rules[0].source, "/:path*");
});

test("report-only CSP: the seal check and the pass need this site, the verifier and the RPC of the comparison, nothing else", () => {
  const dir = directive(env);
  assert.equal(dir("connect-src"), "connect-src 'self' https://verify.flaconvault.com https://rpc.example.org wss://rpc.example.org");
  assert.equal(dir("script-src"), "script-src 'self' 'unsafe-inline'");
  assert.equal(dir("img-src"), "img-src 'self' data:");
  assert.equal(dir("frame-src"), "frame-src 'self'");
  assert.equal(dir("worker-src"), "worker-src 'self'");
  // `next dev` evaluates its modules; the simulator's calibration page runs the card reader
  assert.match(directive({ ...env, NODE_ENV: "development" })("script-src"), /'unsafe-eval'/);
  assert.match(directive({ ...env, NEXT_PUBLIC_DEV_SIMULATOR: "true" })("script-src"), /'wasm-unsafe-eval'/);
  for (const v of ["", "1", "TRUE", "false"]) assert.doesNotMatch(contentSecurityPolicy({ ...env, NEXT_PUBLIC_EXPERT_PAGES: v }), /walletconnect|irys|unsafe-eval/, v);
});

test("report-only CSP with the expert pages on lists what wallets, the archive and the card reader load", () => {
  const on = { ...env, NEXT_PUBLIC_EXPERT_PAGES: "true" };
  const csp = contentSecurityPolicy(on), dir = directive(on);
  assert.match(dir("connect-src"), /https:\/\/verify\.flaconvault\.com/);
  assert.match(dir("connect-src"), /https:\/\/rpc\.example\.org(\s|$)/, "the RPC origin, never its path (may carry an API key)");
  assert.match(dir("connect-src"), /wss:\/\/rpc\.example\.org/);
  assert.match(dir("connect-src"), /wss:\/\/\*\.walletconnect\.(com|org)/);
  assert.match(dir("img-src"), /https:\/\/gateway\.irys\.xyz/);
  assert.match(dir("script-src"), /'wasm-unsafe-eval'/);
  assert.match(dir("worker-src"), /'self'/);
  assert.equal(dir("frame-ancestors"), "frame-ancestors 'none'");
  assert.equal(dir("object-src"), "object-src 'none'");
  assert.doesNotMatch(csp, /fonts\.googleapis\.com/, "no Google Fonts");
  assert.match(dir("connect-src"), /ws:\/\/localhost:\*/, "Mobile Wallet Adapter's local websocket");
  assert.doesNotMatch(csp, /http:\/\/localhost/, "production policy allows no local http origin");
});

test("output file tracing starts at the npm workspace root, never at an outer checkout (Next 15 root inference)", () => {
  const root = nextConfig.outputFileTracingRoot ?? "";
  assert.equal(root, workspaceRoot);
  assert.equal(root, path.resolve(__dirname, "../../.."), "two levels above apps/web");
  const pkg = JSON.parse(readFileSync(path.join(root, "package.json"), "utf8")) as { workspaces?: string[] };
  assert.ok(pkg.workspaces?.includes("apps/web"), "the root package.json lists apps/web as a workspace");
  assert.ok(existsSync(path.join(root, "package-lock.json")), "the lockfile npm ci installs from");
});
