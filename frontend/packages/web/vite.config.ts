import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // 后端 uvicorn 默认 :8000；前缀 /api/v1。ws：实时连接 /api/v1/ws 也走代理（Host 保持不变，同源校验照常通过）
      "/api": { target: "http://127.0.0.1:8000", ws: true },
    },
  },
});
