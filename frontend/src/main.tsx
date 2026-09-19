import "@app/design/globals.css";
// 必须在 globals.css 之后：fonts.css 要覆盖 globals.css 里指向 --font-inter 的 --font-sans。
import "@app/design/fonts.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import AppShell from "@app/shell/AppShell";

const container = document.getElementById("root");
if (!(container instanceof HTMLElement)) {
  throw new Error("找不到 #root 挂载点");
}

createRoot(container).render(
  <StrictMode>
    <AppShell />
  </StrictMode>,
);
