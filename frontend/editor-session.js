function cloneSnapshot(snapshot) {
  if (typeof globalThis.structuredClone === "function") return globalThis.structuredClone(snapshot);
  return JSON.parse(JSON.stringify(snapshot));
}

export function createEditorSession({ persist, onState = () => {} }) {
  if (typeof persist !== "function") throw new TypeError("persist must be a function");

  let epoch = 0;
  let chapterId = null;
  let snapshot = null;
  let editVersion = 0;
  let savedVersion = 0;
  let saving = false;
  let error = null;
  let savePromise = null;

  function getState() {
    return { chapterId, editVersion, savedVersion, dirty: editVersion !== savedVersion, saving, error };
  }

  function emit() {
    onState(getState());
  }

  function sameContext(captured) {
    return captured.epoch === epoch && captured.chapterId === chapterId;
  }

  async function saveLoop() {
    try {
      while (chapterId && editVersion !== savedVersion) {
        const captured = {
          epoch,
          chapterId,
          version: editVersion,
          snapshot: cloneSnapshot(snapshot),
        };
        saving = true;
        emit();
        try {
          await persist(captured.snapshot);
        } catch (cause) {
          if (sameContext(captured)) {
            error = cause;
            saving = false;
            emit();
          }
          throw cause;
        }
        if (sameContext(captured)) {
          savedVersion = Math.max(savedVersion, captured.version);
          error = null;
          emit();
        }
      }
    } finally {
      saving = false;
      emit();
    }
  }

  function save() {
    if (!chapterId || !snapshot || editVersion === savedVersion) return Promise.resolve();
    if (savePromise) return savePromise;
    const pending = saveLoop();
    const wrapped = pending.finally(() => {
      if (savePromise === wrapped) savePromise = null;
    });
    savePromise = wrapped;
    return wrapped;
  }

  return {
    replaceContext(nextChapterId, nextSnapshot) {
      epoch += 1;
      chapterId = nextChapterId;
      snapshot = cloneSnapshot(nextSnapshot);
      editVersion = 0;
      savedVersion = 0;
      error = null;
      emit();
      return getState();
    },

    edit(nextSnapshot) {
      if (!chapterId) return getState();
      snapshot = cloneSnapshot(nextSnapshot);
      editVersion += 1;
      error = null;
      emit();
      return getState();
    },

    save,
    flush: save,
    getState,
  };
}
