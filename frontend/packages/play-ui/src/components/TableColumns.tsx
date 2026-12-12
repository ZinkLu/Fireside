import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Tabs, type TabsProps } from "@fireside/ui";
import { WingResizeHandle } from "./WingResizeHandle";
import { clampWingWidth, resolveTableWidths, TABLE_WING_LIMITS, type WingSide } from "./tableWings";

interface TableGridStyle extends CSSProperties {
  "--table-left"?: string;
  "--table-right"?: string;
}

interface Wing {
  width: number;
  collapsed: boolean;
  hidden?: boolean;
  onChange: (width: number) => void;
  onCommit: (width: number) => void;
  onReset: () => void;
  content: ReactNode;
}

interface TableColumnsProps {
  topBar: ReactNode;
  left: Wing;
  right: Wing;
  children: (handles: ReactNode) => ReactNode;
}

export function TableWing<K extends string>({ side, collapsed, children, ...tabs }: TabsProps<K> & { side: WingSide; collapsed: boolean }) {
  return (
    <aside
      className={`fs-col fs-col--${side === "left" ? "side" : "aside"}${collapsed ? " is-collapsed" : ""}`}
      aria-label={side === "left" ? "只读资料与场记" : "互动与记录"}
      aria-hidden={collapsed || undefined}
      inert={collapsed || undefined}
    >
      <Tabs panel {...tabs}>{children}</Tabs>
    </aside>
  );
}

export function TableColumns({ topBar, left, right, children }: TableColumnsProps) {
  const tableRef = useRef<HTMLDivElement>(null);
  const [containerWidth, setContainerWidth] = useState(0);
  const [resizing, setResizing] = useState(false);

  useEffect(() => {
    const el = tableRef.current;

    if (!el) return;
    setContainerWidth(el.clientWidth);

    const observer = new ResizeObserver((entries) => {
      const width = entries.at(0)?.contentRect.width ?? el.clientWidth;

      if (width > 0) setContainerWidth(Math.round(width));
    });

    observer.observe(el);

    return () => { observer.disconnect(); };
  }, []);

  const leftVisible = !left.hidden && !left.collapsed;
  const rightVisible = !right.hidden && !right.collapsed;

  const rendered = resolveTableWidths(
    { leftWidth: left.width, rightWidth: right.width },
    { containerWidth, leftVisible, rightVisible },
  );

  const tableStyle: TableGridStyle = {
    "--table-left": `${String(rendered.leftWidth)}px`,
    "--table-right": `${String(rendered.rightWidth)}px`,
  };

  const tableClass = [
    "fs-table fs-table--columns",
    resizing && "is-resizing",
    !left.hidden && left.collapsed && "is-left-collapsed",
    !right.hidden && right.collapsed && "is-right-collapsed",
  ].filter(Boolean).join(" ");

  function handle(side: WingSide, wing: Wing, width: number, opposite: number, label: string) {
    if (wing.hidden || wing.collapsed) return null;
    const limits = TABLE_WING_LIMITS[side];

    return (
      <WingResizeHandle
        side={side} value={width} min={limits.min}
        max={clampWingWidth(side, limits.max, containerWidth || undefined, opposite)}
        label={label} onChange={wing.onChange} onCommit={wing.onCommit} onReset={wing.onReset}
        onDraggingChange={setResizing}
      />
    );
  }

  return (
    <div className="fs-table-shell">
      {topBar}
      <div ref={tableRef} data-testid="table-columns" data-left-collapsed={left.collapsed || undefined} data-right-collapsed={right.collapsed || undefined} className={tableClass} style={tableStyle}>
        {!left.hidden && left.content}
        {children(<>{handle("left", left, rendered.leftWidth, rightVisible ? rendered.rightWidth : 0, "调整左栏宽度")}{handle("right", right, rendered.rightWidth, leftVisible ? rendered.leftWidth : 0, "调整右栏宽度")}</>)}
        {!right.hidden && right.content}
      </div>
    </div>
  );
}
