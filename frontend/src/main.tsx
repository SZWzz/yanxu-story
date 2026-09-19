import "@app/design/globals.css";
// 必须在 globals.css 之后：fonts.css 要覆盖 globals.css 里指向 --font-inter 的 --font-sans。
import "@app/design/fonts.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import TokenProbe from "@app/design/probe/TokenProbe";
import AppShell from "@app/shell/AppShell";
import { createQueryClient } from "@app/app/query-client";
import { initI18n } from "@app/i18n";

// 挂载点在模块顶层就取好并收窄成 HTMLElement：`mount` 是异步回调，顶层 `const` 的类型收窄
// 不会跨进闭包（tsc 会把 container 视回 `HTMLElement | null`）。取在顶层同时保住了原来的
// 失败语义——缺 #root 时同步抛错，而不是变成 `.then()` 里的未处理 rejection。
function requireRoot(): HTMLElement {
  const container = document.getElementById("root");
  if (!(container instanceof HTMLElement)) {
    throw new Error("找不到 #root 挂载点");
  }
  return container;
}
const root = requireRoot();

// TokenProbe 挂在根上，而不是 AppShell 里：AppShell 是计划 2 会整体重写的占位外壳，
// 探测点挂在里面就会随外壳一起被删掉，而 next-design.spec.mjs 的断言对象也就无声消失。
// 根挂载点是本应用唯一不会随外壳重写而移动的位置——挪走它之前请先改那条 spec。
function mount() {
  createRoot(root).render(
    <StrictMode>
      <QueryClientProvider client={createQueryClient()}>
        <TokenProbe />
        <AppShell />
      </QueryClientProvider>
    </StrictMode>,
  );
}

// 先取词再挂载，与旧版的同步预载等价（首屏不出现裸 key）。请求序列见 i18n/index.ts 的注释。
//
// 这里写成 `.then()` 而不是顶层 `await`：vite.app.config.mjs 没有改写 build.target，Vite 6 的
// 默认目标是 chrome87/edge88/es2020/firefox78/safari14，esbuild 在该目标下**拒绝**顶层 await
// （实测报错 "Top-level await is not available in the configured target environment"）。
// `.then()` 与顶层 await 的时序等价：render 仍严格发生在 initI18n 解决之后，因此
// 「首屏不闪裸 key」的性质不变——区别只是词表未就绪时 DOM 是空的，而不是渲染出 key 本身。
initI18n().then(mount);
