import type { DocumentDirectoryEntry, RuleDocumentSchema, TreeNode } from "@fireside/api-client";
import { FileTree, QuickOpen, type FileTreeDrop, type FileTreeNode, type QuickOpenItem } from "@fireside/editor";
import { Button, Dialog, Icon, Menu, useMediaQuery, type MenuItem } from "@fireside/ui";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { markdownPreview } from "@fireside/domain";
import { AuthoringDrawerBody, useAuthoringHost, type AuthoringEditorContext } from "@/features/authoring";
import { ancestorsOf, descendantsOf, docIconFor, folderPathOf, toFileTreeNodes, useDocumentSearch } from "@/entities/documents";
import { errorText } from "@/shared/i18n/errors";
import workspaceEditorStyles from "./workspace-editor.module.css";

export interface WorkspaceShellProps {
  containerId: string;
  /** Sidebar title */
  title: string;
  /** Back link */
  backTo: string;
  backLabel: string;
  /** Title menu actions */
  menuLabel: string;
  menuItems: readonly MenuItem[];
  /** Primary toolbar action */
  primaryAction?: ReactNode;
  /** Sidebar status text */
  footer?: ReactNode;
  treeLabel: string;
  schema: RuleDocumentSchema;
  tree: readonly TreeNode[];
  docs: readonly DocumentDirectoryEntry[];
  dirtyIds?: ReadonlySet<string>;
  openDocId: string | null;
  onOpenDoc: (id: string) => void;
  onMoveNode: (id: string, to: FileTreeDrop) => void;
  onCreateFile: (parentId: string | null) => Promise<string | null> | string | null;
  onCreateFolder: (parentId: string | null) => string;
  onRenameNode: (id: string, name: string) => void;
  deleting: boolean;
  protectedDocId?: string;
  onDeleteNode: (id: string, descendantIds: readonly string[]) => void;
  assistantContext?: AuthoringEditorContext;
  /** Optional controlled quick-open search state (allows cover page actions to trigger search). */
  searchOpen?: boolean;
  onSearchOpenChange?: (open: boolean) => void;
  /** Document open in the editor */
  children: ReactNode;
}

/** Shared document workspace with file tree, editor and floating assistant overlay. */
export function WorkspaceShell({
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
  assistantContext,
  searchOpen,
  onSearchOpenChange,
  children,
}: WorkspaceShellProps) {
  const host = useAuthoringHost();
  const [assistantOpen, setAssistantOpen] = useState(false);
  const assistantRef = useRef<HTMLElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  const narrow = useMediaQuery("(max-width: 720px)");
  const covered = assistantOpen && narrow;
  const [selectedId, setSelectedId] = useState<string | null>(openDocId);
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set());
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

  // Register the workspace as an assistant host for the toolbar and keyboard shortcut.
  useEffect(() => host.registerHost({
    onOpen: () => {
      if (!assistantRef.current && document.activeElement instanceof HTMLElement) returnFocus.current = document.activeElement;
      setAssistantOpen(true);
    },
    onClose: () => { setAssistantOpen(false); },
  }), [host]);

  // Update the toolbar and shortcut before focus returns from the closing overlay.
  useLayoutEffect(() => {
    host.setHostState({ drawerOpen: assistantOpen, assistantVisible: assistantOpen });
  }, [host, assistantOpen]);

  useEffect(() => {
    host.setEditorContext(assistantContext ?? null);
  }, [host, assistantContext]);

  useEffect(() => () => {
    host.setEditorContext(null);
  }, [host]);

  useEffect(() => {
    if (!assistantOpen) {
      const previous = returnFocus.current;
      returnFocus.current = null;

      if (document.activeElement === document.body && previous?.isConnected) previous.focus({ preventScroll: true });

      return;
    }

    const panel = assistantRef.current;

    if (panel && !panel.contains(document.activeElement)) {
      panel.querySelector<HTMLTextAreaElement>("textarea")?.focus({ preventScroll: true });
    }
  }, [assistantOpen, covered]);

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
  const effectiveSelectedId = selectedId && nodesById.has(selectedId) ? selectedId : openDocId;

  const expand = (...ids: (string | null | undefined)[]) => {
    setExpanded((prev) => {
      const next = new Set(prev);

      for (const id of ids) if (id) next.add(id);

      return next;
    });
  };

  // Reveal changes from any entry point, including a restored URL, a wiki link or a moved file.
  const ancestors = openDocId ? ancestorsOf(nodesById, openDocId) : [];
  const path = JSON.stringify([openDocId, ...ancestors]);
  const [revealedPath, setRevealedPath] = useState("");

  if (path !== revealedPath) {
    setRevealedPath(path);
    setSelectedId(openDocId);

    if (ancestors.length) expand(...ancestors);
  }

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

  return (
    <div className={workspaceEditorStyles["ed-work"]} onKeyDown={event => {
      if (assistantOpen && event.key === "Escape" && !event.nativeEvent.isComposing && !event.defaultPrevented
        && event.target instanceof Node && event.currentTarget.contains(event.target)) {
        event.preventDefault();
        setAssistantOpen(false);
      }
    }}>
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

      <main data-testid="workspace-main" className="ed-main" inert={covered} aria-label="文档">
        {children}
      </main>

      {assistantOpen ? (
        <aside
          ref={assistantRef}
          className={workspaceEditorStyles["ed-assistant"]}
          aria-label="创作助手"
          onFocus={event => {
            const previous = event.relatedTarget;

            if (previous instanceof HTMLElement && !event.currentTarget.contains(previous)) returnFocus.current = previous;
          }}
        >
          <div className={workspaceEditorStyles["ed-assistant-head"]}>
            <h2>创作助手</h2>
            <Button variant="ghost" size="sm" icon aria-label="收起创作助手" onClick={() => { setAssistantOpen(false); }}>
              <Icon name="close" size={16} />
            </Button>
          </div>
          <div className={workspaceEditorStyles["ed-assistant-body"]}>
            <AuthoringDrawerBody />
          </div>
        </aside>
      ) : null}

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
    </div>
  );
}
