import { editorOptimizeDeps } from "@fireside/editor/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
  plugins: [react()],
  optimizeDeps: editorOptimizeDeps,
  server: {
    port: 5174,
  },
});
