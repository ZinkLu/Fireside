import { MOCK_MODULES, MOCK_NEXT_BEATS, MOCK_TABLE_FEEDS, type MockTableEntry } from "@fireside/mock";
import type { ModuleThemeSpec } from "@fireside/theme";
import { Action, Button, Drawer, Icon, Narration, Speech, Tabs, TextArea, ThemeScope, useMediaQuery } from "@fireside/ui";
import { useState } from "react";
import "./table-preview.css";

export interface TablePageProps {
  moduleId: string;
  seatName: string;
  theme: ModuleThemeSpec;
  onSelectThemePreset: (presetId: string) => void;
  onSelectCustomColor: (hex: string) => void;
  onExit: () => void;
  onOpenSystem?: () => void;
}

const panels = [{key:"card",label:"人物文档"},{key:"knowledge",label:"我所知"},{key:"note",label:"自由笔记本"},{key:"whisper",label:"私信"},{key:"ooc",label:"场外讨论"}] as const;
type Panel = typeof panels[number]["key"];
export function TablePage({moduleId,seatName,theme,onExit}: TablePageProps) {
  const mod = MOCK_MODULES.find(item => item.id === moduleId) ?? MOCK_MODULES[0];
  const me = mod.cast.find(member => member.name === seatName) ?? mod.cast[0];
  const doc = mod.fileTree.find(file => file.id === me.id);
  const [events, setEvents] = useState<readonly MockTableEntry[]>(MOCK_TABLE_FEEDS[mod.id]);
  const [beat, setBeat] = useState(0);
  const [draft, setDraft] = useState("");
  const [note, setNote] = useState("");
  const [message, setMessage] = useState("");
  const [tab, setTab] = useState<Panel>("card");
  const [open, setOpen] = useState(false);
  const compact = useMediaQuery("(max-width: 900px)");
  const visible = events.filter(e => e.visibility.kind !== "seats" || e.visibility.seat_ids.includes(me.id));
  const post = (text: string, kind: "speech" | "ooc" | "whisper") => {
    if (!text.trim()) return;
    setEvents(current => [...current, {id:crypto.randomUUID(), kind, text, author_seat_id:me.id,
      visibility:kind === "speech" ? {kind:"scene", group:"main", seat_ids:[]} : kind === "ooc"
        ? {kind:"ooc", group:null, seat_ids:[]} : {kind:"seats", group:null, seat_ids:[me.id]}}]);
  };
  const aside = <Tabs panel value={tab} onChange={setTab} items={[...panels]}>
    {tab === "card" ? <article><h3>{me.name}</h3><p>{doc?.summary}</p><p>{doc?.body_markdown}</p></article>
      : tab === "note" ? <TextArea aria-label="笔记正文" value={note} onChange={setNote} rows={10} />
      : tab === "knowledge" ? <p>尚无已知线索。</p>
      : <section>{visible.filter(entry => entry.kind === tab).map(entry => <p key={entry.id}><b>{me.name}</b> {entry.text}</p>)}
        <TextArea rows={3} aria-label={tab === "ooc" ? "场外消息" : "私信内容"} value={message} onChange={setMessage} />
        <Button disabled={!message.trim()} onClick={() => { post(message,tab); setMessage(""); }}>发送</Button></section>}
  </Tabs>;
  return <ThemeScope theme={theme} className="preview-table">
    <header><Button aria-label="返回" icon onClick={onExit}><Icon name="back" /></Button><h1>{mod.title}</h1>
      {compact && <Button onClick={() => { setOpen(true); }}>本局资料</Button>}</header>
    <main><section className="preview-table-story" aria-label="这一局的记录">{visible.filter(entry => entry.visibility.kind === "scene").map(entry => {
      if (entry.kind === "scene") return <h2 key={entry.id}>{entry.text}</h2>;
      if (entry.kind === "speech") return <Speech key={entry.id} speaker={me.name}>{entry.text}</Speech>;
      if (entry.kind === "action") return <Action key={entry.id} actor={me.name}>{entry.text}</Action>;
      const roll = entry.detail?.roll;
      if (roll) return <p key={entry.id}><Icon name="dice" /> {roll.actor} · {entry.text} · {roll.formula} = <b>{roll.value}</b> {roll.comparator} {roll.target}</p>;
      return <Narration key={entry.id}>{entry.text}</Narration>;
    })}</section>
      <div className="preview-table-dock">
        <Button disabled={beat >= MOCK_NEXT_BEATS[mod.id].length} onClick={() => { setEvents(current => [...current, {...MOCK_NEXT_BEATS[mod.id][beat], id:crypto.randomUUID()}]); setBeat(beat+1); }}>继续</Button>
        <TextArea rows={2} aria-label="台词" value={draft} onChange={setDraft} />
        <Button variant="primary" disabled={!draft.trim()} onClick={() => { post(draft,"speech"); setDraft(""); }}>发送</Button>
      </div></main>
    {compact ? <Drawer open={open} title="本局资料" onClose={() => { setOpen(false); }}>{aside}</Drawer> : <aside>{aside}</aside>}
  </ThemeScope>;
}
