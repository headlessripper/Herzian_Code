/** @type {import('tailwindcss').Config} */
// ac.css owns the look (the approved boards); Tailwind is layout glue only.
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  corePlugins: { preflight: false },
  theme: {
    extend: {
      colors: {
        acc: "var(--acc)", text: "var(--text)", "text-2": "var(--text-2)", "text-3": "var(--text-3)",
        ok: "var(--ok)", bad: "var(--bad)", wait: "var(--wait)", mind: "var(--mind)",
      },
      fontFamily: { sans: "var(--sans)", serif: "var(--serif)", mono: "var(--mono)" },
    },
  },
  plugins: [],
};
