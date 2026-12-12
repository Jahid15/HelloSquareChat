import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// not localhost: on Windows that tries IPv6 first and stalls ~2 s per request
const api = process.env.VITE_PROXY_TARGET ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": api, "/media": api, "/webhooks": api },
  },
});
