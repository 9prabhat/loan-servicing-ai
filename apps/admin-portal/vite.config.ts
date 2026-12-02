import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev, /v1 is proxied to core-backend so the browser talks to one origin.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/v1": { target: process.env.CORE_URL ?? "http://localhost:8000", changeOrigin: true } } },
});
