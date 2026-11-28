import type { Config } from "tailwindcss";

// Tailwind v4 has automatic content detection, but it can accidentally scan build artifacts
// (like `.next-build`) and re-introduce old class names into the generated CSS.
// We explicitly scope content to `src/` to keep builds deterministic.
const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx,css}"],
};

export default config;

