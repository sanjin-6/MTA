import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

import { apiRoutes } from "./src/apiRoutes";
const apiTarget = "http://127.0.0.1:8001";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    chunkSizeWarningLimit: 1000,
  },
  server: {
    proxy: Object.fromEntries(
      apiRoutes.map((route) => [route, apiTarget]),
    ),
  },
  test: {
    include: ["src/**/*.test.ts"],
  },
});
