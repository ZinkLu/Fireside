import type { DocumentEditorProps } from "@fireside/ui";
import { TextSelection } from "@tiptap/pm/state";
import { wikiDraftKey } from "../../shared/drafts";

function read(key: string) {
  try { return localStorage.getItem(key); } catch { return null; }
}

function write(key: string, value: string) {
  try { localStorage.setItem(key, value); } catch { /* The current editing session still works without storage. */ }
}

const lastDocumentKey = (container: string) => `fireside.workspace.last.${wikiDraftKey(container, "")}`;
export const readLastDocument = (container: string) => read(lastDocumentKey(container));
export const rememberDocument = (container: string, id: string) => { write(lastDocumentKey(container), id); };

interface Position { anchor: number; head: number; scrollTop: number }

function readPosition(key: string): Position | null {
  try {
    const saved = JSON.parse(read(key) ?? "null") as Position | null;
    return saved && Number.isSafeInteger(saved.anchor) && Number.isSafeInteger(saved.head) && Number.isFinite(saved.scrollTop)
      ? saved : null;
  } catch { return null; }
}

export function trackEditorPosition(container: string, id: string): NonNullable<DocumentEditorProps["onMount"]> {
  const key = `fireside.workspace.position.${wikiDraftKey(container, id)}`;
  return editor => {
    const viewport = editor.view.dom.closest<HTMLElement>(".ed-main");
    if (!viewport) return;
    const saved = readPosition(key);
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
      if (pending) write(key, JSON.stringify(pending));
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
