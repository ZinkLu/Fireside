import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

// Separate entry points for the index, sample pages and components.
const entry = (name: string) => fileURLToPath(new URL(`./${name}.html`, import.meta.url));

export default defineConfig({
  base: "./",
  plugins: [react()],
  resolve: {
    alias: {
      "loro-crdt": "loro-crdt/browser",
    },
  },
  build: {
    license: true,
    rollupOptions: {
      input: { index: entry("index"), pages: entry("pages"), components: entry("components") },
    },
  },
  optimizeDeps: {
    include: ["lucide-react"],
    exclude: ["loro-crdt", "loro-crdt/browser"],
  },
  server: {
    port: 5174,
  },
});
