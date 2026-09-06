let activeReturnFocus = null;

function workspaceDialog() {
  return document.querySelector("#director-workspace");
}

export function openDirectorWorkspace({ returnFocus = document.activeElement } = {}) {
  const dialog = workspaceDialog();
  if (!dialog) return false;
  activeReturnFocus = returnFocus;
  if (!dialog.open) dialog.showModal();
  dialog.querySelector("#btn-close-director")?.focus();
  return true;
}

export function closeDirectorWorkspace() {
  const dialog = workspaceDialog();
  if (!dialog) return false;
  if (dialog.open) dialog.close();
  if (activeReturnFocus && document.contains(activeReturnFocus)) activeReturnFocus.focus();
  activeReturnFocus = null;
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
    if (event.key === "Tab" || event.key === "Escape") event.stopPropagation();
  });
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) closeDirectorWorkspace();
  });
}
