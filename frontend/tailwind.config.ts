import type { Config } from "tailwindcss";
export default { content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: { extend: { colors: { wa: { green: "#d9fdd3", head: "#008069", bg: "#efeae2" }, ink: "#0f172a" } } }, plugins: [] } satisfies Config;
