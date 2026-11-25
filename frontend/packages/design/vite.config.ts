import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
  plugins: [react()],
  resolve: {
    alias: {
      "loro-crdt": "loro-crdt/browser",
    },
  },
  optimizeDeps: {
    exclude: ["loro-crdt", "loro-crdt/browser"],
  },
  server: {
    port: 5174,
  },
});
