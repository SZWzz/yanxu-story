let activeReturnFocus = null;

function workspaceDialog() {
  return document.querySelector("#director-workspace");
}

export function openDirectorWorkspace({ returnFocus = document.activeElement } = {}) {
  const dialog = workspaceDialog();
  if (!dialog) return false;
  activeReturnFocus = returnFocus;
  dialog.classList.remove("hidden");
  dialog.setAttribute("open", "");
  dialog.querySelector("#btn-close-director")?.focus({ preventScroll: true });
  window.dispatchEvent(new CustomEvent("storyos:director-open"));
  return true;
}

export function closeDirectorWorkspace() {
  const dialog = workspaceDialog();
  if (!dialog) return false;
  dialog.classList.add("hidden");
  dialog.removeAttribute("open");
  if (activeReturnFocus && document.contains(activeReturnFocus)) activeReturnFocus.focus({ preventScroll: true });
  activeReturnFocus = null;
  window.dispatchEvent(new CustomEvent("storyos:director-close"));
  return true;
}

export function bindDirectorWorkspace() {
  const dialog = workspaceDialog();
  if (!dialog) return;
  dialog.querySelector("#btn-close-director")?.addEventListener("click", closeDirectorWorkspace);
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    closeDirectorWorkspace();
  });
  dialog.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      closeDirectorWorkspace();
    }
  });
}
