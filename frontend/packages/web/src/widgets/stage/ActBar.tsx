import type { ScreenView } from "@fireside/api-client";
import { actDepthLabel, voiceSummary } from "@fireside/domain";
import { Button, Menu, Select, type MenuItem } from "@fireside/ui";
import { useEffect, useRef, useState } from "react";
import { ActVoiceActions, ActVoiceDialog } from "../voice/ScriptVoice";
import { useScriptVoice } from "../voice/scriptVoiceContext";

type Block = ScreenView["acts"][number];
export function ActBar({ block, acts, history, inspectEvents, onInspectEvents, onSelectAct, charactersOpen, charactersId, onCharacters }: {
  block?: Block; acts: Block[]; history: boolean; inspectEvents: boolean; onInspectEvents: () => void; onSelectAct: (id: string) => void;
  charactersOpen: boolean; charactersId: string; onCharacters: () => void;
}) {
  const voice = useScriptVoice();
  const [voiceOpen, setVoiceOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const marker = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const node = marker.current;
    if (!node) return;
    const observer = new IntersectionObserver(([entry]) => { setScrolled(!entry.isIntersecting); });
    observer.observe(node);
    return () => { observer.disconnect(); };
  }, []);
  const lines = block ? voice?.byAct.get(block.act.id) ?? [] : [];
  const summary = voiceSummary(lines);
  const items: MenuItem[] = [
    ...(voice?.isAuthor && lines.length ? [{ key: "voice", label: `配音 ${String(summary.voiced)}/${String(summary.total)}`, onSelect: () => { setVoiceOpen(true); } }] : []),
    { key: "events", label: inspectEvents ? "返回阅读" : "查看事件", disabled: !block?.events.length, onSelect: onInspectEvents },
  ];
  return <><div ref={marker} className="act-bar-marker" aria-hidden="true" /><div className={`act-bar${scrolled ? " is-scrolled" : ""}`} role="toolbar" aria-label="本幕">
    <div className="act-bar-heading">
      <span className="act-bar-desktop-title">{block ? `${actDepthLabel(block.act.depth)} · ${block.act.title ?? "未命名幕"}` : "尚未开幕"}</span>
      <div className="act-bar-mobile-picker">{block ? <Select aria-label="查看场次" value={block.act.id} options={acts.map(({ act }) => ({ value: act.id, label: `${actDepthLabel(act.depth)} · ${act.title ?? "未命名幕"}` }))} onChange={onSelectAct} /> : <span>尚未开幕</span>}</div>
      {block ? <small className={block.act.status === "draft" && !history ? "is-draft" : ""}>{history ? "历史幕 · 只读" : block.act.status === "draft" ? "草稿" : "已定稿"}</small> : null}
    </div>
    <div className="act-bar-actions">
      {block ? <ActVoiceActions actId={block.act.id} eventIds={block.events.map(event => event.id)} playOnly /> : null}
      <Button className="button-ghost" aria-expanded={charactersOpen} aria-controls={charactersId} onClick={onCharacters}>人物</Button>
      <Menu label="本幕操作" items={items} disabled={!block} />
    </div>
  </div>{voiceOpen && block ? <ActVoiceDialog actId={block.act.id} onClose={() => { setVoiceOpen(false); }} /> : null}</>;
}
