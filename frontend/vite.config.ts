import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the UI runs on :5173 and proxies API calls to FastAPI on :8000, so the
// browser sees a single origin (same as production, where FastAPI serves the build).
const API = process.env.VITE_API_PROXY ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/v1": API,
      "/health": API,
      "/docs": API,
      "/openapi.json": API,
    },
  },
  build: { outDir: "dist", sourcemap: true },
});
