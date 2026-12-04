import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

export interface WingResizeHandleProps {
  side: "left" | "right";
  value: number;
  min: number;
  max: number;
  label: string;
  onChange: (next: number) => void;
  onCommit: (next: number) => void;
  onReset: () => void;
  onDraggingChange?: (dragging: boolean) => void;
}

interface DragSession {
  pointerId: number;
  startX: number;
  startWidth: number;
  latestWidth: number;
}

function clamp(value: number, min: number, max: number): number {
  return Math.round(Math.min(max, Math.max(min, value)));
}

/** Accessible drag-and-keyboard seam handle for widening or compressing a sidebar wing. */
export function WingResizeHandle({
  side,
  value,
  min,
  max,
  label,
  onChange,
  onCommit,
  onReset,
  onDraggingChange,
}: WingResizeHandleProps) {
  const [dragging, setDragging] = useState(false);
  const dragRef = useRef<DragSession | null>(null);
  const onDraggingChangeRef = useRef(onDraggingChange);

  useEffect(() => {
    onDraggingChangeRef.current = onDraggingChange;
  }, [onDraggingChange]);

  useEffect(() => () => {
    if (dragRef.current) {
      dragRef.current = null;
      document.documentElement.classList.remove("fs-resizing-col");
      onDraggingChangeRef.current?.(false);
    }
  }, []);

  const finishDrag = (target: HTMLDivElement, pointerId: number) => {
    const active = dragRef.current;

    if (active?.pointerId !== pointerId) return;
    dragRef.current = null;
    setDragging(false);
    document.documentElement.classList.remove("fs-resizing-col");
    onDraggingChange?.(false);

    if (target.hasPointerCapture(pointerId)) target.releasePointerCapture(pointerId);
    onCommit(active.latestWidth);
  };

  const handlePointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);

    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startWidth: value,
      latestWidth: value,
    };

    setDragging(true);
    document.documentElement.classList.add("fs-resizing-col");
    onDraggingChange?.(true);
  };

  const handlePointerMove = (event: PointerEvent<HTMLDivElement>) => {
    const active = dragRef.current;

    if (active?.pointerId !== event.pointerId) return;
    const delta = side === "left" ? event.clientX - active.startX : active.startX - event.clientX;
    const next = clamp(active.startWidth + delta, min, max);

    if (next !== active.latestWidth) {
      active.latestWidth = next;
      onChange(next);
    }
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = event.shiftKey ? 40 : 16;

    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      const grow = side === "left" ? event.key === "ArrowRight" : event.key === "ArrowLeft";
      const next = clamp(value + (grow ? step : -step), min, max);
      onChange(next);
      onCommit(next);
    } else if (event.key === "Home") {
      event.preventDefault();
      onChange(min);
      onCommit(min);
    } else if (event.key === "End") {
      event.preventDefault();
      onChange(max);
      onCommit(max);
    } else if (event.key === "Enter") {
      event.preventDefault();
      onReset();
    }
  };

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={value}
      tabIndex={0}
      title="拖动拉伸或压缩，双击恢复默认"
      className={`fs-wing-handle fs-wing-handle--${side}${dragging ? " is-dragging" : ""}`}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={(event) => { finishDrag(event.currentTarget, event.pointerId); }}
      onPointerCancel={(event) => { finishDrag(event.currentTarget, event.pointerId); }}
      onLostPointerCapture={(event) => { finishDrag(event.currentTarget, event.pointerId); }}
      onDoubleClick={onReset}
      onKeyDown={handleKeyDown}
    />
  );
}
