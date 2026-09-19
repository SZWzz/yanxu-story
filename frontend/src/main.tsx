import "@app/design/globals.css";
// 必须在 globals.css 之后：fonts.css 要覆盖 globals.css 里指向 --font-inter 的 --font-sans。
import "@app/design/fonts.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import TokenProbe from "@app/design/probe/TokenProbe";
import AppShell from "@app/shell/AppShell";

const container = document.getElementById("root");
if (!(container instanceof HTMLElement)) {
  throw new Error("找不到 #root 挂载点");
}

// TokenProbe 挂在根上，而不是 AppShell 里：AppShell 是计划 2 会整体重写的占位外壳，
// 探测点挂在里面就会随外壳一起被删掉，而 next-design.spec.mjs 的断言对象也就无声消失。
// 根挂载点是本应用唯一不会随外壳重写而移动的位置——挪走它之前请先改那条 spec。
createRoot(container).render(
  <StrictMode>
    <TokenProbe />
    <AppShell />
  </StrictMode>,
);
