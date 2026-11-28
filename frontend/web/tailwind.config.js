/** @type {import('tailwindcss').Config} */
module.exports = {
  // Restrict scanning to source files only. This prevents Tailwind v4 auto-detection
  // from scanning build artifacts (like `.next-build`) and re-introducing old classes.
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx,css}"],
};

