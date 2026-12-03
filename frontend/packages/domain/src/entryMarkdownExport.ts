import type { JsonObject } from "./json";

interface ExportableEntry {
  name: string;
  doc_type: string;
  aliases: string;
  summary: string;
  avatar_ref: string | null;
  body_markdown: string;
  attributes: JsonObject;
  /** Typed metadata of a system-special document type, as the API returns it. */
  meta?: { seat?: "player" | "npc" | null } | null;
}

/** YAML front matter fields; `avatar_ref` and `meta` are written only when the entry has them. */
interface EntryFrontMatter {
  name: string;
  type: string;
  summary: string;
  aliases: string[];
  attributes: JsonObject;
  avatar_ref?: string;
  meta?: { seat: string };
}

export function exportEntryMarkdown(entry: ExportableEntry): string {
  const metadata: EntryFrontMatter = {
    name: entry.name, type: entry.doc_type, summary: entry.summary,
    aliases: entry.aliases.split(/[,，、]/).map(alias => alias.trim()).filter(Boolean),
    attributes: entry.attributes,
  };

  if (entry.avatar_ref) metadata.avatar_ref = entry.avatar_ref;

  if (entry.meta?.seat) metadata.meta = { seat: entry.meta.seat };

  const frontMatter = Object.entries(metadata).map(([key, value]) => `${key}: ${JSON.stringify(value)}`).join("\n");

  return `---\n${frontMatter}\n---\n\n${entry.body_markdown}\n`;
}
