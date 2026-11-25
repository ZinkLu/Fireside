import { TextSelection } from "@tiptap/pm/state";
import type { DocumentEditorProps } from "./DocumentEditor";

interface Position {
  anchor: number;
  head: number;
  scrollTop: number;
}

function readStorage(key: string): string | null {
  try { return localStorage.getItem(key); } catch { return null; }
}

function writeStorage(key: string, value: string): void {
  try { localStorage.setItem(key, value); } catch { /* Editing still works without storage. */ }
}

function isStoredPosition(value: unknown): value is Position {
  if (!(value instanceof Object)) return false;

  if (!("anchor" in value) || !("head" in value) || !("scrollTop" in value)) return false;

  return Number.isSafeInteger(value.anchor) && Number.isSafeInteger(value.head) && Number.isFinite(value.scrollTop);
}

function readPosition(key: string): Position | null {
  try {
    const parsed: unknown = JSON.parse(readStorage(key) ?? "null");

    return isStoredPosition(parsed) ? parsed : null;
  } catch { return null; }
}

/** Persist and restore a DocumentEditor's selection and scroll position in localStorage. */
export function createEditorPositionTracker(storageKey: string, viewportSelector: string): NonNullable<DocumentEditorProps["onMount"]> {
  return editor => {
    const viewport = editor.view.dom.closest<HTMLElement>(viewportSelector);

    if (!viewport) return;
    const saved = readPosition(storageKey);
    let focusFrame: number | undefined;

    if (saved) {
      const { doc, tr } = editor.state;
      // A collaborator may have shortened the document or replaced a text block.
      const resolve = (offset: number) => doc.resolve(Math.max(0, Math.min(offset, doc.content.size)));
      editor.view.dispatch(tr.setSelection(TextSelection.between(resolve(saved.anchor), resolve(saved.head))));

      // EditorContent can reattach its DOM during mount and drop a synchronous focus.
      if (document.activeElement === document.body) {
        focusFrame = requestAnimationFrame(() => {
          if (document.activeElement === document.body) editor.view.focus();
        });
      }
    }

    viewport.scrollTop = saved?.scrollTop ?? 0;

    let pending: Position | undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const flush = () => {
      clearTimeout(timer);
      timer = undefined;

      if (pending) writeStorage(storageKey, JSON.stringify(pending));
      pending = undefined;
    };

    const capture = () => {
      const { anchor, head } = editor.state.selection;
      pending = { anchor, head, scrollTop: viewport.scrollTop };
      timer ??= setTimeout(flush, 150);
    };

    const leave = () => {
      // The browser can navigate before ProseMirror receives the final selectionchange.
      const selection = window.getSelection();
      const { view } = editor;
      let { anchor, head } = view.state.selection;

      if (view.hasFocus() && selection?.anchorNode && selection.focusNode
        && view.dom.contains(selection.anchorNode) && view.dom.contains(selection.focusNode)) {
        anchor = view.posAtDOM(selection.anchorNode, selection.anchorOffset);
        head = view.posAtDOM(selection.focusNode, selection.focusOffset);
      }

      pending = { anchor, head, scrollTop: viewport.scrollTop };
      flush();
    };

    editor.on("selectionUpdate", capture);
    viewport.addEventListener("scroll", capture, { passive: true });
    window.addEventListener("pagehide", leave);

    return () => {
      if (focusFrame !== undefined) cancelAnimationFrame(focusFrame);
      editor.off("selectionUpdate", capture);
      viewport.removeEventListener("scroll", capture);
      window.removeEventListener("pagehide", leave);
      flush();
    };
  };
}
