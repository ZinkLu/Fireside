import { Button } from "@fireside/ui";
import { useState, type ReactNode, type SyntheticEvent } from "react";
import { Icon } from "../../shared/ui/Icon";
import { useAuthoring } from "./context";
import { validSelection } from "./model";

/** Scope selections to this editor/article, so other pages cannot become source context. */
export function SelectionAuthoring({ worldId, entityId, children, enabled = true }: { worldId: string; entityId?: string; children: ReactNode; enabled?: boolean }) {
  const openAssistant = useAuthoring();
  const [selected, setSelected] = useState("");
  const capture = (event: SyntheticEvent<HTMLDivElement>) => {
    if (!enabled) return;
    const target = event.target;
    if (target instanceof HTMLTextAreaElement || target instanceof HTMLInputElement) {
      setSelected(validSelection(target.value.slice(target.selectionStart ?? 0, target.selectionEnd ?? 0)));
      return;
    }
    const selection = window.getSelection();
    if (selection?.anchorNode && selection.focusNode && event.currentTarget.contains(selection.anchorNode) && event.currentTarget.contains(selection.focusNode)) setSelected(validSelection(selection.toString()));
  };
  return <div className="authoring-selection-scope" onMouseUp={capture} onKeyUp={capture}>{children}{selected && enabled ? <div className="authoring-selection-action"><span>已选：{selected}</span><Button onClick={() => { openAssistant({ surface: "drawer", worldId, contextEntityId: entityId, selectedText: selected, mode: "edit", prompt: `请为“${selected}”创建一个完整的世界 Wiki 词条，结合已有设定，补充必要的背景与关联。` }); }}><Icon name="spark" size={15} />生成关联词条</Button><Button aria-label="清除选中文字" onClick={() => { setSelected(""); }}>×</Button></div> : null}</div>;
}
