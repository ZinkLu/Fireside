import { persistence, storageKeys } from "@/shared/persistence.ts";
import { createEditorPositionTracker, type DocumentEditorProps } from "@fireside/editor";
import { documentDraftKey } from "@/features/documentDrafts";

function read(key: string) {
  try { return persistence.local.getItem(key); } catch { return null; }
}

function write(key: string, value: string) {
  try { persistence.local.setItem(key, value); } catch { /* The current editing session still works without storage. */ }
}

const lastDocumentKey = (container: string) => storageKeys.lastDocument(documentDraftKey(container, ""));
export const readLastDocument = (container: string) => read(lastDocumentKey(container));
export const rememberDocument = (container: string, id: string) => { write(lastDocumentKey(container), id); };

export function trackEditorPosition(container: string, id: string): NonNullable<DocumentEditorProps["onMount"]> {
  return createEditorPositionTracker(storageKeys.position(documentDraftKey(container, id)), ".ed-main", persistence.local);
}
