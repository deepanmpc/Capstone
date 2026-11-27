import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// run.sh sets these; defaults match a plain `npm run dev`.
const api = `http://127.0.0.1:${process.env.LPR_API_PORT || "8000"}`;

export default defineConfig({
  plugins: [react()],
  server: {
    port: Number(process.env.LPR_WEB_PORT || 5173),
    strictPort: true,
    proxy: {
      "/api": { target: api, ws: true, changeOrigin: true },
      "/metrics": api,
    },
  },
  build: { chunkSizeWarningLimit: 1200 },
});
