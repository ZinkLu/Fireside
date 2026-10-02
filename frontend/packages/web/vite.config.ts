import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // 后端 uvicorn 默认 :8000；前缀 /api/v1
      "/api": "http://127.0.0.1:8000",
    },
  },
});
