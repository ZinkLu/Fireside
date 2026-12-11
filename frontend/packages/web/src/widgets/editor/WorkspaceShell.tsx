import { WorkspaceFiles } from "./WorkspaceFiles";
import type { DocumentDirectoryEntry, RuleDocumentSchema, TreeNode } from "@fireside/api-client";
import { type FileTreeDrop } from "@fireside/editor";
import { Button, Icon, useMediaQuery, type MenuItem } from "@fireside/ui";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { AuthoringDrawerBody, useAuthoringHost, type AuthoringEditorContext } from "@/features/authoring";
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
export function WorkspaceShell({ assistantContext, children, ...files }: WorkspaceShellProps) {
  const host = useAuthoringHost();
  const [assistantOpen, setAssistantOpen] = useState(false);
  const assistantRef = useRef<HTMLElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  const narrow = useMediaQuery("(max-width: 720px)");
  const covered = assistantOpen && narrow;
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

  return (
    <div className={workspaceEditorStyles["ed-work"]} onKeyDown={event => {
      if (assistantOpen && event.key === "Escape" && !event.nativeEvent.isComposing && !event.defaultPrevented
        && event.target instanceof Node && event.currentTarget.contains(event.target)) {
        event.preventDefault();
        setAssistantOpen(false);
      }
    }}>
      <WorkspaceFiles {...files} covered={covered} />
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

    </div>
  );
}
