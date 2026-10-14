import { selectionActionPosition } from "@fireside/domain";
import { Button } from "@fireside/ui";
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../../shared/ui/Icon";
import { useAuthoring } from "./context";
import { validSelection } from "./model";

interface SelectionAction { text: string; left: number; top: number }

/** Keep the action beside the selection endpoint, even inside scrolled panels and dialogs. */
export function SelectionAuthoring({ worldId, entityId, children, enabled = true }: { worldId: string; entityId?: string; children: ReactNode; enabled?: boolean }) {
  const openAssistant = useAuthoring();
  const scope = useRef<HTMLDivElement>(null);
  const [selected, setSelected] = useState<SelectionAction | null>(null);
  useEffect(() => {
    if (!enabled) return;
    const clear = () => { setSelected(null); };
    const dismissOutside = (event: globalThis.PointerEvent) => { if (event.target instanceof Node && !scope.current?.contains(event.target) && !(event.target instanceof Element && event.target.closest(".authoring-selection-popover"))) clear(); };
    const escape = (event: globalThis.KeyboardEvent) => { if (event.key === "Escape") clear(); };
    window.addEventListener("scroll", clear, true);
    window.addEventListener("resize", clear);
    document.addEventListener("pointerdown", dismissOutside);
    document.addEventListener("keydown", escape);
    return () => {
      window.removeEventListener("scroll", clear, true);
      window.removeEventListener("resize", clear);
      document.removeEventListener("pointerdown", dismissOutside);
      document.removeEventListener("keydown", escape);
    };
  }, [enabled]);
  const capture = (event: PointerEvent<HTMLDivElement> | KeyboardEvent<HTMLDivElement>) => {
    if (!enabled) return;
    if ("key" in event && (event.key === "Escape" || event.key === "Tab")) return;
    const target = event.target;
    if (target instanceof Element && target.closest(".authoring-selection-popover")) return;
    let text = "";
    let rect: DOMRect | undefined;
    if (target instanceof HTMLTextAreaElement || target instanceof HTMLInputElement) {
      text = validSelection(target.value.slice(target.selectionStart ?? 0, target.selectionEnd ?? 0));
      rect = target.getBoundingClientRect();
    } else {
      const selection = window.getSelection();
      if (selection?.anchorNode && selection.focusNode && event.currentTarget.contains(selection.anchorNode) && event.currentTarget.contains(selection.focusNode) && selection.rangeCount) {
        text = validSelection(selection.toString());
        const range = selection.getRangeAt(0).cloneRange();
        range.collapse(selection.focusNode === range.startContainer && selection.focusOffset === range.startOffset);
        rect = range.getBoundingClientRect();
      }
    }
    if (!text || !rect) { setSelected(null); return; }
    const x = "clientX" in event ? event.clientX : rect.right;
    const y = "clientY" in event ? event.clientY : rect.bottom;
    setSelected({ text, ...selectionActionPosition(x, y, window.innerWidth, window.innerHeight) });
  };
  return <div ref={scope} className="authoring-selection-scope" onPointerUp={capture} onKeyUp={capture}>{children}{selected && enabled ? createPortal(
    <div className="authoring-selection-popover" style={{ left: selected.left, top: selected.top }}>
      <Button title={`为“${selected.text}”创建词条`} onPointerDown={(event) => { event.preventDefault(); }} onClick={() => {
        openAssistant({ surface: "drawer", worldId, contextEntityId: entityId, selectedText: selected.text, mode: "edit", prompt: `请为“${selected.text}”创建一个完整的世界词条，结合已有设定，补充必要的背景与关联。` });
        setSelected(null);
      }}><Icon name="plus" size={16} />创建关联词条</Button>
    </div>, document.body,
  ) : null}</div>;
}
