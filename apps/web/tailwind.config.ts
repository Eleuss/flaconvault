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
        field: "var(--field)",
        sage: { DEFAULT: "var(--sage)", hover: "var(--sage-hover)" },
        link: "var(--link)",
        ok: { DEFAULT: "var(--ok)", tint: "var(--ok-tint)" },
        warn: { DEFAULT: "var(--warn)", tint: "var(--warn-tint)" },
        bad: { DEFAULT: "var(--bad)", tint: "var(--bad-tint)" },
        none: { DEFAULT: "var(--none)", tint: "var(--none-tint)" },
      },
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
