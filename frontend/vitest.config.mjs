import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL(".", import.meta.url));

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@app": resolve(root, "src") } },
  test: {
    // Testing Library 需要 DOM 环境。
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    // 一次性登记 Testing Library 的 cleanup。globals 未开时自动清理不会注册，
    // 同一个文件里的第二次 render() 会与上一次并存（详见 src/test-setup.ts）。
    setupFiles: ["src/test-setup.ts"],
    // 默认 css:false 时 vitest 的 vitest:css-disable 插件（enforce:"pre"）会把
    // 所有 .css 请求（含 ?raw）替换成空字符串，globals.test.ts 的
    // `import ... from "./globals.css?raw"` 会拿到 "" 而全部断言失败。
    // 开启 CSS 处理才能让 Vite 的 ?raw 真正返回源文件内容。
    css: true,
  },
});
