import { Extension, type AnyExtension, type Editor } from "@tiptap/core";
import type { Node } from "@tiptap/pm/model";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";

interface TitleState {
  fold: boolean;
  decorations: DecorationSet;
}

const key = new PluginKey<TitleState>("duplicateDocumentTitle");

export function documentTitleDecorations(doc: Node, fold: boolean): DecorationSet {
  const first = doc.firstChild;

  if (!fold || first?.type.name !== "heading" || first.attrs.level !== 1) return DecorationSet.empty;

  return DecorationSet.create(doc, [Decoration.node(0, first.nodeSize, { class: "fs-document-duplicate-title" })]);
}

export function duplicateDocumentTitle(): AnyExtension {
  return Extension.create({
    name: "duplicateDocumentTitle",
    addProseMirrorPlugins() {
      return [new Plugin<TitleState>({
        key,
        state: {
          init: () => ({ fold: false, decorations: DecorationSet.empty }),
          apply: (tr, previous) => {
            // SAFETY: Only refreshDocumentTitle writes this plugin's transaction metadata.
            const fold = tr.getMeta(key) as boolean | undefined;

            if (fold !== undefined) return { fold, decorations: documentTitleDecorations(tr.doc, fold) };

            return tr.docChanged ? { ...previous, decorations: documentTitleDecorations(tr.doc, previous.fold) } : previous;
          },
        },
        props: {
          decorations(state) { return key.getState(state)?.decorations; },
        },
      })];
    },
  });
}

export function refreshDocumentTitle(editor: Editor, fold: boolean) {
  editor.view.dispatch(editor.state.tr.setMeta(key, fold));
}
