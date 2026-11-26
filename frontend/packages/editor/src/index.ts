// Collaborative Markdown document editor and workspace editing kit.
export {
  DocumentEditor,
  type DocumentCollaboration,
  type DocumentEditorProps,
  type DocumentMention,
  type ResolvedDocumentMention,
  type SelectionTools,
  type EntryKindOption,
} from "./components/DocumentEditor";

export { configureLoroDoc, loroToDocumentNode } from "./components/loroExtension";

export { loroToMarkdown } from "./components/loroMarkdown";

export { createEditorPositionTracker } from "./components/editorPosition";

export { FileTree, type FileTreeDrop, type FileTreeNode, type FileTreeProps } from "./components/FileTree";

export { PropertyList, PropertyRow, type PropertyListProps, type PropertyRowProps } from "./components/PropertyList";

export { QuickOpen, type QuickOpenItem, type QuickOpenProps } from "./components/QuickOpen";

export { splitHighlight, type HighlightSpan } from "./components/quickOpenHighlight";

export { detectProseMeasure, isDuplicateLeadingH1, normalizeHeadingTitle, type ProseMeasure } from "./components/readingMode";
