import type { Editor, JSONContent } from "@tiptap/core";
import { Selection, type EditorState } from "@tiptap/pm/state";

/** The document range an inserted block occupies. */
interface BlockInsertionRange {
  from: number;
  to: number;
}

/**
 * Where a block inserted from the toolbar or the `/` menu goes: in place of an empty top-level paragraph,
 * otherwise right below the top-level block that holds the selection. Selected text is never replaced
 * and no paragraph is split.
 */
export function blockInsertion(state: EditorState): BlockInsertionRange {
  const { $to } = state.selection;

  if ($to.depth === 0) return { from: $to.pos, to: $to.pos };
  const block = $to.node(1);

  if (block.type.name === "paragraph" && block.content.size === 0) return { from: $to.before(1), to: $to.after(1) };

  return { from: $to.after(1), to: $to.after(1) };
}

/** A three-column table with a header row; cells hold ordinary paragraphs. */
export function emptyTable(): JSONContent {
  const row = (cell: "tableHeader" | "tableCell") => ({ type: "tableRow", content: [1, 2, 3].map(() => ({ type: cell, content: [{ type: "paragraph" }] })) });

  return { type: "table", content: [row("tableHeader"), row("tableCell"), row("tableCell")] };
}

/**
 * Insert one block at `blockInsertion`, in a single undoable step. A block that would end the document gets
 * a paragraph after it, so writing can continue below. The caret goes into the block, or to the text after it.
 */
export function insertBlock(editor: Editor, block: JSONContent, caret: "inside" | "after") {
  const { from, to } = blockInsertion(editor.state);
  const content = to >= editor.state.doc.content.size ? [block, { type: "paragraph" }] : [block];
  editor.chain().insertContentAt({ from, to }, content, { updateSelection: false }).command(({ tr }) => {
    const inserted = tr.doc.nodeAt(from);

    if (!inserted) return false;
    tr.setSelection(Selection.near(tr.doc.resolve(caret === "inside" ? from + 1 : from + inserted.nodeSize), 1)).scrollIntoView();

    return true;
  }).run();

  // The new selection is already in the transaction. A deferred focus can steal the next keystroke from a caption.
  if (!editor.view.hasFocus()) editor.view.focus();
}
