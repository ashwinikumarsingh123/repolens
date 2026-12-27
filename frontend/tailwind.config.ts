import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{js,ts,jsx,tsx,mdx}", "./components/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        ink: "#071018",
        panel: "#0d1822",
        line: "#1b2b38",
        cyan: { 300: "#5eead4" },
      },
      boxShadow: {
        glow: "0 0 40px rgba(45, 212, 191, 0.10)",
      },
    },
  },
  plugins: [],
};

export default config;
