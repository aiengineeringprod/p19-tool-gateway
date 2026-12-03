import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const apiTarget = process.env.P19_API_URL || "http://127.0.0.1:8219";
const proxy = Object.fromEntries(
  ["/api", "/health", "/openapi.json", "/docs", "/metrics", "/redoc"].map((path) => [path, apiTarget]),
);

export default defineConfig({
  plugins: [react()],
  server: { port: 5219, proxy },
  preview: { port: 5219, proxy },
});
