import type { Editor } from "@tiptap/core";
import { formatBodyImageBlock } from "@fireside/domain/bodyImages";
import { createContext } from "react";
import { insertBlock } from "./documentFormat";

export interface DocumentImageAsset {
  /** Primary medium image URL (1024px WebP). */
  src: string;
  /** Responsive srcset (thumb 256w / medium 1024w). */
  srcSet?: string;
  width: number;
  height: number;
}

export interface DocumentImageTools {
  /** Resolve a body image asset ID to renderable image data, or null/undefined if unavailable. */
  resolve: (assetId: string) => DocumentImageAsset | null | undefined;
  /** Open a media library picker to insert an image block. */
  onPickImage?: () => void;
  /** Upload a dropped image file directly and return its asset ID and default alt text. */
  onUploadFile?: (file: File) => Promise<{ assetId: string; alt: string } | null>;
}

export type DocumentImageResolver = (assetId: string) => DocumentImageAsset | null | undefined;

export const DocumentImageContext = createContext<DocumentImageResolver | null>(null);

/** Insert a standalone `![alt](asset:<id>)` sourceBlock after the current block in one undoable step. */
export function insertBodyImageBlock(editor: Editor, assetId: string, alt: string): void {
  insertBlock(
    editor,
    { type: "sourceBlock", attrs: { markdown: formatBodyImageBlock(alt, assetId) } },
    "after",
  );
}
