// beautiful-ui 基础层契约测试。
//
// globals.css 的 :root/.dark 变量块与 @theme inline 映射块必须完整保留：
// 只保留变量而删掉 @theme inline，bg-ink / shadow-overlay / rounded-window
// 这类 utility 会全部不存在，组件静默失去样式且没有任何报错。
// 用 Vite 的 ?raw 读取源文件，避免引入 node:fs 与对应的 @types/node。
// utility 是否真的生效由 browser-tests/next-design.spec.mjs 负责。
import { describe, expect, it } from "vitest";
import globalsCss from "./globals.css?raw";

describe("beautiful-ui 基础层契约", () => {
  it("@theme inline 映射块存在", () => {
    expect(globalsCss).toContain("@theme inline");
  });

  it("语义 token 定义存在", () => {
    for (const token of ["--shadow-overlay", "--radius-window", "--font-sans"]) {
      expect(globalsCss, `缺少 ${token}`).toContain(token);
    }
  });

  it("暗色变体块存在", () => {
    expect(globalsCss).toContain(".dark");
  });
});
