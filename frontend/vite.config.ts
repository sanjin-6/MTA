import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const apiRoutes = ["/health", "/rcm", "/jobs", "/audio", "/analyze", "/export", "/transcript"];
const apiTarget = "http://127.0.0.1:8001";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: Object.fromEntries(
      apiRoutes.map((route) => [route, apiTarget]),
    ),
  },
  test: {
    include: ["src/**/*.test.ts"],
  },
});
