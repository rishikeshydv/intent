import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: {
          0: "#ffffff",
          50: "#f8f8f4",
          100: "#f0efe7",
          200: "#dedbcf",
          300: "#bfb8a8",
          400: "#8c8476",
          500: "#6b6559",
          600: "#4c473d",
          700: "#2f2c26",
          800: "#191713",
          900: "#0c0b09",
        },
        acid: {
          400: "#7cff4f",
          500: "#59ff1f",
          600: "#3fe500",
        },
        cobalt: {
          500: "#2f6bff",
          600: "#2456d6",
        },
      },
      fontFamily: {
        display: ["var(--font-display)", "ui-sans-serif", "system-ui"],
        mono: ["var(--font-mono)", "ui-monospace", "SFMono-Regular"],
      },
      boxShadow: {
        soft: "0 10px 30px rgba(0,0,0,0.08)",
        edge: "0 0 0 1px rgba(0,0,0,0.10)",
      },
      keyframes: {
        fadeUp: {
          "0%": { opacity: "0", transform: "translateY(8px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        caret: {
          "0%, 49%": { opacity: "1" },
          "50%, 100%": { opacity: "0" },
        },
        shimmer: {
          "0%": { backgroundPosition: "0% 0%" },
          "100%": { backgroundPosition: "200% 0%" },
        },
      },
      animation: {
        fadeUp: "fadeUp 350ms ease-out both",
        caret: "caret 1.1s step-end infinite",
        shimmer: "shimmer 1.2s linear infinite",
      },
    },
  },
  plugins: [],
};

export default config;
