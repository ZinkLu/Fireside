import type { Seat, SubChannel } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Button, Field, MultiCheck, Select, TextInput } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useActKeys } from "../../features/actActions";
import { useClient } from "../../shared/api/client";
import { useAction } from "../../shared/api/useAction";

const PHRASES = ["低声交谈了片刻", "短暂交谈了几句", "交换了什么东西", "起了一阵争执", "一同离开了片刻", "默默对视", "递了张纸条", "低声笑了几声"];

/** 一段已开的私下 / 幕前指令：发言、推演几轮、关闭。 */
export function SubChannelItem({ id, actId, seatName, manage = true, canMessage = true }: { id: string; actId: string; seatName: (id: string) => string; manage?: boolean; canMessage?: boolean }) {
  const c = useClient();
  const keys = useActKeys(actId);
  const q = useQuery({ queryKey: ["subChannel", id, c.options.asSeat ?? "author"], queryFn: () => c.GET<SubChannel>(`/sub-channels/${id}`) });
  const [text, setText] = useState("");
  const [phrase, setPhrase] = useState("");
  const send = useAction(() => c.POST(`/sub-channels/${id}/messages`, { body: { text } }), { invalidate: [...keys, ["subChannel", id]], onSuccess: () => { setText(""); } });
  const run = useAction(() => c.POST(`/sub-channels/${id}/run`, { body: { rounds: 1 } }), { invalidate: keys });
  const close = useAction(() => c.POST(`/sub-channels/${id}/close`, { body: { action_phrase: phrase || undefined } }), { invalidate: [...keys, ["subChannel", id]] });
  const sc = q.data;
  if (q.isError) return <p role="alert">对话加载失败。<Button onClick={() => { void q.refetch(); }}>重试</Button></p>;
  if (!sc) return <p className="creative-muted" role="status">正在加载对话…</p>;
  const label = `${terms.subChannel[sc.kind]} · ${sc.member_seat_ids.map(seatName).join("与")}`;
  if (sc.status === "closed") return <div>{label}（已结束）</div>;
  return (
    <section className="sub-channel-card" aria-label={label}>
      <h4>{label}</h4>
      <Field label={sc.kind === "director" ? "指令内容" : "对话内容"}>
        <TextInput value={text} onChange={setText} disabled={!canMessage || send.isPending} />
      </Field>
      <div className="toolbar">
        <Button disabled={!text.trim()} disabledReason={!canMessage ? "当前席位暂时无法在这段对话中发言" : undefined} loading={send.isPending} onClick={() => { send.mutate(); }}>发送</Button>
        {manage && sc.kind === "private" ? <Button loading={run.isPending} onClick={() => { run.mutate(); }}>推演一轮</Button> : null}
      </div>
      {manage && sc.kind === "private" ? <Field label="结束时的公开动作" hint="同场的其他角色可见。">
        <Select aria-label="结束时的公开动作" value={phrase} options={[{ value: "", label: "自动选择" }, ...PHRASES.map((p) => ({ value: p, label: p }))]} onChange={setPhrase} />
      </Field> : null}
      {manage ? <Button loading={close.isPending} onClick={() => { close.mutate(); }}>结束对话</Button> : null}
    </section>
  );
}

/** 驱动席开一段私下 / 给某人递话。 */
export function OpenSubChannelForm({ actId, seats, nameOf, driverSeatId, onOpened }: {
  actId: string; seats: Seat[]; nameOf: (s: Seat) => string; driverSeatId?: string; onOpened: (id: string) => void;
}) {
  const c = useClient();
  const keys = useActKeys(actId);
  const [kind, setKind] = useState<"private" | "director">("private");
  const [members, setMembers] = useState<string[]>([]);
  const [place, setPlace] = useState("");
  const open = useAction(
    () =>
      c.POST<SubChannel>(`/acts/${actId}/sub-channels`, {
        body: {
          kind,
          member_seat_ids: kind === "director" && driverSeatId ? [driverSeatId, ...members.slice(0, 1)] : members,
          place_hint: place || undefined,
        },
      }),
    { invalidate: keys, onSuccess: (s) => { onOpened(s.id); setMembers([]); } },
  );
  return (
    <fieldset className="sub-channel-form">
      <legend>新建对话</legend>
      <Select
        aria-label="对话类型"
        value={kind}
        options={[{ value: "private", label: "私下对话" }, { value: "director", label: "幕前指令" }]}
        onChange={setKind}
      />
      <Field group label={kind === "private" ? "参与角色" : "接收角色"}>
        <MultiCheck options={seats.filter((s) => s.role === "character").map((s) => ({ value: s.id, label: nameOf(s) }))} value={members} onChange={setMembers} />
      </Field>
      {kind === "private" ? <Field label="地点 · 选填"><TextInput value={place} onChange={setPlace} placeholder="输入对话地点" /></Field> : null}
      <Button disabled={kind === "private" ? members.length < 2 : members.length !== 1 || !driverSeatId} disabledReason={kind === "private" && members.length < 2 ? "选择至少两位角色" : kind === "director" && members.length !== 1 ? "选择一位接收角色" : kind === "director" && !driverSeatId ? "尚未配置驱动席" : undefined} loading={open.isPending} onClick={() => { open.mutate(); }}>开始对话</Button>
    </fieldset>
  );
}
