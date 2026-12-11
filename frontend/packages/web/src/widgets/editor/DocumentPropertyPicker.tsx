import workspaceEditorStyles from "./workspace-editor.module.css";
import type { DocumentMention } from "@fireside/editor";
import { Button, Dialog, SearchField } from "@fireside/ui";
import { useState } from "react";
import { documentLabel } from "@/shared/i18n/documentLabels";

export function DocumentPropertyPicker({property, mentions, resolve, onChoose, onClose}: {
  property: string; mentions: readonly DocumentMention[]; resolve: (id: string) => Promise<string | null>;
  onChoose: (name: string) => void; onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const [visible, setVisible] = useState(40);
  const [pending, setPending] = useState(false);
  const types = property === "prepared_spells" ? ["spell"] : ["item", "weapon", "armor"];

  const matches = mentions.filter(m => m.docType && types.includes(m.docType) &&
    [m.label, ...(m.aliases ?? [])].join(" ").toLowerCase().includes(query.trim().toLowerCase()));

  return <Dialog open title={`引用${documentLabel(property)}`} onClose={onClose}>
    <SearchField label="查找文档" placeholder="名称或别名" value={query} onChange={value => { setQuery(value); setVisible(40); }} />
    <div className="world-resource-list">{matches.slice(0, visible).map(m => <Button key={m.id} disabled={pending} onClick={() => {
      setPending(true);
      void resolve(m.id).then(name => { if (name) onChoose(name); }).finally(() => { setPending(false); });
    }}>{m.avatarUrl ? <img className={workspaceEditorStyles["ed-picker-avatar"]} src={m.avatarUrl} alt="" /> : null}{m.label} {m.aliases?.join(" / ")} <small>{m.detail ?? "本模组"}</small></Button>)}
    {matches.length > visible && <Button onClick={() => { setVisible(n => n + 40); }}>显示更多</Button>}
    {!matches.length && <p>没有匹配的文档。</p>}</div>
  </Dialog>;
}
