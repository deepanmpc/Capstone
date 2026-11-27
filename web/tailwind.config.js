/** @type {import('tailwindcss').Config} */
const v = (n) => `rgb(var(--${n}) / <alpha-value>)`;
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: ["class", '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        bg: v("bg"), surface: v("surface"), raised: v("raised"), line: v("line"),
        ink: v("ink"), muted: v("muted"), faint: v("faint"),
        brand: v("brand"), "brand-ink": v("brand-ink"), accent: v("accent"),
        nav: v("nav"), "nav-ink": v("nav-ink"), "nav-faint": v("nav-faint"), "nav-hover": v("nav-hover"),
        "t-ok": v("t-ok"), "t-vlm": v("t-vlm"), "t-warn": v("t-warn"), "t-info": v("t-info"), "t-bad": v("t-bad"), "t-brand": v("t-brand"),
        ok: v("ok"), vlm: v("vlm"), warn: v("warn"), info: v("info"), bad: v("bad"),
      },
      fontFamily: {
        sans: ['"Public Sans"', "system-ui", "-apple-system", "Segoe UI", "sans-serif"],
        mono: ['"IBM Plex Mono"', "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
      borderRadius: { DEFAULT: "8px", md: "12px" },
    },
  },
  plugins: [],
};
