import type { ChannelSettings, InviteCreated, PermissionMatrix, Seat } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Button, Field, Select, TextInput, Toggle, Collapsible } from "@fireside/ui";
import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useChannel, useChannelSettings, usePermissions, useSeats } from "../entities/channel";
import { usePolicy } from "../entities/settings";
import { useSeatNames } from "../entities/stage";
import { useEntities } from "../entities/world";
import { useSetOccupant } from "../features/takeSeat";
import { StoryThemePanel } from "../features/themes/StoryThemePanel";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { ConfirmButton } from "../shared/ui/ConfirmButton";
import { QueryState } from "../shared/ui/QueryState";
import { useDraft } from "../shared/ui/useDraft";
import { useChannelScope } from "../shared/view/channelScope";
import "./channel-settings.css";

const SETTINGS_SECTIONS = [
  { key: "basic", label: "基本" },
  { key: "seats", label: "角色席位" },
  { key: "rehearsal", label: "推演" },
  { key: "appearance", label: "外观" },
  { key: "export", label: "导出" },
] as const;
type SettingsSection = (typeof SETTINGS_SECTIONS)[number]["key"];

const MECHANISMS: [keyof PermissionMatrix, string, string][] = [
  ["narrator", terms.narrator, "描述环境、推进场景，所有席位都能看见。"],
  ["director_channel", terms.subChannel.director, "开幕前向指定角色下达指令，其他角色不可见。"],
  ["private_channel", "私下交谈", "允许角色私下说话，旁人只看得到现场的迹象。"],
  ["ooc_channel", terms.subChannel.ooc, "允许角色跳出戏讨论，帮助发现模组中的问题。"],
  ["adjudication", terms.subChannel.adjudication, "通过骰子与难度作出裁定，对外公开结果。"],
];
const PRESETS: Record<"screenwriter" | "trpg", PermissionMatrix> = {
  screenwriter: { preset: "screenwriter", director_channel: true, narrator: true, adjudication: false, ooc_channel: false, private_channel: true, direction_kind: "destination", agent_persona_kind: "character", driver_label: "导演" },
  trpg: { preset: "trpg", director_channel: false, narrator: true, adjudication: true, ooc_channel: true, private_channel: true, direction_kind: "obstacle", agent_persona_kind: "player", driver_label: "GM" },
};

function ModeSection({ channelId }: { channelId: string }) {
  const c = useClient();
  const q = usePermissions(channelId);
  const trpgEnabled = usePolicy().data?.trpg_enabled !== false;
  const [m, setM] = useDraft<PermissionMatrix | null>(q.data ?? null);
  const save = useAction((body: PermissionMatrix) => c.PUT(`/channels/${channelId}/permissions`, { body }), { invalidate: [qk.permissions(channelId), qk.channel(channelId)], successText: "写法已更新", onError: () => { setM(q.data ?? null); return false; } });
  const update = (next: PermissionMatrix) => {
    const fixed = next.direction_kind === "obstacle" ? { ...next, director_channel: false } : next;
    setM(fixed);
    save.mutate(fixed);
  };
  return <section className="panel"><div className="section-heading"><div><h2>写法</h2></div>{save.isPending ? <span className="muted">正在保存…</span> : <span className="muted">修改后自动保存</span>}</div>
    <QueryState q={q}>{() => m ? <>
      <Field label="写法预设" hint={m.preset === "screenwriter" ? "指定剧情目标，由角色推演。" : m.preset === "trpg" ? "设置障碍，由角色应对并通过规则裁定。" : "各项机制可单独调整。"}><Select value={m.preset} disabled={save.isPending} options={[{ value: "screenwriter", label: "编剧" }, { value: "trpg", label: trpgEnabled ? "跑团" : "跑团（未启用）", disabled: !trpgEnabled }, ...(m.preset === "custom" ? [{ value: "custom", label: "自定义" }] : [])]} onChange={(value) => { if (value === "screenwriter" || value === "trpg") update(PRESETS[value]); }} /></Field>

      <Collapsible summary="演出机制"><div className="stack">{MECHANISMS.map(([key, label, description]) => <Toggle key={key} checked={Boolean(m[key])} label={label} description={description} disabled={save.isPending} locked={key === "director_channel" && m.direction_kind === "obstacle"} onChange={(value) => { update({ ...m, preset: "custom", [key]: value }); }} />)}</div></Collapsible>
      <Collapsible  summary={<>方向与演出身份</>}><div className="form-grid"><Field label="给故事的方向"><Select value={m.direction_kind} disabled={save.isPending} options={[{ value: "destination", label: "目的地：想让故事抵达哪里" }, { value: "obstacle", label: "障碍：角色要面对什么" }]} onChange={(value) => { update({ ...m, preset: "custom", direction_kind: value }); }} /></Field><Field label="演出身份"><Select value={m.agent_persona_kind} disabled={save.isPending} options={[{ value: "character", label: "人物：从角色的角度行动" }, { value: "player", label: "玩家：像跑团玩家一样决策" }]} onChange={(value) => { update({ ...m, preset: "custom", agent_persona_kind: value }); }} /></Field><Field label="驱动席称呼"><TextInput value={m.driver_label} onChange={(value) => { setM({ ...m, driver_label: value }); }} onBlur={() => { if (m.driver_label !== q.data?.driver_label) update(m); }} placeholder="导演 / GM" /></Field></div></Collapsible>
    </> : null}</QueryState>
  </section>;
}

function SeatRow({ seat, name, channelId }: { seat: Seat; name: string; channelId: string }) {
  const c = useClient();
  const setOcc = useSetOccupant(channelId);
  const remove = useAction(() => c.DELETE(`/seats/${seat.id}`), { invalidate: [["seats", channelId], ["agents", channelId]], successText: "席位已撤下" });
  const invite = useAction(() => c.POST<InviteCreated>(`/channels/${channelId}/invites`, { body: { seat_id: seat.id } }));
  const inviteUrl = invite.data ? new URL(new URL(invite.data.url, window.location.origin).pathname, window.location.origin).href : "";
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  return <div className="seat-row"><div><strong>{name}</strong><p className="muted">{seat.role === "driver" ? "引导演出、推进场景" : seat.occupant.kind === "agent" ? "由 Agent 扮演" : seat.occupant.kind === "human" ? "由真人扮演" : "等待入座"}</p></div><div className="toolbar"><Select aria-label={`${name}由谁扮演`} value={seat.occupant.kind} disabled={setOcc.isPending} options={[{ value: "agent", label: "Agent 扮演" }, { value: "human", label: "真人扮演" }, { value: "vacant", label: "空席" }]} onChange={(kind) => { setOcc.mutate({ seatId: seat.id, occupant: { kind } }); }} /><Link to={`/channels/${channelId}/agents`}>角色档案</Link>{seat.role === "character" ? <><Button loading={invite.isPending} onClick={() => { invite.mutate(); }}>创建邀请</Button><ConfirmButton loading={remove.isPending} confirmation={`撤下「${name}」的席位？已经参与演出的席位只能换人。`} onConfirm={() => { remove.mutate(); }}>撤下</ConfirmButton></> : null}</div>{invite.data ? <div className="toolbar"><TextInput aria-label="席位邀请链接" value={inviteUrl} readOnly onChange={() => undefined} /><Button onClick={() => { void navigator.clipboard.writeText(inviteUrl).then(() => { setCopied(true); setCopyFailed(false); }).catch(() => { setCopyFailed(true); }); }}>{copied ? "已复制" : "复制邀请链接"}</Button>{copyFailed ? <small>未能访问剪贴板，请选择上方链接手动复制。</small> : null}</div> : null}</div>;
}

function SeatsSection({ channelId, worldId }: { channelId: string; worldId: string }) {
  const c = useClient();
  const seatsQuery = useSeats();
  const { seats, nameOf } = useSeatNames(channelId);
  const entities = useEntities(worldId, "character");
  const characters = (entities.data ?? []).filter((e) => !seats.some((s) => s.entity_id === e.id));
  const [entityId, setEntityId] = useState("");
  const add = useAction(() => c.POST(`/channels/${channelId}/seats`, { body: { entity_id: entityId, occupant: { kind: "agent" } } }), { invalidate: [["seats", channelId], ["agents", channelId]], successText: "已添加角色席位", onSuccess: () => { setEntityId(""); } });
  return <section className="panel"><div className="section-heading"><div><h2>角色席位</h2></div><span className="muted">{seats.filter((s) => s.role === "character").length} 个角色席位</span></div><QueryState q={seatsQuery}>{(items) => items.length ? <div className="stack">{items.map((seat) => <SeatRow key={seat.id} seat={seat} name={nameOf(seat)} channelId={channelId} />)}</div> : <div className="empty-state">暂无角色席位。</div>}</QueryState><QueryState q={entities}>{() => characters.length ? <div className="toolbar"><Select aria-label="添加角色席位的人物" value={entityId} placeholder="选择人物" options={characters.map((e) => ({ value: e.id, label: e.name }))} onChange={setEntityId} /><Button disabled={!entityId} loading={add.isPending} onClick={() => { add.mutate(); }}>添加席位</Button></div> : <p className="muted">暂无可添加的人物。<Link to={`/channels/${channelId}/world`}>添加人物</Link></p>}</QueryState></section>;
}

function CostSection({ channelId }: { channelId: string }) {
  const c = useClient();
  const q = useChannelSettings(channelId);
  const [s, setS] = useDraft<ChannelSettings | null>(q.data ?? null);
  const save = useAction(() => c.PUT(`/channels/${channelId}/settings`, { body: s }), { invalidate: [qk.channelSettings(channelId), qk.channel(channelId)], successText: "推演偏好已保存" });
  const valid = s && Number.isInteger(s.rounds_default) && s.rounds_default > 0 && s.rounds_default <= 20 && (s.parallel_limit === null || Number.isInteger(s.parallel_limit) && s.parallel_limit > 0) && (!s.insight || Number.isInteger(s.insight.suspension_threshold) && s.insight.suspension_threshold > 0 && Number.isInteger(s.insight.dead_fact_threshold) && s.insight.dead_fact_threshold > 0);
  return <section className="panel"><div className="section-heading"><div><h2>推演设置</h2></div><Link to="/settings">服务配置</Link></div><QueryState q={q}>{() => s ? <><div className="form-grid"><Field label="同时推进的故事线" hint="留空时跟随全局设置。"><TextInput type="number" min={1} value={String(s.parallel_limit ?? "")} placeholder="跟随全局" onChange={(value) => { setS({ ...s, parallel_limit: value ? Number(value) : null }); }} /></Field><Field label="每次推演的默认轮数" hint="1–20 轮。"><TextInput type="number" min={1} max={20} value={String(s.rounds_default)} onChange={(value) => { setS({ ...s, rounds_default: Number(value) }); }} /></Field></div><div className="stack"><Toggle checked={s.quote_before_run ?? true} onChange={(value) => { setS({ ...s, quote_before_run: value }); }} label="推演前显示预估花费" /><Toggle checked={s.semantic_conflicts} onChange={(value) => { setS({ ...s, semantic_conflicts: value }); }} label="按意思检查设定冲突" description="发现措辞不同、含义相抵的设定，会产生额外调用花费。" /></div><Collapsible  summary={<>私下交谈、裁定与诊断</>}><div className="form-grid"><Field label="私下交谈的外部迹象"><Select value={s.cue_level_default ?? "none"} options={[{ value: "none", label: "不给旁人提示" }, { value: "observable_cue", label: "留下可观察的现场迹象" }]} onChange={(value) => { setS({ ...s, cue_level_default: value }); }} /></Field><Field label="迹象生成失败时"><Select value={s.cue_on_failure ?? "first"} options={[{ value: "first", label: "使用第一条可用迹象" }, { value: "omit", label: "略过迹象" }]} onChange={(value) => { setS({ ...s, cue_on_failure: value }); }} /></Field><Field label="裁定公开程度"><Select value={s.adjudication?.reveal ?? "margin_band"} options={[{ value: "outcome_only", label: "只公开结果" }, { value: "margin_band", label: "公开结果与成功程度" }, { value: "numbers", label: "公开具体数值" }]} onChange={(value) => { setS({ ...s, adjudication: { rules_engine: s.adjudication?.rules_engine ?? "generic-d20", reveal: value } }); }} /></Field><Field label="裁定规则"><TextInput value={s.adjudication?.rules_engine ?? "generic-d20"} onChange={(value) => { setS({ ...s, adjudication: { reveal: s.adjudication?.reveal ?? "margin_band", rules_engine: value } }); }} /></Field><Field label="悬置多久后提醒（幕）"><TextInput type="number" min={1} value={String(s.insight?.suspension_threshold ?? 5)} onChange={(value) => { setS({ ...s, insight: { dead_fact_threshold: s.insight?.dead_fact_threshold ?? 5, suspension_threshold: Number(value) } }); }} /></Field><Field label="设定闲置多久后提醒（幕）"><TextInput type="number" min={1} value={String(s.insight?.dead_fact_threshold ?? 5)} onChange={(value) => { setS({ ...s, insight: { suspension_threshold: s.insight?.suspension_threshold ?? 5, dead_fact_threshold: Number(value) } }); }} /></Field></div></Collapsible><div className="toolbar"><Button className="button-primary" disabled={!valid} loading={save.isPending} onClick={() => { save.mutate(); }}>保存推演设置</Button>{!valid ? <span role="alert">轮数需要是 1–20 的整数，并行上限和提醒间隔需要填写正整数。</span> : null}</div></> : null}</QueryState></section>;
}

export function ChannelSettingsPage() {
  const { channelId } = useChannelScope();
  const c = useClient();
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const section = SETTINGS_SECTIONS.find((item) => item.key === params.get("section"))?.key ?? "basic";
  const showSection = (nextSection: SettingsSection) => {
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (nextSection === "basic") next.delete("section");
      else next.set("section", nextSection);
      return next;
    });
  };
  const channel = useChannel(channelId);
  const [title, setTitle] = useDraft(channel.data?.title ?? "");
  const rename = useAction(() => c.PATCH(`/channels/${channelId}`, { body: { title: title.trim() } }), { invalidate: [qk.channel(channelId), ["channels"]], successText: "剧本名称已更新" });
  const archive = useAction(() => c.DELETE(`/channels/${channelId}`), { invalidate: [["channels"]], onSuccess: () => { void nav("/"); } });
  return <main className="page channel-settings-page">
    <header className="page-header"><h1>剧本设置</h1></header>
    <QueryState q={channel}>{(ch) => <div className="settings-layout">
      <nav className="settings-nav" aria-label="剧本设置分类">
        {SETTINGS_SECTIONS.map((item) => <Button
          key={item.key}
          id={`channel-settings-nav-${item.key}`}
          type="button"
          aria-current={section === item.key ? "page" : undefined}
          aria-pressed={section === item.key}
          aria-controls={`channel-settings-${item.key}`}
          onClick={() => { showSection(item.key); }}
        ><strong>{item.label}</strong></Button>)}
      </nav>
      <div className="settings-content">
        {/* Keep each form mounted so changing categories preserves local drafts. */}
        <div id="channel-settings-basic" className="channel-settings-section" hidden={section !== "basic"} role="region" aria-labelledby="channel-settings-nav-basic">
          <section className="panel">
            <Field label="剧本名称"><div className="toolbar"><TextInput value={title} onChange={setTitle} /><Button disabled={!title.trim() || title.trim() === ch.title} loading={rename.isPending} onClick={() => { rename.mutate(); }}>保存名称</Button></div></Field>
          </section>
          <ModeSection channelId={channelId} />
        </div>
        <div id="channel-settings-seats" className="channel-settings-section" hidden={section !== "seats"} role="region" aria-labelledby="channel-settings-nav-seats">
          <SeatsSection channelId={channelId} worldId={ch.world_id} />
        </div>
        <div id="channel-settings-rehearsal" className="channel-settings-section" hidden={section !== "rehearsal"} role="region" aria-labelledby="channel-settings-nav-rehearsal">
          <CostSection channelId={channelId} />
        </div>
        <div id="channel-settings-appearance" className="channel-settings-section" hidden={section !== "appearance"} role="region" aria-labelledby="channel-settings-nav-appearance">
          <StoryThemePanel channelId={channelId} />
        </div>
        <div id="channel-settings-export" className="channel-settings-section" hidden={section !== "export"} role="region" aria-labelledby="channel-settings-nav-export">
          <section className="panel">
            <div className="section-heading"><h2>导出与归档</h2></div>
            <div className="toolbar"><Link className="button-primary" to={`/channels/${channelId}/export`}>导出这部剧本</Link><Link to={`/worlds/${ch.world_id}/export`}>导出世界模组</Link><ConfirmButton loading={archive.isPending} confirmation="收起这部剧本？之后将不再显示在书房中。" onConfirm={() => { archive.mutate(); }}>收起这部剧本</ConfirmButton></div>
          </section>
        </div>
      </div>
    </div>}</QueryState>
  </main>;
}
