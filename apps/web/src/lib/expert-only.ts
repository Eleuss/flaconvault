import { EXPERT_PAGES } from "./config";

type Handler<A extends unknown[]> = (...args: A) => Response | Promise<Response>;
/** A route handler of the wallet market: "not found" while the expert pages are switched off, like the pages themselves. */
export const expertOnly = <A extends unknown[]>(handler: Handler<A>): Handler<A> =>
  (...args) => (EXPERT_PAGES ? handler(...args) : new Response(null, { status: 404 }));
