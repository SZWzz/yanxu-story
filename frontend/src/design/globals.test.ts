// @vitest-environment node
// 本文件是纯文件契约断言，不需要 DOM，因此显式声明 node 环境。
// 若沿用默认的 jsdom 环境，模块收集阶段（顶层）的 import.meta.url 不是 file: URL，
// fileURLToPath 会抛 "The URL must be of scheme file"，测试在断言之前就崩溃——
// 而期望的 RED 必须是 globals.css 尚不存在导致的 ENOENT。
// 断言本身未做任何改动；TokenProbe 的渲染用例仍跑 jsdom。
// beautiful-ui 基础层契约测试。
//
// globals.css 的 :root/.dark 变量块与 @theme inline 映射块必须完整保留：
// 只保留变量而删掉 @theme inline，bg-ink / shadow-overlay / rounded-window
// 这类 utility 会全部不存在，组件静默失去样式且没有任何报错。
// 在 jsdom 下 CSS 不参与计算，因此这里对源文件本身做契约断言；
// utility 是否真的生效由 Step 7 的浏览器验证负责。
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const cssPath = fileURLToPath(new URL("./globals.css", import.meta.url));

describe("beautiful-ui 基础层契约", () => {
  it("@theme inline 映射块存在", () => {
    expect(readFileSync(cssPath, "utf8")).toContain("@theme inline");
  });

  it("语义 token 定义存在", () => {
    const css = readFileSync(cssPath, "utf8");
    for (const token of ["--shadow-overlay", "--radius-window", "--font-sans"]) {
      expect(css, `缺少 ${token}`).toContain(token);
    }
  });

  it("暗色变体块存在", () => {
    expect(readFileSync(cssPath, "utf8")).toContain(".dark");
  });
});
