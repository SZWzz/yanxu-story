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
  },
});
