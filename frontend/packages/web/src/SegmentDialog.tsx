// 幕内追加一段（ADR-0002）：再推一段公屏，或开一段私下场景（驱动席开辟，§6.4）。
import { CheckList, Dialog, ReminderList, Select, TextArea, TextInput, Toggle } from "@fireside/ui";
import { useEffect, useState } from "react";

import { api } from "./api";
import type { Reminder } from "./domain";

export interface SegmentChoice {
  kind: "public" | "private";
  rounds: number;
  memberIds: string[];
  location: string;
  setup: string;
  narration: string;
  narrate: boolean;
}

interface SegmentDialogProps {
  kind: "public" | "private" | null;
  branchId: string;
  cast: { id: string; name: string }[];
  onConfirm: (choice: SegmentChoice) => void;
  onClose: () => void;
}

const bornText = (r: Reminder) => (r.born_act_no === 0 ? "世界设定" : `第 ${r.born_act_no} 幕确立`);

export function SegmentDialog({ kind, branchId, cast, onConfirm, onClose }: SegmentDialogProps) {
  const [rounds, setRounds] = useState(kind === "private" ? 2 : 1);
  const [members, setMembers] = useState<string[]>([]);
  const [location, setLocation] = useState("");
  const [setup, setSetup] = useState("");
  const [narration, setNarration] = useState("");
  const [narrate, setNarrate] = useState(false);
  const [reminders, setReminders] = useState<Reminder[]>([]);

  useEffect(() => {
    if (!kind) return;
    setRounds(kind === "private" ? 2 : 1);
    setMembers([]);
    setLocation("");
    setSetup("");
    setNarration("");
    setNarrate(false);
  }, [kind]);

  // 事前提醒：成员资格一定，就能查他们之间已有的设定（不等生成）
  useEffect(() => {
    if (kind !== "private" || members.length < 2) {
      setReminders([]);
      return;
    }
    api
      .reminders(branchId, members)
      .then(setReminders)
      .catch(() => setReminders([]));
  }, [kind, members, branchId]);

  const ready = kind === "public" || members.length >= 2;
  return (
    <Dialog
      open={kind !== null}
      title={kind === "private" ? "开一段私下场景" : "再推一段公屏"}
      onClose={onClose}
      footer={
        <>
          <button className="minor" onClick={onClose}>
            取消
          </button>
          <button
            disabled={!ready}
            onClick={() =>
              kind && onConfirm({ kind, rounds, memberIds: members, location, setup, narration, narrate })
            }
          >
            推这一段
          </button>
        </>
      }
    >
      {kind === "private" ? (
        <>
          <span className="dim">谁参加（至少两人）。内容只有他们看得见；结束时公屏上只留一句"谁和谁在哪儿私下交谈了片刻"。</span>
          <CheckList options={cast.map((c) => ({ value: c.id, label: c.name }))} values={members} onChange={setMembers} />
          <TextInput value={location} onChange={setLocation} placeholder="在哪儿（会出现在公屏的那句话里）：酒馆后院" />
          <TextArea value={setup} onChange={setSetup} rows={2} placeholder="场景说明（可空，只有参加的人看得见）：月色很淡，两人隔着一口井" />
          <ReminderList
            items={reminders.map((r) => ({ id: r.fact.id, text: r.fact.statement, source: bornText(r) }))}
          />
        </>
      ) : (
        <>
          <TextArea value={narration} onChange={setNarration} rows={2} placeholder="驱动席亲笔旁白（可空）：门外传来马蹄声" />
          {!narration.trim() && <Toggle checked={narrate} onChange={setNarrate} label="没写旁白时让旁白助手写一段" />}
        </>
      )}
      <label className="inline-field">
        每人发言轮数
        <Select
          value={String(rounds)}
          options={[1, 2, 3, 4].map((n) => ({ value: String(n), label: String(n) }))}
          onChange={(v) => setRounds(Number(v))}
        />
      </label>
    </Dialog>
  );
}
