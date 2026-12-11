import { createEditorPositionTracker, type DocumentEditorProps } from "@fireside/editor";
import { documentDraftKey } from "../../shared/drafts";

function read(key: string) {
  try { return localStorage.getItem(key); } catch { return null; }
}

function write(key: string, value: string) {
  try { localStorage.setItem(key, value); } catch { /* The current editing session still works without storage. */ }
}

const lastDocumentKey = (container: string) => `fireside.workspace.last.${documentDraftKey(container, "")}`;
export const readLastDocument = (container: string) => read(lastDocumentKey(container));
export const rememberDocument = (container: string, id: string) => { write(lastDocumentKey(container), id); };

export function trackEditorPosition(container: string, id: string): NonNullable<DocumentEditorProps["onMount"]> {
  return createEditorPositionTracker(`fireside.workspace.position.${documentDraftKey(container, id)}`, ".ed-main");
}
