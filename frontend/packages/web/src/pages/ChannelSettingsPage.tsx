import type { ChannelSettings, InviteCreated, PermissionMatrix, Seat } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Button, Field, List, Select, TextInput, Toggle } from "@fireside/ui";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { useChannel, useChannelSettings, usePermissions } from "../entities/channel";
import { useSeatNames } from "../entities/stage";
import { useEntities } from "../entities/world";
import { useSetOccupant } from "../features/takeSeat";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { useDraft } from "../shared/ui/useDraft";
import { useChannelScope } from "../shared/view/channelScope";

const MECHANISMS: [keyof PermissionMatrix, string, string][] = [
  ["narrator", terms.narrator, "由驱动席描述环境、推进场景——所有席位都看得见"],
  ["director_channel", terms.subChannel.director, "开幕前给单个角色递话——只有收令的角色看得见"],
  ["private_channel", "私下交谈", "角色可以背着旁人说话；同场的人只看见「有事发生」"],
  ["ooc_channel", terms.subChannel.ooc, "角色跳出戏来议论——跑团写法的诊断口"],
  ["adjudication", terms.subChannel.adjudication, "骰子与难度判定，结果公开、过程不公开"],
];

/** 跑团写法的蕴含约束（客户端先改写，服务端仍校验）。 */
function applyConstraints(m: PermissionMatrix): PermissionMatrix {
  if (m.preset === "trpg") return { ...m, director_channel: false, narrator: true, adjudication: true, direction_kind: "obstacle" };
  if (m.direction_kind === "obstacle") return { ...m, director_channel: false };
  return m;
}

function ModeSection({ channelId }: { channelId: string }) {
  const c = useClient();
  const q = usePermissions(channelId);
  const [m, setM] = useDraft<PermissionMatrix | null>(q.data ?? null);
  const save = useAction((body: PermissionMatrix) => c.PUT(`/channels/${channelId}/permissions`, { body }), {
    invalidate: [qk.permissions(channelId), qk.channel(channelId)],
    onError: () => {
      setM(q.data ?? null);
      return false; // 回滚草稿，仍照常提示错误
    },
  });
  const update = (next: PermissionMatrix) => {
    const fixed = applyConstraints(next);
    setM(fixed);
    save.mutate(fixed);
  };
  if (!m) return <p>正在取…</p>;
  const trpg = m.preset === "trpg";
  return (
    <section>
      <h2>{terms.mode}{"\u3000"}编剧与跑团，是同一张桌子的两种坐法</h2>
      <Select
        value={m.preset}
        options={[{ value: "screenwriter", label: "编剧" }, { value: "trpg", label: "跑团" }, { value: "custom", label: "自定" }]}
        onChange={(preset) => { update({ ...m, preset, direction_kind: preset === "trpg" ? "obstacle" : preset === "screenwriter" ? "destination" : m.direction_kind }); }}
      />
      {MECHANISMS.map(([k, label, desc]) => (
        <div key={k}>
          <Toggle
            checked={Boolean(m[k])}
            label={label}
            description={desc}
            locked={trpg && (k === "director_channel" || k === "narrator" || k === "adjudication")}
            onChange={(v) => { update({ ...m, preset: m.preset === "trpg" ? "trpg" : "custom", [k]: v }); }}
          />
        </div>
      ))}
      <p><small>换成跑团写法时，幕前指令会被关死——预设了结局，就测不出玩家会不会绕开你的第二幕。</small></p>
    </section>
  );
}

function SeatsSection({ channelId, worldId }: { channelId: string; worldId: string }) {
  const c = useClient();
  const { seats, nameOf } = useSeatNames(channelId);
  const characters = (useEntities(worldId, "character").data ?? []).filter((e) => !seats.some((s) => s.entity_id === e.id));
  const [entityId, setEntityId] = useState("");
  const setOcc = useSetOccupant(channelId);
  const keys = [["seats", channelId]];
  const add = useAction(() => c.POST(`/channels/${channelId}/seats`, { body: { entity_id: entityId, occupant: { kind: "agent" } } }), {
    invalidate: keys,
    onSuccess: () => { setEntityId(""); },
  });
  const remove = useAction((id: string) => c.DELETE(`/seats/${id}`), { invalidate: keys });
  const occ = (s: Seat) => s.occupant.kind;
  const [inviteUrl, setInviteUrl] = useState<Record<string, string>>({});
  const invite = useAction((seatId: string) => c.POST<InviteCreated>(`/channels/${channelId}/invites`, { body: { seat_id: seatId } }), {
    onSuccess: (r, seatId) => { setInviteUrl((m) => ({ ...m, [seatId]: r.url })); },
  });
  return (
    <section>
      <h2>{terms.seat}{"\u3000"}谁在桌上，由谁来演</h2>
      <List
        items={seats.filter((s) => s.role === "character")}
        itemKey={(s) => s.id}
        render={(s) => (
          <>
            {nameOf(s)}{" "}
            <Select
              aria-label="谁来演"
              value={occ(s)}
              options={[{ value: "agent", label: "Agent 演" }, { value: "human", label: "改由我演" }, { value: "vacant", label: terms.emptySeat }]}
              onChange={(kind) => { setOcc.mutate({ seatId: s.id, occupant: kind === "agent" ? { kind: "agent" } : kind === "human" ? { kind: "human" } : { kind: "vacant" } }); }}
            />{" "}
            <Button onClick={() => { remove.mutate(s.id); }}>撤掉</Button>{" "}
            <Button onClick={() => { invite.mutate(s.id); }}>{terms.invite}</Button>
            {inviteUrl[s.id] ? <small> {inviteUrl[s.id]}</small> : null}
          </>
        )}
      />
      <Select value={entityId} placeholder="加一个席位…" options={characters.map((e) => ({ value: e.id, label: e.name }))} onChange={setEntityId} />{" "}
      <Button disabled={!entityId} loading={add.isPending} onClick={() => { add.mutate(); }}>加上</Button>
    </section>
  );
}

function CostSection({ channelId }: { channelId: string }) {
  const c = useClient();
  const q = useChannelSettings(channelId);
  const [s, setS] = useDraft<ChannelSettings | null>(q.data ?? null);
  const save = useAction(() => c.PUT(`/channels/${channelId}/settings`, { body: s }), { invalidate: [qk.channelSettings(channelId)], successText: "已保存" });
  return (
    <section>
      <h2>花费与模型{"\u3000"}花的是你自己的钥匙，所以每一笔都让你看见</h2>
      <QueryState q={q}>
        {() =>
          s ? (
            <>
              <Field label={terms.parallelLimit}>
                <input type="number" min={1} value={s.parallel_limit ?? ""} placeholder="跟随全局" onChange={(e) => { setS({ ...s, parallel_limit: e.target.value ? Number(e.target.value) : null }); }} />
              </Field>
              <Field label="每次推演的缺省轮数">
                <input type="number" min={1} value={s.rounds_default} onChange={(e) => { setS({ ...s, rounds_default: Number(e.target.value) }); }} />
              </Field>
              <Toggle checked={s.quote_before_run ?? true} onChange={(v) => { setS({ ...s, quote_before_run: v }); }} label={terms.quoteBeforeRun} />
              <br />
              <Toggle checked={s.semantic_conflicts} onChange={(v) => { setS({ ...s, semantic_conflicts: v }); }} label="按意思找相抵（会多一点花费）" />
              <p>
                <Button loading={save.isPending} onClick={() => { save.mutate(); }}>保存</Button> {terms.apiKey}在 <Link to="/settings">全局设置</Link> 里换。
              </p>
            </>
          ) : null
        }
      </QueryState>
    </section>
  );
}

export function ChannelSettingsPage() {
  const { channelId } = useChannelScope();
  const c = useClient();
  const nav = useNavigate();
  const channel = useChannel(channelId).data;
  const [title, setTitle] = useDraft(channel?.title ?? "");
  const rename = useAction(() => c.PATCH(`/channels/${channelId}`, { body: { title } }), { invalidate: [qk.channel(channelId), ["channels"]] });
  const archive = useAction(() => c.DELETE(`/channels/${channelId}`), { invalidate: [["channels"]], onSuccess: () => { void nav("/"); } });
  if (!channel) return <p>正在取…</p>;
  return (
    <main>
      <h1>剧本设置</h1>
      <Field label="剧本名">
        <TextInput value={title} onChange={setTitle} /> <Button onClick={() => { rename.mutate(); }}>改名</Button>
      </Field>
      <ModeSection channelId={channelId} />
      <SeatsSection channelId={channelId} worldId={channel.world_id} />
      <CostSection channelId={channelId} />
      <section>
        <h2>出口</h2>
        <Link to={`/channels/${channelId}/export`}>{terms.exportScript}…</Link> <Link to={`/worlds/${channel.world_id}/export`}>{terms.exportModule}…</Link>
      </section>
      <p>
        <Button onClick={() => { if (window.confirm("收起这部剧本？之后不在书房里显示")) archive.mutate(); }}>收起这部剧本</Button>
      </p>
    </main>
  );
}
