interface ExportableEntry {
  name: string;
  doc_type: string;
  aliases: string;
  summary: string;
  avatar_ref: string | null;
  body_markdown: string;
  attributes: Record<string, unknown>;
}

export function exportEntryMarkdown(entry: ExportableEntry): string {
  const metadata = {
    name: entry.name, type: entry.doc_type, summary: entry.summary,
    aliases: entry.aliases.split(/[,，、]/).map(alias => alias.trim()).filter(Boolean),
    attributes: entry.attributes, ...(entry.avatar_ref ? {avatar_ref: entry.avatar_ref} : {}),
  };

  const frontMatter = Object.entries(metadata).map(([key, value]) => `${key}: ${JSON.stringify(value)}`).join("\n");

  return `---\n${frontMatter}\n---\n\n${entry.body_markdown}\n`;
}
