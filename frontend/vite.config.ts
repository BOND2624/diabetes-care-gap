import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Read without @types/node, which this project does not install.
const env = (globalThis as { process?: { env: Record<string, string | undefined> } }).process?.env ?? {};

export default defineConfig({
  plugins: [react()],
  server: {
    // In dev, calls to /api/v1 go to the FastAPI backend, which serves them at the same path.
    // API_PROXY_TARGET points at a backend on another port, e.g. when 8000 is already in use.
    // ws: browser calls stream audio over a WebSocket at /api/v1/browser-call/ws.
    proxy: { "/api": { target: env.API_PROXY_TARGET ?? "http://localhost:8000", ws: true } },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/test/setup.ts",
    css: false,
    testTimeout: 30000, // Integration flows click through several screens.
    coverage: { provider: "v8", include: ["src/**/*.{ts,tsx}"], exclude: ["src/test/**", "src/**/*.test.*"] },
  },
});
