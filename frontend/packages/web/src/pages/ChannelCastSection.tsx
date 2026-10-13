import type { AgentProfile, AgentRole, InviteCreated, PermissionMatrix, Seat } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Banner, Button, Field, Select, TextInput } from "@fireside/ui";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useAgentProfiles } from "../entities/agents";
import { usePermissions, useSeats } from "../entities/channel";
import { useSeatNames } from "../entities/stage";
import { useEntities } from "../entities/world";
import { useSetOccupant } from "../features/takeSeat";
import { useClient } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";
import { ConfirmButton } from "../shared/ui/ConfirmButton";
import { QueryState } from "../shared/ui/QueryState";
import { SectionNav } from "../shared/ui/SectionNav";
import { AgentProfileForm } from "../widgets/AgentProfileForm";

/** 幕后：不占席位的 Agent；写法里对应机关没开时，它的档案暂时用不到。 */
const BACKSTAGE: { role: AgentRole; mechanism?: keyof PermissionMatrix }[] = [
  { role: "director", mechanism: "director_channel" },
  { role: "narrator", mechanism: "narrator" },
  { role: "summarizer" },
  { role: "direction_assistant" },
];

const OCCUPANT_OPTIONS = [{ value: "agent", label: "Agent 扮演" }, { value: "human", label: "真人扮演" }, { value: "vacant", label: "空席" }] as const;
const occupantText = (seat: Seat) => seat.occupant.kind === "agent" ? "Agent 扮演" : seat.occupant.kind === "human" ? "真人扮演" : "空席";
/** 驱动席交给 Agent 时用 driver 档案；人物席位各有一份 actor 档案。 */
const seatProfile = (profiles: AgentProfile[], seat: Seat) => seat.role === "driver" ? profiles.find((p) => p.role === "driver") : profiles.find((p) => p.role === "actor" && p.seat_id === seat.id);
const mechanismLabel = (key: keyof PermissionMatrix) => key === "director_channel" ? terms.subChannel.director : terms.narrator;

function InviteAndRemove({ channelId, seat, name }: { channelId: string; seat: Seat; name: string }) {
  const c = useClient();
  const remove = useAction(() => c.DELETE(`/seats/${seat.id}`), { invalidate: [["seats", channelId], ["agents", channelId]], successText: "席位已撤下" });
  const invite = useAction(() => c.POST<InviteCreated>(`/channels/${channelId}/invites`, { body: { seat_id: seat.id } }));
  const inviteUrl = invite.data ? new URL(new URL(invite.data.url, window.location.origin).pathname, window.location.origin).href : "";
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  return <>
    <div className="toolbar">
      <Button loading={invite.isPending} onClick={() => { invite.mutate(); }}>创建邀请链接</Button>
      <ConfirmButton danger loading={remove.isPending} confirmation={`撤下「${name}」的席位？已经参与演出的席位只能换人。`} onConfirm={() => { remove.mutate(); }}>撤下席位</ConfirmButton>
    </div>
    {invite.data ? <div className="toolbar"><TextInput aria-label="席位邀请链接" value={inviteUrl} readOnly onChange={() => undefined} /><Button onClick={() => { void navigator.clipboard.writeText(inviteUrl).then(() => { setCopied(true); setCopyFailed(false); }).catch(() => { setCopyFailed(true); }); }}>{copied ? "已复制" : "复制邀请链接"}</Button>{copyFailed ? <small>未能访问剪贴板，请选择上方链接手动复制。</small> : null}</div> : null}
  </>;
}

function SeatDetail({ channelId, seat, name, profile }: { channelId: string; seat: Seat; name: string; profile: AgentProfile | undefined }) {
  const setOcc = useSetOccupant(channelId);
  const isDriver = seat.role === "driver";
  return <>
    <section className="panel">
      <div className="section-heading"><div><h3>{name}</h3><small className="muted">{isDriver ? "驱动席：引导演出、推进场景" : "人物席位"}</small></div>{setOcc.isPending ? <small className="save-status">正在保存…</small> : null}</div>
      <Field label="谁来演"><Select aria-label={`${name}由谁扮演`} value={seat.occupant.kind} disabled={setOcc.isPending} options={[...OCCUPANT_OPTIONS]} onChange={(kind) => { setOcc.mutate({ seatId: seat.id, occupant: { kind } }); }} /></Field>
      {seat.occupant.kind === "human" ? <p className="muted">由真人扮演，这个席位不用 Agent 档案。</p> : seat.occupant.kind === "vacant" ? <p className="muted">空席，等待有人入座。</p> : null}
      {isDriver ? null : <InviteAndRemove channelId={channelId} seat={seat} name={name} />}
    </section>
    {seat.occupant.kind === "agent" && profile ? <AgentProfileForm channelId={channelId} profile={profile} title="Agent 档案" hint={terms.agentRoleHint[profile.role]} /> : null}
  </>;
}

function AddSeat({ channelId, worldId, seats }: { channelId: string; worldId: string; seats: Seat[] }) {
  const c = useClient();
  const entities = useEntities(worldId, "character");
  const free = (entities.data ?? []).filter((e) => !seats.some((s) => s.entity_id === e.id));
  const [entityId, setEntityId] = useState("");
  const add = useAction(() => c.POST(`/channels/${channelId}/seats`, { body: { entity_id: entityId, occupant: { kind: "agent" } } }), { invalidate: [["seats", channelId], ["agents", channelId]], successText: "已添加人物席位", onSuccess: () => { setEntityId(""); } });
  if (entities.isPending) return null;
  if (!free.length) return <small className="muted">世界里的人物都已入席。<Link to={`/channels/${channelId}/world`}>添加人物</Link></small>;
  return <div className="toolbar"><Select aria-label="添加席位的人物" value={entityId} placeholder="选择人物" options={free.map((e) => ({ value: e.id, label: e.name }))} onChange={setEntityId} /><Button disabled={!entityId} loading={add.isPending} onClick={() => { add.mutate(); }}>添加席位</Button></div>;
}

/** 阵容：台前（驱动席与人物席位：谁来演 + Agent 档案）与幕后（不占席位的 Agent 档案）放在一处。 */
export function CastSection({ channelId, worldId }: { channelId: string; worldId: string }) {
  const seatsQuery = useSeats();
  const { seats, nameOf } = useSeatNames(channelId);
  const profiles = useAgentProfiles(channelId);
  const matrix = usePermissions(channelId).data;
  const [params, setParams] = useSearchParams();
  const pick = (member: string) => {
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.set("member", member);
      return next;
    }, { replace: true });
  };
  return <div className="cast-section">
    <div className="section-heading cast-heading">
      <div><h2>阵容</h2><small className="muted">台前是驱动席与坐进席位的人物；幕后是不占席位、帮着推进演出的 Agent。每份档案留空的项跟 Agent 模板走。</small></div>
      <AddSeat channelId={channelId} worldId={worldId} seats={seats} />
    </div>
    <QueryState q={seatsQuery}>{() => <QueryState q={profiles}>{(items) => {
      const ordered = [...seats].sort((a, b) => (a.role === "driver" ? -1 : 0) - (b.role === "driver" ? -1 : 0) || a.sort_order - b.sort_order);
      const front = ordered.map((seat) => {
        const profile = seatProfile(items, seat);
        const adjusted = seat.occupant.kind === "agent" && profile?.persisted ? " · 已调整" : "";
        return { key: `seat:${seat.id}`, group: "台前", label: nameOf(seat), description: `${seat.role === "driver" ? "驱动席" : "人物"} · ${occupantText(seat)}${adjusted}` };
      });
      const back = BACKSTAGE.map(({ role, mechanism }) => {
        const off = mechanism && matrix ? !matrix[mechanism] : false;
        const persisted = items.find((p) => p.role === role && !p.seat_id)?.persisted ?? false;
        return { key: `agent:${role}`, group: "幕后", label: terms.agentRole[role], description: off ? "写法里没开" : persisted ? "已调整" : "按 Agent 模板" };
      });
      const members = [...front, ...back];
      const current = members.find((m) => m.key === params.get("member")) ?? members[0];
      const seat = current.key.startsWith("seat:") ? ordered.find((s) => `seat:${s.id}` === current.key) : undefined;
      const role = current.key.startsWith("agent:") ? BACKSTAGE.find((b) => `agent:${b.role}` === current.key) : undefined;
      const backProfile = role ? items.find((p) => p.role === role.role && !p.seat_id) : undefined;
      const off = role?.mechanism && matrix ? !matrix[role.mechanism] : false;
      return <div className="settings-layout cast-layout">
        <SectionNav label="阵容成员" value={current.key} onChange={pick} items={members} />
        <div className="settings-content" key={current.key}>
          {seat ? <SeatDetail channelId={channelId} seat={seat} name={nameOf(seat)} profile={seatProfile(items, seat)} /> : null}
          {role && backProfile ? <>
            {off && role.mechanism ? <Banner tone="muted">当前写法没有打开「{mechanismLabel(role.mechanism)}」，这份档案暂时用不到。</Banner> : null}
            <AgentProfileForm channelId={channelId} profile={backProfile} title={terms.agentRole[role.role]} hint={terms.agentRoleHint[role.role]} />
          </> : null}
        </div>
      </div>;
    }}</QueryState>}</QueryState>
  </div>;
}
