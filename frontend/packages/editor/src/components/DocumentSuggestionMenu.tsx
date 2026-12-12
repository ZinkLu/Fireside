import { useContext, useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { ThemeStyleContext } from "@fireside/ui/primitives";
import type { Suggestion, SuggestionChoice } from "./documentSuggestions";

/** The `/` insert menu and the `@` link menu; options keep focus in the document while choosing. */
export function DocumentSuggestionMenu({ id, suggestion, choices, active, onActive, onChoose }: {
  id: string;
  suggestion: Suggestion;
  choices: readonly SuggestionChoice[];
  active: number;
  onActive: (index: number) => void;
  onChoose: (choice: SuggestionChoice) => void;
}) {
  const title = suggestion.kind === "command" ? "插入内容" : "链接词条";
  const themeStyle = useContext(ThemeStyleContext);
  const activeOption = useRef<HTMLButtonElement>(null);
  useEffect(() => { activeOption.current?.scrollIntoView({ block: "nearest" }); }, [active]);

  return createPortal(
    <div className="fs-document-menu" style={{ ...themeStyle, left: suggestion.left, top: suggestion.top }} role="listbox" aria-label={title} id={`${id}-menu`}>
      <div className="fs-document-menu-caption">{title}<span>↑↓ 选择 · ↵ 确认 · Esc 关闭</span></div>
      {choices.length ? choices.map((choice, index) => <button
        type="button" role="option" aria-selected={active === index} key={choice.id}
        id={`${id}-option-${String(index)}`} ref={active === index ? activeOption : undefined}
        className="fs-document-menu-option" tabIndex={-1}
        onMouseDown={(event) => { event.preventDefault(); }}
        onMouseEnter={() => { onActive(index); }}
        onClick={() => { onChoose(choice); }}
      >{choice.avatarUrl
        ? <img data-testid="document-menu-avatar" className="fs-document-menu-avatar" src={choice.avatarUrl} alt="" />
        : <span className="fs-document-menu-icon">{choice.icon}</span>}<span><strong>{choice.label}</strong><small>{choice.detail}</small></span></button>)
        : <p className="fs-document-menu-empty">{suggestion.kind === "mention" ? "没有匹配的词条" : "没有匹配的命令"}</p>}
    </div>,
    document.body,
  );
}
