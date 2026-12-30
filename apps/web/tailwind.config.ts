import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        bg: "var(--bg)",
        surface: "var(--surface)",
        second: "var(--second)",
        ink: "var(--ink)",
        muted: "var(--muted)",
        line: "var(--line)",
        brand: { DEFAULT: "var(--brand)", hover: "var(--brand-hover)" },
        "on-brand": "var(--on-brand)",
        link: "var(--link)",
        mark: "var(--mark)",
        ok: { DEFAULT: "var(--ok)", tint: "var(--ok-tint)" },
        warn: { DEFAULT: "var(--warn)", tint: "var(--warn-tint)" },
        bad: { DEFAULT: "var(--bad)", tint: "var(--bad-tint)" },
        none: { DEFAULT: "var(--none)", tint: "var(--none-tint)" },
      },
      borderColor: { DEFAULT: "var(--edge)" },
      fontFamily: {
        sans: ["var(--font-geist)", "Geist", "system-ui", "sans-serif"],
        mono: ["ui-monospace", "SF Mono", "Menlo", "monospace"],
      },
      maxWidth: { page: "1080px" },
    },
  },
  plugins: [],
};
export default config;
