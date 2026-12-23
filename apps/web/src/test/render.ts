/** Helpers for tests that draw a page the way the server does and read what a visitor would read. */
import type { TestContext } from "node:test";
import { isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";

const ENTITIES: Record<string, string> = { "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": "\"", "&#x27;": "'" };
const plain = (html: string) => html.replace(/&(?:amp|lt|gt|quot|#x27);/g, (e) => ENTITIES[e]);

/** A drawn page: its text in reading order and its links by their words. */
export function draw(node: ReactNode): { text: string; links: Record<string, string>; html: string } {
  const html = renderToStaticMarkup(node);
  const links: Record<string, string> = {};
  for (const [, href, inner] of html.matchAll(/<a\b[^>]*?href="([^"]*)"[^>]*>(.*?)<\/a>/g)) links[words(inner)] = plain(href);
  return { text: words(html), links, html };
}
const words = (html: string) => plain(html.replace(/<(?:svg|noscript)\b.*?<\/(?:svg|noscript)>/g, "").replace(/<[^>]+>/g, " ")).replace(/\s+/g, " ").replace(/ ([.,;:])/g, "$1").trim();

export const asElement = (node: unknown): ReactElement<Record<string, unknown>> => {
  if (!isValidElement(node)) throw new Error("the page returns a React element");
  return node as ReactElement<Record<string, unknown>>;
};

/** Stands in for the verifier: answers by path (a missing path is a 404, null an outage) and records what was asked. */
export function verifier(t: TestContext, answers: Record<string, unknown>): string[] {
  const asked: string[] = [];
  t.mock.method(globalThis, "fetch", async (input: string | URL | Request) => {
    const path = new URL(String(input instanceof Request ? input.url : input)).pathname;
    asked.push(path);
    if (!(path in answers)) return new Response(JSON.stringify({ detail: "Not Found" }), { status: 404 });
    return answers[path] === null ? new Response("down", { status: 503 }) : new Response(JSON.stringify(answers[path]), { status: 200, headers: { "content-type": "application/json" } });
  });
  t.mock.method(console, "error", () => {});
  return asked;
}
