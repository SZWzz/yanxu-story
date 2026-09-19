import "@app/design/globals.css";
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
