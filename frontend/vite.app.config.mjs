import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL(".", import.meta.url));

// 开发服务器把根路径重定向到新版宿主页面，
// 否则会命中遗留的 frontend/index.html（旧版冻结页面）。
const redirectRootToApp = {
  name: "storyide-redirect-root-to-app",
  configureServer(server) {
    server.middlewares.use((req, res, next) => {
      // 先去查询串再比较，否则 /?foo=1 会绕过重定向、仍然命中冻结的旧版页面。
      const pathname = (req.url ?? "").split("?")[0];
      if (pathname === "/" || pathname === "/index.html") {
        res.writeHead(302, { Location: "/app.html" });
        res.end();
        return;
      }
      next();
    });
  },
};

// 新版应用独立于 vite.config.mjs（旧版 lib 构建），二者并存至切换阶段。
export default defineConfig({
  root,
  plugins: [react(), tailwindcss(), redirectRootToApp],
  resolve: {
    alias: { "@app": resolve(root, "src") },
  },
  server: {
    port: 5174,
    strictPort: true,
    // 显式绑定 IPv4 回环。本机 node v22 下 Vite 默认只监听 [::1]，
    // 而 Playwright 的 baseURL 与 uvicorn 后端都用 127.0.0.1，不显式绑定会连不上。
    host: "127.0.0.1",
    // 把 API 转发到承载旧版的同一个 FastAPI 后端，使两版可同时运行。
    proxy: {
      "/api": {
        target: process.env.STORYIDE_API_URL || "http://127.0.0.1:4173",
        changeOrigin: true,
      },
    },
  },
  build: {
    // 必须落在 legacy 构建的 frontend/dist/ 之外，否则旧版 build 的 rm -rf 会清掉新版产物。
    outDir: resolve(root, "dist-app"),
    emptyOutDir: true,
    rollupOptions: {
      input: resolve(root, "app.html"),
    },
  },
});
