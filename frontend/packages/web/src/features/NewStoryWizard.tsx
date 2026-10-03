import type { Channel, Entity, World } from "@fireside/api-client";
import { Button, Dialog, Field, MultiCheck, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useNavigate } from "react-router";
import { useEntities, useWorlds } from "../entities/world";
import { usePolicy } from "../entities/settings";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { Icon } from "../shared/ui/Icon";
import { QueryState } from "../shared/ui/QueryState";

export function NewStoryWizard({ open, onClose, presetWorldId }: { open: boolean; onClose: () => void; presetWorldId?: string }) {
  const c = useClient();
  const nav = useNavigate();
  const worlds = useWorlds();
  const policy = usePolicy().data;
  const [step, setStep] = useState(1);
  const [worldId, setWorldId] = useState(presetWorldId ?? "");
  const [newWorldName, setNewWorldName] = useState("");
  const [description, setDescription] = useState("");
  const [preset, setPreset] = useState<"screenwriter" | "trpg">("screenwriter");
  const [title, setTitle] = useState("");
  const [seatIds, setSeatIds] = useState<string[]>([]);
  const [newChar, setNewChar] = useState("");
  const characters = useEntities(worldId && worldId !== "new" ? worldId : undefined, "character");
  const trpgEnabled = policy?.trpg_enabled !== false;
  const chooseWorld = (id: string) => { setWorldId(id); setSeatIds([]); };
  const create = useAction(async () => {
    let wid = worldId;
    // Keep successfully created resources selected if a later step fails, so retry cannot duplicate them.
    if (wid === "new") {
      wid = (await c.POST<World>("/worlds", { body: { name: newWorldName.trim(), description: description.trim() } })).id;
      setWorldId(wid);
    }
    const ids = [...seatIds];
    if (newChar.trim()) {
      const ent = await c.POST<Entity>(`/worlds/${wid}/entities`, { body: { kind: "character", name: newChar.trim() } });
      ids.push(ent.id); setSeatIds(ids); setNewChar("");
    }
    return c.POST<Channel>("/channels", { body: { world_id: wid, title: title.trim(), preset, seats: ids.map((entity_id) => ({ entity_id, occupant: { kind: "agent" } })) } });
  }, { invalidate: [["channels"], qk.worlds(), ["world"]], onSuccess: (ch) => { onClose(); void nav(`/channels/${ch.id}`); } });
  const canNext = Boolean(worldId && (worldId !== "new" || newWorldName.trim()));
  const ready = Boolean(title.trim() && (seatIds.length || newChar.trim()));
  return <Dialog open={open} onClose={() => { if (!create.isPending) onClose(); }} title="新建剧本" footer={<><Button disabled={step === 1 || create.isPending} onClick={() => { setStep(step - 1); }}>上一步</Button>{step < 3 ? <Button className="button-primary" disabledReason={canNext ? undefined : "先选择一个世界，或为新世界取名"} onClick={() => { setStep(step + 1); }}>下一步<Icon name="arrow" size={15} /></Button> : <Button className="button-primary" loading={create.isPending} disabledReason={ready ? undefined : "请填写剧本名，并选择或新建至少一位角色"} onClick={() => { create.mutate(); }}>创建剧本<Icon name="arrow" size={15} /></Button>}</>}>
    <div className="wizard-steps" aria-label={`第${String(step)}步，共3步`}>{["选择世界", "选择写法", "选择角色"].map((label, i) => <div className={`wizard-step${step >= i + 1 ? " active" : ""}`} key={label} aria-current={step === i + 1 ? "step" : undefined}><span>{i + 1}</span>{label}</div>)}</div>
    {step === 1 ? <><h3>选择世界</h3><QueryState q={worlds}>{(ws) => <div className="wizard-options">{ws.map((w) => <label className="choice-card" key={w.id}><input type="radio" name="world" checked={worldId === w.id} onChange={() => { chooseWorld(w.id); }} /><span>{w.name}<small>{w.stats?.characters ?? 0} 位角色 · {w.stats?.facts ?? 0} 条设定</small></span></label>)}<label className="choice-card"><input type="radio" name="world" checked={worldId === "new"} onChange={() => { chooseWorld("new"); }} /><span>新建世界</span></label></div>}</QueryState>{worldId === "new" ? <div className="panel"><Field label="世界名称"><TextInput value={newWorldName} onChange={setNewWorldName} placeholder="例如：长夜之后" maxLength={120} /></Field><Field label="世界描述" hint="选填，可描述时代、地点和背景。"><TextArea value={description} onChange={setDescription} placeholder="输入世界描述" rows={3} /></Field></div> : null}</> : null}
    {step === 2 ? <><h3>选择写法</h3><p className="wizard-lead">创建后可在剧本设置中修改。</p><div className="wizard-options"><label className="choice-card"><input type="radio" name="preset" checked={preset === "screenwriter"} onChange={() => { setPreset("screenwriter"); }} /><span>编剧写法<small>指定剧情方向，由角色推演。</small></span></label><label className="choice-card"><input type="radio" name="preset" disabled={!trpgEnabled} checked={preset === "trpg"} onChange={() => { setPreset("trpg"); }} /><span>跑团写法<small>{trpgEnabled ? "设置场景与障碍，由角色行动，按规则裁定结果。" : "当前工作空间未启用跑团写法。"}</small></span></label></div></> : null}
    {step === 3 ? <><h3>剧本与角色</h3><p className="wizard-lead">角色默认由 AI 扮演，创建后可切换为真人。</p><Field label="剧本名"><TextInput value={title} onChange={setTitle} placeholder="输入剧本名称" maxLength={120} /></Field>{worldId !== "new" ? <QueryState q={characters}>{(entities) => entities.length ? <fieldset><legend>选择登场角色</legend><MultiCheck options={entities.map((e) => ({ value: e.id, label: e.name }))} value={seatIds} onChange={setSeatIds} /></fieldset> : <p className="muted">暂无角色，请新建角色。</p>}</QueryState> : null}<Field label="新角色名称" hint="至少选择或新建一位角色，其他资料可在人物档案中编辑。"><TextInput value={newChar} onChange={setNewChar} placeholder="输入角色名称" maxLength={120} /></Field></> : null}
  </Dialog>;
}
