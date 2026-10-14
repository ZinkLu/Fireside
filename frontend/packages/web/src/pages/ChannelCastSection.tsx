import type { AgentProfile, AgentRole, InviteCreated, PermissionMatrix, Seat } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Banner, Button, Collapsible, Field, Select, TextInput } from "@fireside/ui";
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
import { STORY_SETTINGS_SECTIONS, storyPath } from "../shared/modules";

/** 辅助 Agent：不占席位；模式里对应功能没开时，它的档案暂时用不到。 */
const SUPPORT_AGENTS: { role: AgentRole; mechanism?: keyof PermissionMatrix }[] = [
  { role: "director", mechanism: "director_channel" },
  { role: "narrator", mechanism: "narrator" },
  { role: "summarizer" },
  { role: "direction_assistant" },
];

const OCCUPANT_OPTIONS = [{ value: "agent", label: "Agent 扮演" }, { value: "human", label: "真人扮演" }, { value: "vacant", label: "空席" }] as const;
const occupantText = (seat: Seat) => seat.occupant.kind === "agent" ? "Agent 扮演" : seat.occupant.kind === "human" ? "真人扮演" : "空席";
const CAST_HELP = `席位是驱动席与各人物的席位，可以由 Agent 或真人扮演；辅助 Agent 不占席位，负责幕前指令、旁白、幕总结与方向建议。档案里留空的项${terms.followTemplate}。`;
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
      <ConfirmButton danger loading={remove.isPending} confirmation={`撤下「${name}」的席位？已经参与演出的席位只能更换扮演者。`} onConfirm={() => { remove.mutate(); }}>撤下席位</ConfirmButton>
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
      <Field label="扮演者"><Select aria-label={`${name}由谁扮演`} value={seat.occupant.kind} disabled={setOcc.isPending} options={[...OCCUPANT_OPTIONS]} onChange={(kind) => { setOcc.mutate({ seatId: seat.id, occupant: { kind } }); }} /></Field>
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
  if (!free.length) return <small className="muted cast-all-seated"><span>世界里的人物都已有席位。</span><Link to={storyPath(channelId, "world")}>添加人物</Link></small>;
  return <div className="toolbar"><Select aria-label="添加席位的人物" value={entityId} placeholder="选择人物" options={free.map((e) => ({ value: e.id, label: e.name }))} onChange={setEntityId} /><Button disabled={!entityId} loading={add.isPending} onClick={() => { add.mutate(); }}>添加席位</Button></div>;
}

/** 席位与 Agent：席位（驱动席与人物席位：扮演者 + Agent 档案）与辅助 Agent（不占席位的 Agent 档案）放在一处。 */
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
      <div className="cast-intro-desktop"><h2>{STORY_SETTINGS_SECTIONS.cast.label}</h2><small className="muted">{CAST_HELP}</small></div>
      <Collapsible className="cast-intro-mobile" summary="席位与 Agent 说明"><p>{CAST_HELP}</p></Collapsible>
      <AddSeat channelId={channelId} worldId={worldId} seats={seats} />
    </div>
    <QueryState q={seatsQuery}>{() => <QueryState q={profiles}>{(items) => {
      const ordered = [...seats].sort((a, b) => (a.role === "driver" ? -1 : 0) - (b.role === "driver" ? -1 : 0) || a.sort_order - b.sort_order);
      const front = ordered.map((seat) => {
        const profile = seatProfile(items, seat);
        const adjusted = seat.occupant.kind === "agent" && profile?.persisted ? " · 已调整" : "";
        return { key: `seat:${seat.id}`, group: "席位", label: nameOf(seat), description: `${seat.role === "driver" ? "驱动席" : "人物"} · ${occupantText(seat)}${adjusted}` };
      });
      const back = SUPPORT_AGENTS.map(({ role, mechanism }) => {
        const off = mechanism && matrix ? !matrix[mechanism] : false;
        const persisted = items.find((p) => p.role === role && !p.seat_id)?.persisted ?? false;
        return { key: `agent:${role}`, group: "辅助 Agent", label: terms.agentRole[role], description: off ? "未启用" : persisted ? "已调整" : terms.followTemplate };
      });
      const members = [...front, ...back];
      const current = members.find((m) => m.key === params.get("member")) ?? members[0];
      const seat = current.key.startsWith("seat:") ? ordered.find((s) => `seat:${s.id}` === current.key) : undefined;
      const role = current.key.startsWith("agent:") ? SUPPORT_AGENTS.find((b) => `agent:${b.role}` === current.key) : undefined;
      const backProfile = role ? items.find((p) => p.role === role.role && !p.seat_id) : undefined;
      const off = role?.mechanism && matrix ? !matrix[role.mechanism] : false;
      return <div className="settings-layout cast-layout">
        <SectionNav label="席位与 Agent 列表" value={current.key} onChange={pick} items={members} />
        <div className="settings-content" key={current.key}>
          {seat ? <SeatDetail channelId={channelId} seat={seat} name={nameOf(seat)} profile={seatProfile(items, seat)} /> : null}
          {role && backProfile ? <>
            {off && role.mechanism ? <Banner tone="muted">「{STORY_SETTINGS_SECTIONS.mode.label}」里没有启用「{mechanismLabel(role.mechanism)}」，这份档案暂时用不到。</Banner> : null}
            <AgentProfileForm channelId={channelId} profile={backProfile} title={terms.agentRole[role.role]} hint={terms.agentRoleHint[role.role]} />
          </> : null}
        </div>
      </div>;
    }}</QueryState>}</QueryState>
  </div>;
}
