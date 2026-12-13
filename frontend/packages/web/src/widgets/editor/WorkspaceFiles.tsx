import { FileTree, QuickOpen, type FileTreeNode, type QuickOpenItem } from "@fireside/editor";
import { Button, Dialog, Icon, Menu, type MenuItem } from "@fireside/ui";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import { markdownPreview } from "@fireside/domain";
import { ancestorsOf, descendantsOf, docIconFor, folderPathOf, toFileTreeNodes, useDocumentSearch } from "@/entities/documents";
import { errorText } from "@/shared/i18n/errors";
import workspaceEditorStyles from "./workspace-editor.module.css";

import type { WorkspaceShellProps } from "./WorkspaceShell";

type FileProps = Omit<WorkspaceShellProps, "children" | "assistantContext"> & { covered: boolean };

export function WorkspaceFiles({
  containerId,
  title,
  backTo,
  backLabel,
  menuLabel,
  menuItems,
  primaryAction,
  footer,
  treeLabel,
  schema,
  tree,
  docs,
  dirtyIds,
  openDocId,
  onOpenDoc,
  onMoveNode,
  onCreateFile,
  onCreateFolder,
  onRenameNode,
  deleting,
  onDeleteNode,
  protectedDocId,
  searchOpen,
  onSearchOpenChange,
  covered,
}: FileProps) {
  const [selection, setSelection] = useState<{ path: string; id: string }>();
  const [folders, setFolders] = useState<{ path: string; expanded: ReadonlySet<string> }>(() => ({ path: "", expanded: new Set() }));
  const [filesScroll, setFilesScroll] = useState<HTMLDivElement | null>(null);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [internalPaletteOpen, setInternalPaletteOpen] = useState(false);
  const paletteOpen = searchOpen ?? internalPaletteOpen;

  const setPaletteOpen = (next: boolean) => {
    setInternalPaletteOpen(next);
    onSearchOpenChange?.(next);
  };

  const [query, setQuery] = useState("");
  const [deletingId, setDeletingId] = useState<string | null>(null);

  // Search files and document text with Ctrl+K or Ctrl+P.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
      const key = event.key.toLowerCase();

      if (key !== "k" && key !== "p") return;
      event.preventDefault();
      setInternalPaletteOpen(true);
      onSearchOpenChange?.(true);
    };

    window.addEventListener("keydown", onKey);

    return () => { window.removeEventListener("keydown", onKey); };
  }, [onSearchOpenChange]);

  const docsById = useMemo(() => new Map(docs.map((doc) => [doc.id, doc])), [docs]);
  const nodesById = useMemo(() => new Map(tree.map((node) => [node.id, node])), [tree]);
  const fileTreeNodes = useMemo(() => toFileTreeNodes(tree, docsById, schema, dirtyIds), [tree, docsById, schema, dirtyIds]);

  const protectedNodes = protectedDocId ? [protectedDocId, ...ancestorsOf(nodesById, protectedDocId)] : [];
  const ancestors = useMemo(() => openDocId ? ancestorsOf(nodesById, openDocId) : [], [nodesById, openDocId]);
  const path = JSON.stringify([openDocId, ...ancestors]);
  const effectiveSelectedId = selection?.path === path && nodesById.has(selection.id) ? selection.id : openDocId;
  const setSelectedId = (id: string) => { setSelection({ path, id }); };

  // Navigation reveals the new path. Manual toggles then take precedence on that path.
  const expanded = useMemo(() => folders.path === path ? folders.expanded : new Set([...folders.expanded, ...ancestors]), [folders, path, ancestors]);

  const setExpanded = (change: (previous: ReadonlySet<string>) => ReadonlySet<string>) => {
    setFolders(previous => ({ path, expanded: change(previous.path === path ? previous.expanded : new Set([...previous.expanded, ...ancestors])) }));
  };

  const expand = (...ids: (string | null | undefined)[]) => {
    setExpanded(previous => {
      const next = new Set(previous);

      for (const id of ids) if (id) next.add(id);

      return next;
    });
  };

  const targetFolder = (): string | null => {
    const current = effectiveSelectedId ? nodesById.get(effectiveSelectedId) : undefined;

    if (!current) return null;

    return current.kind === "folder" ? current.id : (current.parent_id ?? null);
  };

  const handleCreateFile = async (parentId: string | null = targetFolder()) => {
    expand(parentId);
    const createdId = await onCreateFile(parentId);

    if (createdId) {
      setSelectedId(createdId);
      setRenamingId(createdId);
    }
  };

  const handleCreateFolder = (parentId: string | null = targetFolder()) => {
    const folderId = onCreateFolder(parentId);
    expand(parentId, folderId);
    setSelectedId(folderId);
    setRenamingId(folderId);
  };

  const askDelete = (id: string) => {
    const kids = descendantsOf(tree, id);

    if (kids.length > 0) setDeletingId(id);
    else onDeleteNode(id, []);
  };

  const rowActions = (node: FileTreeNode): MenuItem[] => [
    ...(node.kind === "folder" ? [
      { key: "file", label: "新建文档", onSelect: () => { void handleCreateFile(node.id); } },
      { key: "folder", label: "新建文件夹", onSelect: () => { handleCreateFolder(node.id); } },
    ] : []),
    { key: "rename", label: "重命名", onSelect: () => { setRenamingId(node.id); } },
    { key: "delete", label: "删除", danger: true, disabled: protectedNodes.includes(node.id), onSelect: () => { askDelete(node.id); } },
  ];

  const term = paletteOpen ? query.trim().toLowerCase() : "";
  const [debounced, setDebounced] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => { setDebounced(term); }, 180);

    return () => { clearTimeout(timer); };
  }, [term]);
  const search = useDocumentSearch(containerId, term === debounced ? term : "");

  const quickOpenItems = useMemo<QuickOpenItem[]>(() => {
    if (!paletteOpen) return [];

    const items = docs.filter(doc => doc.name.toLowerCase().includes(term)).map(doc => ({
      id: doc.id, label: doc.name, icon: docIconFor(doc, schema), group: "文件", detail: folderPathOf(nodesById, doc.id),
    }));

    for (const hit of search.data ?? []) {
      const doc = docsById.get(hit.id);

      if (doc) items.push({ id: doc.id, label: doc.name, icon: docIconFor(doc, schema), group: "正文", detail: markdownPreview(hit.excerpt) });
    }

    return items;
  }, [paletteOpen, term, docs, docsById, nodesById, schema, search.data]);

  const deletingNode = deletingId ? nodesById.get(deletingId) : undefined;
  const deletingKids = deletingId ? descendantsOf(tree, deletingId) : [];

  const deletingTitle = deletingNode?.kind === "folder"
    ? deletingNode.name
    : (docsById.get(deletingId ?? "")?.name ?? "");

  return <>
      <aside data-testid="editor-files" className={workspaceEditorStyles["ed-files"]} inert={deleting || covered} aria-label={treeLabel}>
        <div className={workspaceEditorStyles["ed-files-head"]}>
          <div className={workspaceEditorStyles["ed-files-row"]}>
            <Link className={workspaceEditorStyles["ed-back-link"]} to={backTo} aria-label={backLabel} title={backLabel}>
              <Icon name="back" size={15} />
            </Link>
            <Menu label={menuLabel} className={workspaceEditorStyles["ed-module-menu"]} triggerClassName={workspaceEditorStyles["ed-module-trigger"]} items={[...menuItems]}>
              <span className={workspaceEditorStyles["ed-module-title"]} title={title}>{title}</span>
              <Icon name="chevron" size={14} className={workspaceEditorStyles["ed-module-chevron"]} />
            </Menu>
            {primaryAction}
          </div>
          <div className={workspaceEditorStyles["ed-files-row"]}>
            <Button variant="ghost" size="sm" className={workspaceEditorStyles["ed-search"]} onClick={() => { setPaletteOpen(true); }}>
              <Icon name="search" size={16} />
              <span>搜索</span>
              <kbd className="fs-kbd">Ctrl K</kbd>
            </Button>
            <Button variant="ghost" size="sm" icon aria-label="新建文档" title="新建文档" onClick={() => { void handleCreateFile(); }}>
              <Icon name="file-new" size={16} />
            </Button>
            <Button variant="ghost" size="sm" icon aria-label="新建文件夹" title="新建文件夹" onClick={() => { handleCreateFolder(); }}>
              <Icon name="new-folder" size={16} />
            </Button>
          </div>
        </div>

        <div className={workspaceEditorStyles["ed-files-scroll"]} ref={setFilesScroll}>
          <FileTree
            scrollParent={filesScroll}
            label={treeLabel}
            nodes={fileTreeNodes}
            selectedId={effectiveSelectedId}
            expanded={expanded}
            onSelect={(id) => {
              setSelectedId(id);

              if (nodesById.get(id)?.kind === "file") onOpenDoc(id);
            }}
            onToggle={(id) => {
              setExpanded((prev) => {
                const next = new Set(prev);

                if (next.has(id)) next.delete(id);
                else next.add(id);

                return next;
              });
            }}
            onMove={(id, to) => {
              expand(to.parentId);
              onMoveNode(id, to);
            }}
            renamingId={renamingId}
            onStartRename={setRenamingId}
            onRename={(id, nextName) => {
              setRenamingId(null);

              if (nextName?.trim()) onRenameNode(id, nextName.trim());
            }}
            actions={rowActions}
            emptyText="目录还是空的"
          />
        </div>

        {footer ? <footer className={workspaceEditorStyles["ed-files-foot"]}>{footer}</footer> : null}
      </aside>

      <QuickOpen
        open={paletteOpen}
        onClose={() => { setPaletteOpen(false); setQuery(""); }}
        label="搜索文件和正文"
        placeholder="搜索文件和正文"
        query={query}
        onQueryChange={setQuery}
        emptyText={search.error ? errorText(search.error) : term && (term !== debounced || search.isFetching) ? "正在搜索…" : "没有找到"}
        items={quickOpenItems}
        onPick={(id) => {
          setSelectedId(id);
          expand(...ancestorsOf(nodesById, id));
          onOpenDoc(id);
          setPaletteOpen(false);
          setQuery("");
        }}
      />

      <Dialog
        open={Boolean(deletingNode)}
        title={`删除「${deletingTitle}」和里面的 ${String(deletingKids.length)} 项？`}
        onClose={() => { setDeletingId(null); }}
        footer={
          <>
            <Button onClick={() => { setDeletingId(null); }}>取消</Button>
            <Button
              variant="danger"
              onClick={() => {
                if (deletingId) onDeleteNode(deletingId, deletingKids.map((item) => item.id));
                setDeletingId(null);
              }}
            >
              删除
            </Button>
          </>
        }
      >
        <p>文件夹里的所有子文件夹与文档都会一起删除。</p>
      </Dialog>
  </>;
}
