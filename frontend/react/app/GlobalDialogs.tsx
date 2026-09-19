import { useEffect, useLayoutEffect, useState } from "react";
import type { WorkspaceSnapshot } from "./workspace-types";
import { invokeWorkspace } from "./workspace-bridge";
import { STORYIDE_EVENTS } from "../state/events";

type GlobalDialogsProps = { initialSnapshot: WorkspaceSnapshot };

export default function GlobalDialogs({ initialSnapshot }: GlobalDialogsProps) {
  const [snapshot, setSnapshot] = useState(initialSnapshot);

  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<WorkspaceSnapshot>).detail;
      if (detail) setSnapshot(detail);
    };
    window.addEventListener(STORYIDE_EVENTS.workspaceState, listener);
    return () => window.removeEventListener(STORYIDE_EVENTS.workspaceState, listener);
  }, []);

  useLayoutEffect(() => {
    if (!snapshot.confirmModalOpen) return;
    document.getElementById("legacy-confirm-modal")?.remove();
  }, [snapshot.confirmModalOpen]);

  useEffect(() => {
    if (!snapshot.confirmModalOpen) return undefined;
    const onEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        void invokeWorkspace("confirmModalCancel");
      }
    };
    window.addEventListener("keydown", onEscape);
    return () => window.removeEventListener("keydown", onEscape);
  }, [snapshot.confirmModalOpen]);

  if (!snapshot.confirmModalOpen) return null;

  return (
    <div id="react-dialogs" data-react-dialogs="true" className="fixed inset-0 flex items-center justify-center p-4" style={{ background: "rgba(0, 0, 0, 0.5)", zIndex: 1250 }} onMouseDown={(event) => { if (event.target === event.currentTarget) void invokeWorkspace("confirmModalCancel"); }}>
      <div className="rounded-lg shadow-xl p-6 max-w-lg w-full mx-auto max-h-[90vh] overflow-y-auto" style={{ background: "var(--bg-secondary)", color: "var(--text-primary)" }} role="alertdialog" aria-modal="true" aria-labelledby="confirm-modal-title" aria-describedby="confirm-modal-desc">
        <h2 id="confirm-modal-title" className="text-xl font-bold mb-3" style={{ color: "var(--text-primary)" }}>{snapshot.confirmModalTitle}</h2>
        <p id="confirm-modal-desc" className="text-sm mb-6 whitespace-pre-line leading-relaxed" style={{ color: "var(--text-secondary)" }}>{snapshot.confirmModalMessage}</p>
        <div className="flex flex-col-reverse sm:flex-row gap-2 sm:justify-end">
          <button type="button" className="w-full sm:w-auto px-4 py-2.5 rounded font-medium" style={{ background: "var(--bg-tertiary)", color: "var(--text-primary)" }} onClick={() => void invokeWorkspace("confirmModalCancel")}>{snapshot.confirmModalCancelLabel}</button>
          <button type="button" autoFocus className="w-full sm:w-auto px-4 py-2.5 rounded font-medium text-white" style={{ background: snapshot.confirmModalDanger ? "var(--error)" : "var(--accent-primary)" }} onClick={() => void invokeWorkspace("confirmModalConfirm")}>{snapshot.confirmModalConfirmLabel}</button>
        </div>
      </div>
    </div>
  );
}
