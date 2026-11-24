import type { LoroDoc } from "loro-crdt";
import { createDocumentMarkdown } from "./documentMarkdown";
import { loroToDocumentNode } from "./loroExtension";

export function loroToMarkdown(doc: LoroDoc): string {
  return createDocumentMarkdown().serialize(loroToDocumentNode(doc));
}
