import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "loro-crdt": "loro-crdt/browser",
    },
  },
  optimizeDeps: {
    exclude: ["loro-crdt", "loro-crdt/browser"],
  },
  build: { license: true },
  server: {
    proxy: {
      // Proxy the API and its WebSocket endpoint to the local server on port 8000.
      "/api": { target: "http://127.0.0.1:8000", ws: true },
    },
  },
});
