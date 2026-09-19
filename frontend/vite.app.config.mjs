import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL(".", import.meta.url));

// 新版应用独立于 vite.config.mjs（旧版 lib 构建），二者并存至切换阶段。
export default defineConfig({
  root,
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@app": resolve(root, "src") },
  },
  server: {
    port: 5174,
    strictPort: true,
    // 把 API 转发到承载旧版的同一个 FastAPI 后端，使两版可同时运行。
    proxy: {
      "/api": {
        target: process.env.STORYIDE_API_URL || "http://127.0.0.1:4173",
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: resolve(root, "dist/app"),
    emptyOutDir: true,
    rollupOptions: {
      input: resolve(root, "app.html"),
    },
  },
});
