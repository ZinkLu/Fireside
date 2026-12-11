import type { AnyExtension, Editor } from "@tiptap/core";
import { Slice } from "@tiptap/pm/model";
import { TextSelection } from "@tiptap/pm/state";
import type { EditorProps } from "@tiptap/pm/view";
import Placeholder from "@tiptap/extension-placeholder";
import { EditorContent, ReactNodeViewRenderer, useEditor } from "@tiptap/react";
import { documentNode, type DocumentNode } from "@fireside/domain";
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { DocumentMarkdown, SourceBlock, documentExtensions, documentFromMarkdown, shouldParsePastedMarkdown } from "./documentMarkdown";
import { applySuggestion, suggestionAt, suggestionChoices, type DocumentMention, type SuggestionChoice, type Suggestion } from "./documentSuggestions";
import { CompactFormatBubble } from "./CompactFormatBubble";
import { DocumentFormatBar, type DocumentFormatBarHandle } from "./DocumentFormatBar";
import { DocumentSuggestionMenu } from "./DocumentSuggestionMenu";
import { duplicateDocumentTitle, refreshDocumentTitle } from "./duplicateDocumentTitle";
import { LoroCollaboration, loroToDocumentNode, type DocumentCollaboration } from "./loroExtension";
import { detectProseMeasure, isDuplicateLeadingH1, type ProseMeasure } from "./readingMode";
import { SelectionBubble, type SelectionTools } from "./SelectionBubble";
import {
  DocumentImageContext,
  insertBodyImageBlock,
  type DocumentImageTools,
} from "./documentImages";
import { SourceBlockView } from "./SourceBlockView";
import { useFieldAria } from "@fireside/ui/primitives";
import "../styles/document-editor.css";

export type { DocumentMention } from "./documentSuggestions";

export type { DocumentCollaboration } from "./loroExtension";

export type { EntryKindOption, SelectionTools } from "./SelectionBubble";

export type { DocumentImageAsset, DocumentImageTools } from "./documentImages";

const RenderedSourceBlock = SourceBlock.extend({
  addNodeView() {
    return ReactNodeViewRenderer(SourceBlockView, {
      stopEvent: ({ event }) => event.target instanceof HTMLElement && Boolean(event.target.closest("input, button")),
    });
  },
});

const SUPPORTED_DROP_IMAGE = /^image\/(png|jpeg|webp)$/i;

export type ResolvedDocumentMention = string | { id: string; label: string; target?: string };

interface ReadingPresentation {
  foldLeadingH1: boolean;
  measure: ProseMeasure;
}

/** Whether a resolved mention came back as a plain label instead of a local entity record. */
function isResolvedLabel(resolved: ResolvedDocumentMention): resolved is string {
  return typeof resolved === "string";
}

/** ARIA attributes of the editor surface, rebuilt from the current field state. */
function documentAttributes(
  label: string,
  editable: boolean,
  disabled: boolean,
  authoringField: string | undefined,
  describedBy: string | undefined,
  invalid: ReturnType<typeof useFieldAria>["aria-invalid"],
): NonNullable<EditorProps["attributes"]> {
  const attributes: NonNullable<EditorProps["attributes"]> = {
    "data-testid": "document-text", class: "fs-document-content", role: "textbox", "aria-label": label, "aria-multiline": "true",
    "aria-readonly": String(!editable), "aria-disabled": String(disabled), "data-document-editor": "",
  };

  if (authoringField) attributes["data-authoring-field"] = authoringField;

  if (describedBy) attributes["aria-describedby"] = describedBy;

  if (invalid) attributes["aria-invalid"] = "true";

  return attributes;
}

export interface DocumentEditorProps {
  /** Standalone Markdown content (omit when using native `collaboration`). */
  value?: string;
  onChange?: (value: string) => void;
  /** Native Loro CRDT binding for live collaborative documents. */
  collaboration?: DocumentCollaboration;
  /** Attach view-local behavior once the initial document and its DOM are ready. */
  onMount?: (editor: Editor) => (() => void) | undefined;
  label: string;
  /** External document title; when matched by a leading H1, the duplicate heading is folded. */
  documentTitle?: string;
  placeholder?: string;
  readOnly?: boolean;
  disabled?: boolean;
  /** Entries that `@` can link to and that links open. */
  mentions?: readonly DocumentMention[];
  resolveMention?: (id: string) => Promise<ResolvedDocumentMention | null>;
  onMentionClick?: (id: string) => void;
  /** Open a wiki link by title when the document directory is loaded on demand. */
  onDocumentLinkClick?: (title: string) => void;
  /** Compact sidebar surface: hides the sticky format bar and relies on Markdown shortcuts, `/` commands, and a floating selection bar. */
  compact?: boolean;
  onBlur?: () => void;
  selectionTools?: SelectionTools;
  imageTools?: DocumentImageTools;
  className?: string;
  "data-authoring-field"?: string;
}

/** One document surface for writing and reading, preserving the native document tree. */
export function DocumentEditor({
  value = "", onChange, collaboration, onMount, label, documentTitle, placeholder = "开始书写…", readOnly = false, disabled = false,
  compact = false, onBlur,
  mentions = [], onMentionClick, onDocumentLinkClick, resolveMention, selectionTools, imageTools, className = "", "data-authoring-field": authoringField,
}: DocumentEditorProps) {
  const id = useId();
  const aria = useFieldAria();

  const [initialDocument] = useState<DocumentNode | null>(() =>
    collaboration ? loroToDocumentNode(collaboration.doc) : documentFromMarkdown(value),
  );

  const editable = !readOnly && !disabled;
  const [suggestion, setSuggestion] = useState<Suggestion | null>(null);
  const [active, setActive] = useState(0);
  const formatBar = useRef<DocumentFormatBarHandle>(null);
  const latest = useRef({ value, onChange, onBlur, collaboration, documentTitle, mentions, onMentionClick, onDocumentLinkClick, resolveMention, imageTools });
  const latestValue = useRef(value);
  const latestDocument = useRef(JSON.stringify(initialDocument));
  const dismissed = useRef("");
  const activeRef = useRef(0);
  useEffect(() => {
    latest.current = { value, onChange, onBlur, collaboration, documentTitle, mentions, onMentionClick, onDocumentLinkClick, resolveMention, imageTools };
  }, [value, onChange, onBlur, collaboration, documentTitle, mentions, onMentionClick, onDocumentLinkClick, resolveMention, imageTools]);

  const editorInstance = useRef<Editor | null>(null);

  const updateSuggestion = useCallback((current: Editor) => {
    const next = suggestionAt(current);

    if (next && dismissed.current === `${String(next.from)}:${next.query}`) {
      setSuggestion(null);

      return;
    }

    setSuggestion(next);
    setActive(0);
    activeRef.current = 0;
  }, []);

  const choose = useCallback((editor: Editor, menu: Suggestion, choice: SuggestionChoice) => {
    setSuggestion(null);

    if (menu.kind === "command" || choice.local || !latest.current.resolveMention) {
      applySuggestion(editor, menu, choice);

      return;
    }

    const before = editor.state.doc;
    void latest.current.resolveMention(choice.id).then(resolved => {
      if (!resolved || editor.isDestroyed || before !== editor.state.doc || editor.state.selection.from !== menu.to) return;

      if (isResolvedLabel(resolved)) {
        applySuggestion(editor, menu, { ...choice, label: resolved, target: resolved });
      } else {
        applySuggestion(editor, menu, {
          ...choice,
          id: resolved.id,
          label: resolved.label,
          target: resolved.target ?? resolved.label,
          local: true,
        });
      }
    });
  }, []);

  const extensions = useMemo<AnyExtension[]>(() => {
    const base: AnyExtension[] = [
      ...documentExtensions({ history: !collaboration, sourceBlock: RenderedSourceBlock }),
      DocumentMarkdown,
      Placeholder.configure({ placeholder }),
      duplicateDocumentTitle(),
    ];

    if (collaboration) base.push(LoroCollaboration.configure(collaboration));

    return base;
  }, [collaboration, placeholder]);

  const describedBy = aria["aria-describedby"];
  const invalid = aria["aria-invalid"];

  const editorProps = useMemo<EditorProps>(() => ({
    attributes: documentAttributes(label, editable, disabled, authoringField, describedBy, invalid),
    handleKeyDown(view, event) {
      const current = editorInstance.current;

      if (event.isComposing || view.composing || event.key === "Process" || !current) return false;

      if (event.altKey && event.key === "F10" && formatBar.current) {
        formatBar.current.focus();

        return true;
      }

      const menu = suggestionAt(current);

      if (!menu || dismissed.current === `${String(menu.from)}:${menu.query}`) return false;
      const items = suggestionChoices(menu, latest.current.mentions);

      if (event.key === "Escape") {
        dismissed.current = `${String(menu.from)}:${menu.query}`;
        setSuggestion(null);

        return true;
      }

      if ((event.key === "ArrowUp" || event.key === "ArrowDown") && items.length) {
        const next = (activeRef.current + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
        activeRef.current = next;
        setActive(next);

        return true;
      }

      if ((event.key === "Enter" || event.key === "Tab") && items.length) {
        setSuggestion(null);
        choose(current, menu, items[Math.min(activeRef.current, items.length - 1)]);

        return true;
      }

      return false;
    },
    handlePaste(view, event) {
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
    },
    handleDrop(view, event, _slice, moved) {
      if (moved || !view.editable || !event.dataTransfer?.files.length) return false;
      const upload = latest.current.imageTools?.onUploadFile;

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
          const current = editorInstance.current;

          if (!uploaded || !current || current.isDestroyed || !current.isEditable) continue;
          insertBodyImageBlock(current, uploaded.assetId, uploaded.alt);
        }
      })();

      return true;
    },
    handleDOMEvents: {
      click(view, event) {
        const element = event.target instanceof Element ? event.target.closest("[data-document-target], a") : null;

        if (!element) return false;
        const documentLink = element.hasAttribute("data-document-target") || element.getAttribute("href")?.startsWith("wiki:");

        // The DOM click handler also receives keyboard activation. Never let internal
        // document links launch the browser's external protocol handler.
        if (documentLink) event.preventDefault();

        if (view.editable && !event.metaKey && !event.ctrlKey) return false;
        const boundEntityId = element.getAttribute("data-document-entity-id");

        if (boundEntityId && latest.current.onMentionClick) {
          event.preventDefault();
          latest.current.onMentionClick(boundEntityId);

          return true;
        }

        const rawTarget = element.getAttribute("data-document-target") ?? element.getAttribute("href")?.replace(/^wiki:/, "");

        if (!rawTarget) return false;
        let target = rawTarget;

        try { target = decodeURIComponent(rawTarget); } catch { /* A malformed target remains unresolved. */ }

        if (documentLink && latest.current.onDocumentLinkClick) {
          latest.current.onDocumentLinkClick(target);

          return true;
        }

        const byPath = latest.current.mentions.find((entry) => entry.target === target);

        if (byPath && latest.current.onMentionClick) {
          event.preventDefault();
          latest.current.onMentionClick(byPath.id);

          return true;
        }

        const byName = latest.current.mentions.filter((entry) => entry.label === target || entry.aliases?.includes(target));
        const local = byName.filter(entry => entry.local ?? !entry.detail);
        const mention = local.length === 1 ? local[0] : (byName.length === 1 ? byName[0] : undefined);

        if (mention && latest.current.onMentionClick) {
          event.preventDefault();
          latest.current.onMentionClick(mention.id);

          return true;
        }

        if (/^https?:\/\//i.test(target)) {
          event.preventDefault();
          window.open(target, "_blank", "noopener,noreferrer");

          return true;
        }

        return false;
      },
      compositionend() {
        // The final input transaction arrives after compositionend.
        queueMicrotask(() => {
          const current = editorInstance.current;

          if (current && !current.isDestroyed) updateSuggestion(current);
        });

        return false;
      },
    },
  }), [authoringField, describedBy, disabled, editable, invalid, label, updateSuggestion, choose]);

  const editor = useEditor({
    extensions,
    content: initialDocument,
    editable,
    immediatelyRender: false,
    shouldRerenderOnTransaction: false,
    editorProps,
    onUpdate({ editor: current }) {
      if (!latest.current.collaboration && latest.current.onChange) {
        const next = current.getMarkdown();
        latestValue.current = next;
        latestDocument.current = JSON.stringify(documentNode(current.getJSON()));
        latest.current.onChange(next);
      }

      dismissed.current = "";
      updateSuggestion(current);
    },
    onSelectionUpdate({ editor: current }) { updateSuggestion(current); },
    onFocus({ editor: current }) { updateSuggestion(current); },
    onBlur() {
      setSuggestion(null);
      latest.current.onBlur?.();
    },
  }, [collaboration?.doc]);

  useLayoutEffect(() => {
    if (editor) return onMount?.(editor);
  }, [editor, onMount]);

  useEffect(() => {
    editorInstance.current = editor;

    if (!editor) return;
    editor.setEditable(editable, false);
    editor.view.dom.setAttribute("aria-readonly", String(!editable));
    editor.view.dom.setAttribute("aria-disabled", String(disabled));
  }, [editor, editable, disabled]);
  // Standalone Markdown mode only: coalesce external prop changes without disrupting collaborative Loro docs.
  useEffect(() => {
    if (!editor || collaboration || value === latestValue.current) return;
    latestValue.current = value;
    const next = documentFromMarkdown(value);
    const serialized = JSON.stringify(next);

    if (serialized === latestDocument.current) return;

    if (serialized === JSON.stringify(documentNode(editor.getJSON()))) {
      latestDocument.current = serialized;

      return;
    }

    const frame = requestAnimationFrame(() => {
      if (editor.isDestroyed || latestValue.current !== value) return;
      latestDocument.current = serialized;

      if (serialized !== JSON.stringify(documentNode(editor.getJSON()))) editor.commands.setContent(next, { emitUpdate: false });
    });

    return () => { cancelAnimationFrame(frame); };
  }, [editor, collaboration, value]);

  useEffect(() => {
    if (!editor) return;
    const dom = editor.view.dom;
    const open = Boolean(suggestion && editable);
    const setAttribute = (name: string, val: string) => { if (dom.getAttribute(name) !== val) dom.setAttribute(name, val); };
    const removeAttribute = (name: string) => { if (dom.hasAttribute(name)) dom.removeAttribute(name); };

    setAttribute("aria-autocomplete", "list");
    setAttribute("aria-expanded", String(open));

    if (open && suggestion) {
      setAttribute("aria-controls", `${id}-menu`);

      if (suggestionChoices(suggestion, mentions).length > 0) setAttribute("aria-activedescendant", `${id}-option-${String(active)}`);
      else removeAttribute("aria-activedescendant");
    } else {
      removeAttribute("aria-controls");
      removeAttribute("aria-activedescendant");
    }
  }, [editor, suggestion, active, id, editable, mentions]);
  useEffect(() => {
    if (!suggestion) return;

    const close = (event: Event) => {
      if (event.target instanceof Element && event.target.closest(".fs-document-menu")) return;
      setSuggestion(null);
    };

    window.addEventListener("resize", close);
    window.addEventListener("scroll", close, true);

    return () => { window.removeEventListener("resize", close); window.removeEventListener("scroll", close, true); };
  }, [suggestion]);

  const [readingPresentation, setReadingPresentation] = useState<ReadingPresentation>(() => ({
    foldLeadingH1: false,
    measure: detectProseMeasure(value),
  }));

  useLayoutEffect(() => {
    const compute = (): ReadingPresentation => {
      if (!editor || editor.isDestroyed) {
        return { foldLeadingH1: false, measure: detectProseMeasure(value) };
      }

      const doc = editor.state.doc;
      const first = doc.firstChild;
      const isLeadingH1 = first?.type.name === "heading" && first.attrs.level === 1;
      const matchesTitle = isLeadingH1 ? isDuplicateLeadingH1(first.textContent, documentTitle) : false;
      const caretInFirst = Boolean(first && editor.isFocused && editor.state.selection.from <= first.nodeSize);

      return {
        foldLeadingH1: matchesTitle && (readOnly || !caretInFirst),
        measure: detectProseMeasure(doc.textContent),
      };
    };

    const sync = () => {
      const next = compute();
      setReadingPresentation((prev) =>
        prev.foldLeadingH1 === next.foldLeadingH1 && prev.measure === next.measure ? prev : next,
      );
    };

    sync();

    if (!editor) return;
    editor.on("transaction", sync);
    editor.on("focus", sync);
    editor.on("blur", sync);
    editor.on("selectionUpdate", sync);

    return () => {
      editor.off("transaction", sync);
      editor.off("focus", sync);
      editor.off("blur", sync);
      editor.off("selectionUpdate", sync);
    };
  }, [editor, documentTitle, readOnly, value]);

  const { foldLeadingH1, measure } = readingPresentation;

  useLayoutEffect(() => {
    if (!editor || editor.isDestroyed) return;
    refreshDocumentTitle(editor, foldLeadingH1);
  }, [editor, foldLeadingH1]);

  return <div
    data-measure={measure}
    data-testid="document-editor" data-folded-title={foldLeadingH1 || undefined} className={`fs-document-editor${compact ? " is-compact" : ""}${readOnly ? " is-readonly" : ""}${disabled ? " is-disabled" : ""}${foldLeadingH1 ? " has-folded-h1" : ""}${className ? ` ${className}` : ""}`}
  >
    {/* Reading and compact sidebar notes omit the sticky format bar; disabled full editors keep it locked in place. */}
    {editor && !readOnly && !compact ? <DocumentFormatBar ref={formatBar} editor={editor} disabled={disabled} onInsertImage={imageTools?.onPickImage} /> : null}
    <DocumentImageContext.Provider value={imageTools?.resolve ?? null}>
      <EditorContent editor={editor} data-testid="document-surface" className="fs-document-surface" />
    </DocumentImageContext.Provider>
    {/* Mounted for the editor's lifetime: registering the bubble's plugin later would reset a caret the author just moved. */}
    {editor && selectionTools ? <SelectionBubble editor={editor} {...selectionTools}
      keepBelow={() => formatBar.current?.bottom() ?? 0} /> : null}
    {editor && compact && editable && !selectionTools ? <CompactFormatBubble editor={editor} /> : null}
    {editor && suggestion && editable ? <DocumentSuggestionMenu id={id} suggestion={suggestion} choices={suggestionChoices(suggestion, mentions)} active={active}
      onActive={(index) => { setActive(index); activeRef.current = index; }}
      onChoose={(choice) => { choose(editor, suggestion, choice); }} /> : null}
  </div>;
}
