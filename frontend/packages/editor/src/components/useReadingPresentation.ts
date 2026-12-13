import type { Editor } from "@tiptap/core";
import { useLayoutEffect, useState } from "react";
import { refreshDocumentTitle } from "./duplicateDocumentTitle";
import { detectProseMeasure, isDuplicateLeadingH1, type ProseMeasure } from "./readingMode";

interface ReadingPresentation {
  foldLeadingH1: boolean;
  measure: ProseMeasure;
}

export function useReadingPresentation(editor: Editor | null, value: string, documentTitle: string | undefined, readOnly: boolean) {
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

  return { foldLeadingH1, measure };
}
