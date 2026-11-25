import { defaultRangeExtractor, useVirtualizer, type Range } from "@tanstack/react-virtual";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type DragEvent, type KeyboardEvent, type ReactNode } from "react";
import { Icon, Menu, type IconName, type MenuItem } from "@fireside/ui";
import "../styles/file-tree.css";

/** Row style: the custom property indents nested rows; virtual rows also pin their top offset. */
interface TreeItemStyle extends CSSProperties {
  "--fs-tree-depth": number;
}

export interface FileTreeNode {
  id: string;
  name: string;
  kind: "folder" | "file";
  /** A null parent places the item at the root. Siblings follow array order. */
  parentId: string | null;
  /** File icon. Folder icons follow their expanded state. */
  icon?: IconName;
  /** Optional marker at the end of the row. */
  badge?: ReactNode;
}

/** Drop destination. A null folder means root and a null sibling means append. */
export interface FileTreeDrop {
  parentId: string | null;
  beforeId: string | null;
}

export interface FileTreeProps {
  label: string;
  /** Limit large trees to the rows visible in this scrolling container. */
  scrollParent?: HTMLElement | null;
  nodes: readonly FileTreeNode[];
  selectedId: string | null;
  expanded: ReadonlySet<string>;
  onSelect: (id: string) => void;
  onToggle: (id: string) => void;
  /** Provide this callback to enable dragging. */
  onMove?: (id: string, to: FileTreeDrop) => void;
  /** Item being renamed inline. */
  renamingId?: string | null;
  /** Commit the new name, or pass null on Escape or empty input. */
  onRename?: (id: string, name: string | null) => void;
  /** Start renaming with F2. */
  onStartRename?: (id: string) => void;
  /** Actions in the row's overflow menu. */
  actions?: (node: FileTreeNode) => readonly MenuItem[];
  emptyText?: ReactNode;
  className?: string;
}

interface Row {
  node: FileTreeNode;
  depth: number;
  open: boolean;
  position: number;
  siblings: number;
}

type DropPlace = { id: string; place: "before" | "after" | "into" } | { id: null; place: "into" };

function visibleRows(nodes: readonly FileTreeNode[], expanded: ReadonlySet<string>): Row[] {
  const children = new Map<string | null, FileTreeNode[]>();

  for (const node of nodes) {
    const list = children.get(node.parentId) ?? [];
    list.push(node);
    children.set(node.parentId, list);
  }

  const rows: Row[] = [];

  const walk = (parentId: string | null, depth: number) => {
    const list = children.get(parentId) ?? [];
    list.forEach((node, index) => {
      const open = node.kind === "folder" && expanded.has(node.id);
      rows.push({ node, depth, open, position: index + 1, siblings: list.length });

      if (open) walk(node.id, depth + 1);
    });
  };

  walk(null, 0);

  return rows;
}

/** File tree with full-row selection, folding, drag and drop, and inline renaming. */
export function FileTree({
  label, scrollParent, nodes, selectedId, expanded, onSelect, onToggle, onMove, renamingId = null, onRename, onStartRename, actions, emptyText, className,
}: FileTreeProps) {
  "use no memo";
  const rows = useMemo(() => visibleRows(nodes, expanded), [nodes, expanded]);
  const byId = useMemo(() => new Map(nodes.map((node) => [node.id, node])), [nodes]);
  const list = useRef<HTMLUListElement>(null);
  // Follow an external selection change even when the tree previously held keyboard focus.
  const [focus, setFocus] = useState<{ id: string; base: string | null } | null>(null);
  const [dragId, setDragId] = useState<string | null>(null);
  const [drop, setDrop] = useState<DropPlace | null>(null);
  const focusId = focus?.base === selectedId && byId.has(focus.id) ? focus.id : selectedId ?? rows.at(0)?.node.id ?? null;
  const indices = useMemo(() => new Map(rows.map((row, index) => [row.node.id, index])), [rows]);
  const selectedIndex = indices.get(selectedId ?? "");
  const virtual = scrollParent !== undefined && rows.length > 100;

  const rangeExtractor = useCallback((range: Range) => {
    const visible = new Set(defaultRangeExtractor(range));

    // Keep the tab stop, drag source and inline rename field mounted while scrolling.
    for (const id of [focusId, dragId, renamingId]) {
      const index = id ? indices.get(id) : undefined;

      if (index !== undefined) visible.add(index);
    }

    return [...visible].sort((a, b) => a - b);
  }, [indices, focusId, dragId, renamingId]);

  // Each render reads current measurements directly from the virtualizer.
  // eslint-disable-next-line react-hooks/incompatible-library
  const virtualizer = useVirtualizer({
    count: rows.length, enabled: virtual, getScrollElement: () => scrollParent ?? null,
    estimateSize: () => 30, overscan: 6, rangeExtractor,
    getItemKey: useCallback((index: number) => rows[index].node.id, [rows]),
  });

  useLayoutEffect(() => {
    if (!scrollParent || !selectedId || selectedIndex === undefined) return;

    if (virtual) virtualizer.scrollToIndex(selectedIndex, { align: "auto" });
    else list.current?.querySelector(`[data-tree-id="${CSS.escape(selectedId)}"]`)?.scrollIntoView({ block: "nearest" });
  }, [scrollParent, selectedId, selectedIndex, virtual, virtualizer]);

  const focusRow = (id: string) => {
    setFocus({ id, base: selectedId });
    const selector = `[data-tree-id="${CSS.escape(id)}"]`;
    const row = list.current?.querySelector<HTMLElement>(selector);

    if (row) row.focus();
    else if (virtual) {
      const index = indices.get(id);

      if (index === undefined) return;
      virtualizer.scrollToIndex(index, { align: "auto" });
      requestAnimationFrame(() => { list.current?.querySelector<HTMLElement>(selector)?.focus(); });
    }
  };

  const inside = (id: string, ancestorId: string) => {
    for (let current = byId.get(id); current; current = current.parentId ? byId.get(current.parentId) : undefined) {
      if (current.id === ancestorId) return true;
    }

    return false;
  };

  const activate = (node: FileTreeNode) => {
    if (node.kind === "folder") onToggle(node.id);
    onSelect(node.id);
  };

  const keyDown = (event: KeyboardEvent<HTMLUListElement>) => {
    if (renamingId !== null || event.target instanceof HTMLInputElement) return;
    const index = rows.findIndex((row) => row.node.id === focusId);
    const row = rows.at(index);

    if (!row) return;

    const step = (to: number) => {
      const next = rows.at(Math.max(0, Math.min(rows.length - 1, to)));

      if (next) focusRow(next.node.id);
    };

    switch (event.key) {
      case "ArrowDown": step(index + 1); break;
      case "ArrowUp": step(index - 1); break;
      case "Home": step(0); break;
      case "End": step(rows.length - 1); break;
      case "ArrowRight":
        if (row.node.kind !== "folder") return;

        if (row.open) step(index + 1);
        else onToggle(row.node.id);
        break;
      case "ArrowLeft":
        if (row.open) onToggle(row.node.id);
        else if (row.node.parentId) focusRow(row.node.parentId);
        break;
      case "Enter":
      case " ":
        activate(row.node);
        break;
      case "F2":
        if (!onStartRename) return;
        onStartRename(row.node.id);
        break;
      default:
        return;
    }

    event.preventDefault();
  };

  const endDrag = () => { setDragId(null); setDrop(null); };

  const dragOver = (event: DragEvent<HTMLElement>, row: Row) => {
    if (!dragId || !onMove) return;
    event.stopPropagation();

    if (inside(row.node.id, dragId)) {
      setDrop(null);

      return;
    }

    event.preventDefault();
    const box = event.currentTarget.getBoundingClientRect();
    const y = (event.clientY - box.top) / box.height;

    const place = row.node.kind === "folder"
      ? y < 0.25 ? "before" : y > 0.75 && !row.open ? "after" : "into"
      : y < 0.5 ? "before" : "after";

    if (drop?.id !== row.node.id || drop.place !== place) setDrop({ id: row.node.id, place });
  };

  const dropHere = (event: DragEvent<HTMLElement>) => {
    event.preventDefault();
    event.stopPropagation();

    if (dragId && drop && onMove) {
      if (drop.id === null) onMove(dragId, { parentId: null, beforeId: null });
      else {
        const target = byId.get(drop.id);

        if (target && drop.place === "into") onMove(dragId, { parentId: target.id, beforeId: null });
        else if (target && drop.place === "before") onMove(dragId, { parentId: target.parentId, beforeId: target.id });
        else if (target) {
          const siblings = nodes.filter((node) => node.parentId === target.parentId && node.id !== dragId);
          const next = siblings.at(siblings.findIndex((node) => node.id === target.id) + 1);
          onMove(dragId, { parentId: target.parentId, beforeId: next?.id ?? null });
        }
      }
    }

    endDrag();
  };

  return (
    <ul
      ref={list}
      role="tree"
      aria-label={label}
      className={["fs-file-tree", virtual && "fs-file-tree--virtual", className].filter(Boolean).join(" ")}
      style={virtual ? { height: virtualizer.getTotalSize() } : undefined}
      data-drop-root={drop?.id === null ? "" : undefined}
      onKeyDown={keyDown}
      onDragOver={(event) => {
        if (!dragId || !onMove) return;
        event.preventDefault();

        if (drop?.id !== null) setDrop({ id: null, place: "into" });
      }}
      onDragLeave={(event) => { if (event.target === event.currentTarget) setDrop(null); }}
      onDrop={dropHere}
    >
      {rows.length === 0 && emptyText ? <li role="none" className="fs-file-tree__empty">{emptyText}</li> : null}
      {(virtual ? virtualizer.getVirtualItems() : rows.map((_, index) => ({ index, start: 0 }))).map(({ index, start }) => {
        const row = rows[index];
        const { node } = row;
        const folder = node.kind === "folder";
        const renaming = renamingId === node.id;
        const place = drop?.id === node.id ? drop.place : null;
        const itemClass = ["fs-file-tree__item", place ? `is-drop-${place}` : "", dragId === node.id ? "is-dragging" : ""].filter(Boolean).join(" ");
        const icon: IconName = folder ? (row.open ? "folder-open" : "folder") : node.icon ?? "file";
        const items = actions && !renaming ? actions(node) : [];
        const itemStyle: TreeItemStyle = { "--fs-tree-depth": row.depth };

        if (virtual) itemStyle.top = start;

        return (
          <li key={node.id} role="none" className={itemClass} data-index={index} ref={virtual ? virtualizer.measureElement : undefined}
            style={itemStyle}>
            <div
              role="treeitem"
              data-tree-id={node.id}
              tabIndex={focusId === node.id ? 0 : -1}
              aria-level={row.depth + 1}
              aria-posinset={row.position}
              aria-setsize={row.siblings}
              aria-selected={selectedId === node.id}
              aria-expanded={folder ? row.open : undefined}
              className="fs-file-tree__row"
              draggable={Boolean(onMove) && !renaming}
              onClick={() => { setFocus({ id: node.id, base: node.id }); activate(node); }}
              onDragStart={(event) => {
                event.dataTransfer.effectAllowed = "move";
                event.dataTransfer.setData("text/plain", node.name);
                setDragId(node.id);
              }}
              onDragOver={(event) => { dragOver(event, row); }}
              onDrop={dropHere}
              onDragEnd={endDrag}
            >
              <span className="fs-file-tree__chevron" aria-hidden="true">{folder ? <Icon name="chevron" size={16} /> : null}</span>
              <Icon name={icon} size={16} className="fs-file-tree__icon" />
              {renaming && onRename
                ? <RenameField initial={node.name} onDone={(name) => { onRename(node.id, name); }} />
                : <span className="fs-file-tree__name">{node.name}</span>}
              {node.badge ? <span className="fs-file-tree__badge">{node.badge}</span> : null}
            </div>
            {items.length ? <Menu label={`${node.name}：更多操作`} className="fs-file-tree__more" items={items} /> : null}
          </li>
        );
      })}
    </ul>
  );
}

function RenameField({ initial, onDone }: { initial: string; onDone: (name: string | null) => void }) {
  const [value, setValue] = useState(initial);
  const input = useRef<HTMLInputElement>(null);
  const finished = useRef(false);
  useEffect(() => {
    input.current?.focus();
    input.current?.select();
  }, []);

  const finish = (name: string | null) => {
    if (finished.current) return;
    finished.current = true;
    onDone(name);
  };

  return (
    <input
      ref={input}
      className="fs-file-tree__rename"
      aria-label="名字"
      value={value}
      onChange={(event) => { setValue(event.target.value); }}
      onClick={(event) => { event.stopPropagation(); }}
      onKeyDown={(event) => {
        event.stopPropagation();

        if (event.nativeEvent.isComposing) return;

        if (event.key === "Enter") { event.preventDefault(); finish(value.trim() || null); }

        if (event.key === "Escape") { event.preventDefault(); finish(null); }
      }}
      onBlur={() => { finish(value.trim() || null); }}
    />
  );
}
