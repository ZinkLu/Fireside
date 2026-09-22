import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // 后端 uvicorn 默认 :8000
      "/api": "http://localhost:8000",
      "/health": "http://localhost:8000",
    },
  },
});
