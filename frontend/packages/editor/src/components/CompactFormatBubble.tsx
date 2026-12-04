import type { Editor } from "@tiptap/core";
import { useEditorState } from "@tiptap/react";
import { BubbleMenu } from "@tiptap/react/menus";
import { Button } from "@fireside/ui";

/** Compact floating format bar shown on text selection inside narrow sidebar notebooks. */
export function CompactFormatBubble({ editor }: { editor: Editor }) {
  const active = useEditorState({
    editor,
    selector: ({ editor: current }) => ({
      bold: current.isActive("bold"),
      italic: current.isActive("italic"),
      code: current.isActive("code"),
      heading: current.isActive("heading", { level: 2 }),
      bulletList: current.isActive("bulletList"),
      blockquote: current.isActive("blockquote"),
    }),
  });

  const keepFocus = (event: React.MouseEvent) => {
    event.preventDefault();
  };

  return (
    <BubbleMenu
      editor={editor}
      className="fs-selection-bubble"
      options={{ placement: "top", offset: 8, shift: { padding: 10 }, inline: true }}
      shouldShow={({ editor: current, state, from, to }) => {
        if (!current.isEditable || from === to || current.isActive("codeBlock")) return false;

        return Boolean(state.doc.textBetween(from, to, "\n").trim());
      }}
    >
      <div className="fs-selection-bubble-panel fs-compact-format-bubble" role="toolbar" aria-label="快捷格式">
        <div className="fs-selection-bubble-row">
          <Button
            className="fs-selection-tool"
            aria-label="加粗"
            title="加粗"
            aria-pressed={active.bold}
            onMouseDown={keepFocus}
            onClick={() => { editor.chain().focus().toggleBold().run(); }}
          >
            <strong>B</strong>
          </Button>
          <Button
            className="fs-selection-tool"
            aria-label="斜体"
            title="斜体"
            aria-pressed={active.italic}
            onMouseDown={keepFocus}
            onClick={() => { editor.chain().focus().toggleItalic().run(); }}
          >
            <em>I</em>
          </Button>
          <Button
            className="fs-selection-tool"
            aria-label="行内代码"
            title="行内代码"
            aria-pressed={active.code}
            onMouseDown={keepFocus}
            onClick={() => { editor.chain().focus().toggleCode().run(); }}
          >
            <code>&lt;/&gt;</code>
          </Button>
          <Button
            className="fs-selection-tool"
            aria-label="小标题"
            title="小标题"
            aria-pressed={active.heading}
            onMouseDown={keepFocus}
            onClick={() => { editor.chain().focus().toggleHeading({ level: 2 }).run(); }}
          >
            H
          </Button>
          <Button
            className="fs-selection-tool"
            aria-label="无序列表"
            title="无序列表"
            aria-pressed={active.bulletList}
            onMouseDown={keepFocus}
            onClick={() => { editor.chain().focus().toggleBulletList().run(); }}
          >
            •
          </Button>
          <Button
            className="fs-selection-tool"
            aria-label="引用"
            title="引用"
            aria-pressed={active.blockquote}
            onMouseDown={keepFocus}
            onClick={() => { editor.chain().focus().toggleBlockquote().run(); }}
          >
            “
          </Button>
        </div>
      </div>
    </BubbleMenu>
  );
}
