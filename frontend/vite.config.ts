import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const apiRoutes = ["/health", "/rcm", "/jobs", "/audio", "/analyze", "/export", "/transcript"];

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: Object.fromEntries(
      apiRoutes.map((route) => [route, "http://127.0.0.1:8000"]),
    ),
  },
  test: {
    include: ["src/**/*.test.ts"],
  },
});
