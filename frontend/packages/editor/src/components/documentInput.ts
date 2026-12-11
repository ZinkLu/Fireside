import type { Editor } from "@tiptap/core";
import { Slice } from "@tiptap/pm/model";
import { TextSelection } from "@tiptap/pm/state";
import type { EditorView } from "@tiptap/pm/view";
import { documentFromMarkdown, shouldParsePastedMarkdown } from "./documentMarkdown";
import { type DocumentMention } from "./documentSuggestions";
import {
  insertBodyImageBlock, type DocumentImageTools,
} from "./documentImages";
import type { DocumentEditorProps } from "./DocumentEditor";

const SUPPORTED_DROP_IMAGE = /^image\/(png|jpeg|webp)$/i;

type InputOptions = Pick<DocumentEditorProps, "onMentionClick" | "onDocumentLinkClick" | "imageTools"> & {
  mentions: readonly DocumentMention[];
};

export function pasteDocument(view: EditorView, event: ClipboardEvent) {
  if (!view.editable || !event.clipboardData) return false;
  const { $from } = view.state.selection;

  if ($from.parent.type.name === "codeBlock" || $from.marks().some((mark) => mark.type.name === "code")) return false;
  const html = event.clipboardData.getData("text/html");

  if (html && /<(h[1-6]|strong|b|em|i|ul|ol|li|table|blockquote|pre|code|a)\b/i.test(html)) return false;
  const text = event.clipboardData.getData("text/plain");

  if (!shouldParsePastedMarkdown(text)) return false;

  try {
    const parsed = documentFromMarkdown(text);
    const docNode = view.state.schema.nodeFromJSON(parsed);

    const slice = docNode.childCount === 1 && docNode.firstChild?.type.name === "paragraph"
      ? new Slice(docNode.firstChild.content, 0, 0)
      : new Slice(docNode.content, 0, 0);

    view.dispatch(view.state.tr.replaceSelection(slice).scrollIntoView());

    return true;
  } catch {
    return false;
  }
}

export function dropImages(view: EditorView, event: DragEvent, moved: boolean, upload: DocumentImageTools["onUploadFile"], getEditor: () => Editor | null) {
  if (moved || !view.editable || !event.dataTransfer?.files.length) return false;

  if (!upload) return false;
  const files = [...event.dataTransfer.files].filter((file) => SUPPORTED_DROP_IMAGE.test(file.type));

  if (!files.length) return false;
  event.preventDefault();
  const coords = view.posAtCoords({ left: event.clientX, top: event.clientY });

  if (coords) {
    const clamped = Math.min(Math.max(0, coords.pos), view.state.doc.content.size);
    view.dispatch(view.state.tr.setSelection(TextSelection.near(view.state.doc.resolve(clamped))));
  }

  void (async () => {
    for (const file of files) {
      const uploaded = await upload(file);
      const current = getEditor();

      if (!uploaded || !current || current.isDestroyed || !current.isEditable) continue;
      insertBodyImageBlock(current, uploaded.assetId, uploaded.alt);
    }
  })();

  return true;
}

export function openDocumentLink(view: EditorView, event: MouseEvent, options: InputOptions) {
  const element = event.target instanceof Element ? event.target.closest("[data-document-target], a") : null;

  if (!element) return false;
  const documentLink = element.hasAttribute("data-document-target") || element.getAttribute("href")?.startsWith("wiki:");

  // The DOM click handler also receives keyboard activation. Never let internal
  // document links launch the browser's external protocol handler.
  if (documentLink) event.preventDefault();

  if (view.editable && !event.metaKey && !event.ctrlKey) return false;
  const boundEntityId = element.getAttribute("data-document-entity-id");

  if (boundEntityId && options.onMentionClick) {
    event.preventDefault();
    options.onMentionClick(boundEntityId);

    return true;
  }

  const rawTarget = element.getAttribute("data-document-target") ?? element.getAttribute("href")?.replace(/^wiki:/, "");

  if (!rawTarget) return false;
  let target = rawTarget;

  try { target = decodeURIComponent(rawTarget); } catch { /* A malformed target remains unresolved. */ }

  if (documentLink && options.onDocumentLinkClick) {
    options.onDocumentLinkClick(target);

    return true;
  }

  const byPath = options.mentions.find((entry) => entry.target === target);

  if (byPath && options.onMentionClick) {
    event.preventDefault();
    options.onMentionClick(byPath.id);

    return true;
  }

  const byName = options.mentions.filter((entry) => entry.label === target || entry.aliases?.includes(target));
  const local = byName.filter(entry => entry.local ?? !entry.detail);
  const mention = local.length === 1 ? local[0] : (byName.length === 1 ? byName[0] : undefined);

  if (mention && options.onMentionClick) {
    event.preventDefault();
    options.onMentionClick(mention.id);

    return true;
  }

  if (/^https?:\/\//i.test(target)) {
    event.preventDefault();
    window.open(target, "_blank", "noopener,noreferrer");

    return true;
  }

  return false;
}
