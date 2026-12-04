import type { Editor } from "@tiptap/core";
import { useEditorState } from "@tiptap/react";
import { useImperativeHandle, useLayoutEffect, useRef, type KeyboardEvent, type MouseEvent, type ReactNode, type Ref } from "react";
import { Button, Menu, type MenuItem } from "@fireside/ui";
import { documentCommand, type DocumentCommandId } from "./documentSuggestions";

export interface DocumentFormatBarHandle {
  /** Keyboard path from the text (Alt F10): focus the bar's current control. */
  focus: () => void;
  /** The bar's lower edge in the viewport, which floating tools should stay below. */
  bottom: () => number;
}

const LEVELS = ["一", "二", "三", "四", "五", "六"] as const;
const BLOCKS: readonly DocumentCommandId[] = ["paragraph", "heading1", "heading2", "heading3"];

/** Pressing a tool must not take focus or the selection away from the text. */
const keep = (event: MouseEvent) => { event.preventDefault(); };

function formatState(editor: Editor) {
  const level = [1, 2, 3, 4, 5, 6].find((value) => editor.isActive("heading", { level: value }));
  const can = () => editor.can();

  return {
    block:level ? `${LEVELS[level - 1]}级标题` : editor.isActive("codeBlock") ? "代码" : "正文",
    canParagraph: can().setParagraph(),
    canHeading: can().setHeading({ level: 1 }),
    bold: editor.isActive("bold"),
    canBold: can().toggleBold(),
    italic: editor.isActive("italic"),
    canItalic: can().toggleItalic(),
    bullet: editor.isActive("bulletList"),
    canBullet: can().toggleBulletList(),
    ordered: editor.isActive("orderedList"),
    canOrdered: can().toggleOrderedList(),
    quote: editor.isActive("blockquote"),
    canQuote: can().toggleBlockquote(),
    table: editor.isActive("table"),
    canTable: !editor.isActive("table") && !editor.isActive("codeBlock"),
    canAddRow: can().addRowAfter(),
    canAddColumn: can().addColumnAfter(),
    canDeleteRow: can().deleteRow(),
    canDeleteColumn: can().deleteColumn(),
  };
}

/**
 * The common formats of the text in one compact row: block style, bold and italic, lists, quotation,
 * divider and simple tables. Every action applies to the editor's current selection as one undoable step.
 */
export function DocumentFormatBar({ editor, disabled, onInsertImage, ref }: {
  editor: Editor;
  /** Every tool off; a read-only document has no bar at all. */
  disabled: boolean;
  /** Open the media picker to insert a standalone image block. */
  onInsertImage?: () => void;
  ref?: Ref<DocumentFormatBarHandle>;
}) {
  const state = useEditorState({ editor, selector: ({ editor: current }) => formatState(current) });
  const bar = useRef<HTMLDivElement>(null);
  // Roving focus: one tab stop for the whole bar, arrow keys move inside it.
  const current = useRef(0);
  const controls = () => [...(bar.current?.querySelectorAll<HTMLButtonElement>("button:not([role='menuitem'])") ?? [])];

  const settle = (items: HTMLButtonElement[]) => {
    const enabled = items.filter((item) => !item.disabled);
    const chosen = items.at(current.current);

    if ((!chosen || chosen.disabled) && enabled.length) current.current = items.indexOf(enabled[0]);
    items.forEach((item, index) => { item.tabIndex = index === current.current ? 0 : -1; });
  };

  useLayoutEffect(() => { settle(controls()); });
  useImperativeHandle(ref, () => ({
    focus: () => { const items = controls(); settle(items); items.at(current.current)?.focus(); },
    bottom: () => bar.current?.getBoundingClientRect().bottom ?? 0,
  }));

  // Becoming editable is not a transaction, so the editor's own flag would leave the bar stale: the owner decides.
  const off = disabled;
  // The keys go back to the text before the action, not a frame later: a key pressed in between would land on the bar.
  const toText = () => { if (!editor.view.hasFocus()) editor.view.focus(); };

  const act = (command: () => void) => () => {
    toText();
    command();
  };

  const run = (id: DocumentCommandId) => act(() => { documentCommand(id).run(editor); });

  const tool = (key: string, label: string, title: string, pressed: boolean | undefined, enabled: boolean, onClick: () => void, glyph: ReactNode) =>
    <Button key={key} className="fs-format-tool" aria-label={label} title={title} aria-pressed={pressed} disabled={off || !enabled} onMouseDown={keep} onClick={onClick}>{glyph}</Button>;

  const blockItems: MenuItem[] = BLOCKS.map((id) => ({
    key: id, label: documentCommand(id).label, onSelect: run(id), disabled: id === "paragraph" ? !state.canParagraph : !state.canHeading,
  }));

  const tableItems: MenuItem[] = [
    { key: "insert", label: "插入表格", onSelect: run("table"), disabled: !state.canTable },
    { key: "row-before", label: "在上方插入行", onSelect: act(() => { editor.chain().focus().addRowBefore().run(); }), disabled: !state.canAddRow },
    { key: "row-after", label: "在下方插入行", onSelect: act(() => { editor.chain().focus().addRowAfter().run(); }), disabled: !state.canAddRow },
    { key: "column-before", label: "在左侧插入列", onSelect: act(() => { editor.chain().focus().addColumnBefore().run(); }), disabled: !state.canAddColumn },
    { key: "column-after", label: "在右侧插入列", onSelect: act(() => { editor.chain().focus().addColumnAfter().run(); }), disabled: !state.canAddColumn },
    { key: "delete-row", label: "删除所在行", onSelect: act(() => { editor.chain().focus().deleteRow().run(); }), disabled: !state.canDeleteRow },
    { key: "delete-column", label: "删除所在列", onSelect: act(() => { editor.chain().focus().deleteColumn().run(); }), disabled: !state.canDeleteColumn },
    { key: "delete-table", label: "删除表格", danger: true, onSelect: act(() => { editor.chain().focus().deleteTable().run(); }), disabled: !state.table },
  ];

  const keyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.defaultPrevented || event.nativeEvent.isComposing || !(event.target instanceof Element) || event.target.closest("[role='menu']")) return;

    if (event.key === "Escape") {
      event.preventDefault();
      toText();

      return;
    }

    const items = controls();
    const enabled = items.filter((item) => !item.disabled);
    const at = enabled.findIndex((item) => item === document.activeElement);
    const moves = new Map<string, number>([["ArrowRight", at + 1], ["ArrowLeft", at - 1], ["Home", 0], ["End", enabled.length - 1]]);
    const next = moves.get(event.key);

    if (next === undefined || !enabled.length) return;
    event.preventDefault();
    const target = enabled[(next + enabled.length) % enabled.length];
    current.current = items.indexOf(target);
    settle(items);
    target.focus();
  };

  return <div ref={bar} className="fs-format-bar" role="toolbar" aria-label="正文格式" onKeyDown={keyDown}
    onFocus={(event) => {
      const focused: EventTarget = event.target;
      const items = controls();
      const index = items.findIndex((item) => item === focused);

      if (index >= 0) { current.current = index; settle(items); }
    }}>
    <Menu className="fs-format-menu" label={`段落样式：${state.block}`} items={blockItems} disabled={off}>{state.block}<span className="fs-format-chevron" aria-hidden="true" /></Menu>
    <span className="fs-format-divider" aria-hidden="true" />
    {tool("bold", "粗体", "粗体（Ctrl/⌘ B）", state.bold, state.canBold, act(() => { editor.chain().focus().toggleBold().run(); }), <strong>B</strong>)}
    {tool("italic", "斜体", "斜体（Ctrl/⌘ I）", state.italic, state.canItalic, act(() => { editor.chain().focus().toggleItalic().run(); }), <em>I</em>)}
    <span className="fs-format-divider" aria-hidden="true" />
    {tool("bullet", "无序列表", "无序列表", state.bullet, state.canBullet, run("bullet"), "≡")}
    {tool("number", "有序列表", "有序列表", state.ordered, state.canOrdered, run("number"), "1.")}
    {tool("quote", "引用", "引用", state.quote, state.canQuote, run("quote"), "❝")}
    <span className="fs-format-divider" aria-hidden="true" />
    {tool("divider", "插入分隔线", "在所在段落下方插入分隔线", undefined, true, run("divider"), "—")}
    {onInsertImage ? tool("image", "插入图片", "在所在段落下方插入图片", undefined, true, onInsertImage, "图片") : null}
    <Menu className="fs-format-menu" label="表格" items={tableItems} disabled={off}>表格<span className="fs-format-chevron" aria-hidden="true" /></Menu>
  </div>;
}
