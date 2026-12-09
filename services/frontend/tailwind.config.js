/** @type {import('tailwindcss').Config} */
// slate/indigo come from CSS variables so the pro LCARS theme can swap them (see index.css).
const fromVars = (name) =>
  Object.fromEntries(
    [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950].map((s) => [s, `rgb(var(--${name}-${s}) / <alpha-value>)`])
  );

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: { slate: fromVars("slate"), indigo: fromVars("indigo") },
    },
  },
  plugins: [],
};
