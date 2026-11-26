import type { Editor } from "@tiptap/core";
import { useEditorState } from "@tiptap/react";
import { BubbleMenu } from "@tiptap/react/menus";
import { useEffect, useState } from "react";
import { Button, TextInput } from "@fireside/ui";

export interface EntryKindOption { value: string; label: string }

export interface SelectionTools {
  entryKinds?: readonly EntryKindOption[];
  onCreateEntry?: (name: string, kind: string) => Promise<{ id: string; label: string }>;
  onAskSelection?: (text: string) => void;
}

interface EntryDraft {
  from: number;
  to: number;
  name: string;
  kind: string;
  busy: boolean;
  error?: string;
}

export function SelectionBubble({ editor, entryKinds = [], onCreateEntry, onAskSelection, keepBelow }: SelectionTools & {
  editor: Editor;
  keepBelow: () => number;
}) {
  const selected = useEditorState({ editor, selector: ({ editor: current }) => {
    const { from, to } = current.state.selection;

    return current.state.doc.textBetween(from, to, "\n").trim();
  } });

  const [draft, setDraft] = useState<EntryDraft | null>(null);
  const canCreate = Boolean(editor.isEditable && onCreateEntry && entryKinds.length && selected && selected.length <= 40 && !/[\n[\]{}]/.test(selected));
  useEffect(() => {
    const moved = () => { setDraft(null); };

    editor.on("selectionUpdate", moved);

    return () => { editor.off("selectionUpdate", moved); };
  }, [editor]);

  const close = () => { setDraft(null); editor.commands.focus(); };

  const submit = async () => {
    if (!draft?.name.trim() || draft.busy || !onCreateEntry) return;
    setDraft({ ...draft, busy: true, error: undefined });

    try {
      const entry = await onCreateEntry(draft.name.trim(), draft.kind);

      if (editor.isDestroyed) return;
      const { from, to } = editor.state.selection;

      if (from === draft.from && to === draft.to && editor.state.doc.textBetween(from, to, "\n").trim() === selected) {
        editor.chain().focus().insertContentAt({from, to}, {type: "wikiReference", attrs: {target: entry.label}, content: [{type: "text", text: selected}]}).run();
      }

      setDraft(null);
    } catch (error) {
      setDraft({ ...draft, busy: false, error: error instanceof Error ? error.message : "没有建立词条，请重试。" });
    }
  };

  return <BubbleMenu editor={editor} className="fs-selection-bubble"
    options={{ placement: "top", offset: 10, shift: { padding: 12 }, inline: true, flip: () => {
      const y = keepBelow() + 4;

      return { crossAxis: false, boundary: { x: 0, y, width: window.innerWidth, height: Math.max(0, window.innerHeight - y) } };
    } }}
    shouldShow={({ editor: current, state, from, to }) => {
      if (current.isActive("codeBlock") || current.isActive("code")) return false;
      const text = state.doc.textBetween(from, to, "\n").trim();

      if (!text) return false;

      if (onAskSelection !== undefined) return true;

      return Boolean(current.isEditable && onCreateEntry && entryKinds.length && text.length <= 40 && !/[\n[\]{}]/.test(text));
    }}>
    <div className="fs-selection-bubble-panel" role="toolbar" aria-label="选区操作"
      onKeyDown={event => { if (event.key === "Escape") { event.preventDefault(); close(); } }}>
      {draft ? <form className="fs-selection-entry" onSubmit={event => { event.preventDefault(); void submit(); }}>
        <p className="fs-selection-bubble-title">新建词条并链接</p>
        <TextInput aria-label="新词条名字" value={draft.name} disabled={draft.busy} onChange={name => { setDraft({ ...draft, name, error: undefined }); }} />
        <div className="fs-selection-bubble-row" role="radiogroup" aria-label="文档类型">
          {entryKinds.map(kind => <Button key={kind.value} className="fs-selection-tool" role="radio" aria-checked={draft.kind === kind.value} disabled={draft.busy}
            onClick={() => { setDraft({ ...draft, kind: kind.value }); }}>{kind.label}</Button>)}
        </div>
        {draft.error ? <p className="fs-selection-bubble-error" role="alert">{draft.error}</p> : null}
        <div className="fs-selection-bubble-actions">
          <Button type="submit" variant="primary" loading={draft.busy} disabled={!draft.name.trim()}>建立并链接</Button>
          <Button disabled={draft.busy} onClick={close}>取消</Button>
        </div>
      </form> : <div className="fs-selection-bubble-row">
        {canCreate ? <Button className="fs-selection-tool" onMouseDown={event => { event.preventDefault(); }} onClick={() => {
          const { from, to } = editor.state.selection;
          setDraft({ from, to, name: selected, kind: entryKinds[0].value, busy: false });
        }}>新建词条并链接</Button> : null}
        {onAskSelection ? <Button className="fs-selection-tool" onMouseDown={event => { event.preventDefault(); }}
          onClick={() => { onAskSelection(selected); }}>问助手</Button> : null}
      </div>}
    </div>
  </BubbleMenu>;
}
