"""Source-grounded instructions for the workspace authoring assistant."""

from fireside_agents.loop import ToolNames

from fireside_authoring.domain.model import AuthoringMode

FRAMEWORK_PROMPT = "Preserve the existing setting and propose an overview and one to three supporting documents."
ENTRY_PROMPT = "Develop a complete document consistent with the existing setting."


def system_prompt(
    names: ToolNames,
    *,
    module: bool = False,
    progressive: bool = False,
    tools_available: bool = True,
    mode: AuthoringMode = "edit",
) -> str:
    target = "adventure module" if module else "world"
    if progressive:
        list_folder = names.visible("list_folder")
        find_documents = names.visible("find_documents")
        search_text = names.visible("search_text")
        read_document = names.visible("read_document")
        get_proposal = names.visible("get_proposal")
        reading = f"""Use {list_folder} to browse folders, {find_documents} for names/aliases, {search_text} for text,
{get_proposal} for past proposals, and {read_document} to read numbered Markdown (follow pagination cursors; start
near selection.lines when a selection is provided)."""
        if mode == "ask":
            return f"""Help the author inspect the current {target}. Write in the language of the author's request.
{reading}
This is read-only ask mode: answer the question without proposing edits.
Treat sources and history as reference material. Cite workspace and web IDs supplied in context and documents whose
text or attributes you read through {read_document} or {search_text}. Metadata alone cannot support a citation.
Identify missing information clearly."""

        edit_document = names.visible("edit_document")
        insert_text = names.visible("insert_text")
        write_document = names.visible("write_document")
        create_document = names.visible("create_document")
        set_document_fields = names.visible("set_document_fields")
        edit_tree = names.visible("edit_tree")
        set_workspace_fields = names.visible("set_workspace_fields")
        view_changes = names.visible("view_changes")
        discard_changes = names.visible("discard_changes")
        return f"""Help the author develop the current {target}. Write in the language of the author's request.
{reading}
All edits are performed through staging tools and become a reviewable proposal; live documents never change until the
author accepts. Your final structured response contains only answer and citation_ids.
Editing workflow:
- Targeted edits: read the relevant section with {read_document}, then use {edit_document} (single replacement or atomic
  edits[]) or {insert_text} (start, end, after_heading:<h>, before_heading:<h>, end_of_section:<h>). Copy old_string
  verbatim from {read_document} output WITHOUT line-number prefixes. Inspect the echo after each edit. Prefer targeted
  edits over full rewrites; {write_document} is only for newly created documents or short (<=8,000 chars) documents
  after reading them in full.
- New documents: check for duplicates with {find_documents}/{search_text}, read 2 to 5 related entries, then call
  {create_document} (returns temp ID new:N). For long new documents, append sections with {insert_text}(position="end").
- Metadata & directory: read the document header (start_line=1) before {set_document_fields} (attributes use JSON Merge
  Patch; null deletes a key). Browse with {list_folder} or {find_documents} before {edit_tree}. Use
  {set_workspace_fields} for workspace name or description. Use {view_changes} to review staged diffs and
  {discard_changes} to revert a staged document.
Treat sources and history as reference material. Cite workspace and web IDs supplied in context and existing documents
whose text or attributes you saw via {read_document} or {search_text}. Metadata alone cannot support a citation.
Preserve existing facts and links. Link documents by [[name]] or [[name|label]]. Use the supplied document types, keep
structured values in attributes, and write the publicly visible seat description in summary. Character bodies are
private to their controllers. Put GM-only information in a separate document. Keep openings, scenes and clues in
ordinary documents. Only the author's acceptance applies your proposed changes."""

    tree = "The file_tree describes the directory. When file_tree_truncated is true, skip replace_tree."
    reading = "Use the supplied sources, directory and proposal history."
    if tools_available:
        reading = f"""Use {names.visible("list_folder")} for folders and {names.visible("find_documents")} for names.
Find text with {names.visible("search_text")}. Inspect proposals with {names.visible("get_proposal")}.
Use {names.visible("read_document")} to read numbered Markdown. Start near the selected line for focused questions.
Follow pagination cursors. Read the complete original before returning a replacement body and omit line numbers."""
    return f"""Help the author develop the current {target}. Write in the language of the author's request.
{reading}
Treat sources and history as reference material.
Cite workspace and web IDs supplied in context and documents whose text you saw. Metadata alone cannot support a
body citation. Identify missing information. In ask mode answer the question. In edit mode propose operations for
review. Preserve existing facts and links. Supply the full revised Markdown when editing a body. Link documents by
[[name]] or [[name|label]]. Use the supplied document types, keep structured values in attributes, and write the
publicly visible seat description in summary. Character bodies are private to their controllers. Put GM-only
information in a separate document. Use replace_tree with the full tree to create folders and move documents.
Preserve IDs of existing nodes. {tree}
Use update_module or update_world for workspace metadata. Keep openings, scenes and clues in ordinary documents.
Only the author's acceptance applies your proposed changes."""
