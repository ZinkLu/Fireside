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
export function SubChannelItem({ id, actId, seatName }: { id: string; actId: string; seatName: (id: string) => string }) {
  const c = useClient();
  const keys = useActKeys(actId);
  const q = useQuery({ queryKey: ["subChannel", id], queryFn: () => c.GET<SubChannel>(`/sub-channels/${id}`) });
  const [text, setText] = useState("");
  const [phrase, setPhrase] = useState("");
  const send = useAction(() => c.POST(`/sub-channels/${id}/messages`, { body: { text } }), { invalidate: [...keys, ["subChannel", id]], onSuccess: () => { setText(""); } });
  const run = useAction(() => c.POST(`/sub-channels/${id}/run`, { body: { rounds: 1 } }), { invalidate: keys });
  const close = useAction(() => c.POST(`/sub-channels/${id}/close`, { body: { action_phrase: phrase || undefined } }), { invalidate: [...keys, ["subChannel", id]] });
  const sc = q.data;
  if (!sc) return null;
  const label = `${terms.subChannel[sc.kind]} · ${sc.member_seat_ids.map(seatName).join("与")}`;
  if (sc.status === "closed") return <div>{label}（已结束）</div>;
  return (
    <div className="sub-channel-card">
      {label}{"\u3000"}
      <TextInput value={text} onChange={setText} placeholder={sc.kind === "director" ? "递一句话" : "说一句"} />{" "}
      <Button disabled={!text.trim()} loading={send.isPending} onClick={() => { send.mutate(); }}>发出</Button>{" "}
      {sc.kind === "private" ? <Button loading={run.isPending} onClick={() => { run.mutate(); }}>让他们说一轮</Button> : null}{" "}
      {sc.kind === "private" ? (
        <Select aria-label="同场的人看见" value={phrase} placeholder="（自动选）" options={PHRASES.map((p) => ({ value: p, label: p }))} onChange={setPhrase} />
      ) : null}{" "}
      <Button loading={close.isPending} onClick={() => { close.mutate(); }}>结束</Button>
    </div>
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
      <legend>开一段私下 / 给某人递话</legend>
      <Select
        value={kind}
        options={[{ value: "private", label: "开一段私下" }, { value: "director", label: "给某人递话（幕前指令）" }]}
        onChange={setKind}
      />
      <Field label={kind === "private" ? "谁和谁" : "递给谁"}>
        <MultiCheck options={seats.filter((s) => s.role === "character").map((s) => ({ value: s.id, label: nameOf(s) }))} value={members} onChange={setMembers} />
      </Field>
      {kind === "private" ? <Field label="在哪"><TextInput value={place} onChange={setPlace} placeholder="一旁" /></Field> : null}
      <Button disabled={kind === "private" ? members.length < 2 : members.length !== 1 || !driverSeatId} disabledReason={kind === "private" && members.length < 2 ? "选择至少两位角色" : kind === "director" && members.length !== 1 ? "选择一位收话的角色" : undefined} loading={open.isPending} onClick={() => { open.mutate(); }}>开始对话</Button>
    </fieldset>
  );
}
