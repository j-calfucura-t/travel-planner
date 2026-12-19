/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Dev server only (npm run dev): proxy /api to the API so cookies and SSE stay same-origin,
// as nginx does in compose. API_URL overrides the target.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: process.env.API_URL ?? "http://localhost:8000" } },
  },
  test: {
    environment: "jsdom",
    globals: true,
    restoreMocks: true,
  },
});
