/**
 * For tests of the pages behind NEXT_PUBLIC_EXPERT_PAGES: import this file first. lib/config.ts reads the switch once,
 * when it is loaded, and imports run in the order they are written.
 */
process.env.NEXT_PUBLIC_EXPERT_PAGES = "true";
export {};
