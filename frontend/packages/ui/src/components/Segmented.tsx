import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { useFieldAria } from "./fieldContext";

export interface SegmentedProps<V extends string = string> {
  value: V | "";
  options: readonly { readonly value: V; readonly label: ReactNode; readonly disabled?: boolean; readonly you?: boolean }[];
  onChange: (value: V) => void;
  "aria-label": string;
  className?: string;
  /** Control height preset. Defaults to "md". */
  size?: "md" | "lg";
  /** Split the available width equally among options. */
  block?: boolean;
}

type ArrowKey = "ArrowRight" | "ArrowDown" | "ArrowLeft" | "ArrowUp";

const STEP: Record<ArrowKey, number> = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };

function isArrowKey(key: string): key is ArrowKey {
  return key === "ArrowRight" || key === "ArrowDown" || key === "ArrowLeft" || key === "ArrowUp";
}

interface ThumbBox {
  readonly x: number;
  readonly y: number;
  readonly width: number;
  readonly height: number;
  readonly you: boolean;
}

/** Segmented radio group with a sliding indicator and an accent for the current user's option. */
export function Segmented<V extends string>({ value, options, onChange, className = "", size = "md", block = false, "aria-label": ariaLabel }: SegmentedProps<V>) {
  const group = useRef<HTMLDivElement>(null);
  const [thumb, setThumb] = useState<ThumbBox | null>(null);
  const [ready, setReady] = useState(false);
  const aria = useFieldAria();
  const enabled = options.filter((option) => !option.disabled);
  const focusable = enabled.some((option) => option.value === value) ? value : enabled.at(0)?.value;
  const activeOption = options.find((option) => option.value === value);

  useEffect(() => {
    const raf = requestAnimationFrame(() => { setReady(true); });

    return () => { cancelAnimationFrame(raf); };
  }, []);

  useLayoutEffect(() => {
    const container = group.current;

    if (!container) return;

    const measure = () => {
      const checked = container.querySelector<HTMLButtonElement>('[role="radio"][aria-checked="true"]');

      if (!checked) {
        setThumb(null);

        return;
      }

      const next: ThumbBox = {
        x: checked.offsetLeft,
        y: checked.offsetTop,
        width: checked.offsetWidth,
        height: checked.offsetHeight,
        you: Boolean(activeOption?.you),
      };

      setThumb((prev) =>
        prev?.x === next.x && prev.y === next.y && prev.width === next.width && prev.height === next.height && prev.you === next.you
          ? prev
          : next,
      );
    };

    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(container);

    return () => {
      observer.disconnect();
    };
  }, [value, options.length, block, size, activeOption?.you]);

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, current: V) => {
    const at = enabled.findIndex((option) => option.value === current);
    let next: number | undefined;

    if (event.key === "Home") next = 0;
    else if (event.key === "End") next = enabled.length - 1;
    else if (isArrowKey(event.key)) next = (at + STEP[event.key] + enabled.length) % enabled.length;
    const target = next === undefined ? undefined : enabled.at(next);

    if (!target) return;
    event.preventDefault();
    onChange(target.value);
    group.current?.querySelector<HTMLButtonElement>(`[data-value="${CSS.escape(target.value)}"]`)?.focus();
  };

  return (
    <div
      {...aria}
      ref={group}
      className={`fs-seg${size === "lg" ? " fs-seg--lg" : ""}${block ? " fs-seg--block" : ""}${thumb ? " has-thumb" : ""}${className ? ` ${className}` : ""}`}
      role="radiogroup"
      aria-label={ariaLabel}
    >
      {thumb ? (
        <span
          aria-hidden="true"
          className={`fs-seg__thumb${ready ? " is-ready" : ""}${thumb.you ? " is-you" : ""}`}
          style={{
            width: thumb.width,
            height: thumb.height,
            transform: `translate3d(${String(thumb.x)}px, ${String(thumb.y)}px, 0)`,
          }}
        />
      ) : null}
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          data-value={option.value}
          aria-checked={value === option.value}
          tabIndex={option.value === focusable ? 0 : -1}
          disabled={option.disabled}
          className={option.you ? "fs-seg__opt is-you" : "fs-seg__opt"}
          onClick={() => { onChange(option.value); }}
          onKeyDown={(event) => { onKeyDown(event, option.value); }}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
