import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";

export default defineConfig({
  plugins: [react()],
  define: {
    "process.env.NODE_ENV": JSON.stringify("production"),
  },
  build: {
    outDir: resolve(process.cwd(), ".agent-build"),
    emptyOutDir: true,
    lib: {
      entry: resolve(process.cwd(), "react/main.tsx"),
      name: "StoryIDEAgentReact",
      formats: ["iife"],
      fileName: () => "agent-react.js",
    },
    rollupOptions: {
      output: {
        inlineDynamicImports: true,
      },
    },
    minify: true,
    sourcemap: false,
  },
});
