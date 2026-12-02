import type { EditorState } from '@codemirror/state';

const editorStates = new Map<string, EditorState>();

/** A closed document must not carry its undo stack into a later re-open. */
export function forgetEditorState(documentId: string) {
  editorStates.delete(documentId);
}

export function hasEditorState(documentId: string) {
  return editorStates.has(documentId);
}

export function getEditorState(documentId: string) {
  return editorStates.get(documentId);
}

export function rememberEditorState(documentId: string, state: EditorState) {
  editorStates.set(documentId, state);
}
