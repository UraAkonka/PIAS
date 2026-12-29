import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server proxies /api/v1 to the local stand (docker compose) or individual ports.
// In production the SPA is served by NGINX which routes /api/v1/* to the services.
const API_TARGET = process.env.VITE_API_TARGET || "http://localhost:80";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": { target: API_TARGET, changeOrigin: true, secure: false },
      "/realms": { target: process.env.VITE_KEYCLOAK_TARGET || "http://localhost:8080", changeOrigin: true },
    },
  },
  build: { outDir: "dist", sourcemap: false },
});
