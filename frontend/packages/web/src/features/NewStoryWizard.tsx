import type { Channel, Entity, World } from "@fireside/api-client";
import { Button, Dialog, Field, MultiCheck, RadioGroup, Select, TextArea, TextInput } from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { useEntities, useWorlds } from "../entities/world";
import { usePolicy } from "../entities/settings";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { Icon } from "../shared/ui/Icon";
import { QueryState } from "../shared/ui/QueryState";
import { useThemeTemplates } from "./themes/queries";

export function NewStoryWizard({ open, onClose, presetWorldId }: { open: boolean; onClose: () => void; presetWorldId?: string }) {
  const c = useClient();
  const nav = useNavigate();
  const qc = useQueryClient();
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
  const [themeTemplateId, setThemeTemplateId] = useState("");
  const themeTemplates = useThemeTemplates(step === 3);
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
    return c.POST<Channel>("/channels", { body: { world_id: wid, title: title.trim(), preset, theme_template_id: themeTemplateId || null, seats: ids.map((entity_id) => ({ entity_id, occupant: { kind: "agent" } })) } });
  }, {
    invalidate: [["channels"], qk.worlds(), ["world"]],
    onSuccess: (ch) => { onClose(); void nav(`/channels/${ch.id}`); },
    // A world created before a later step failed must appear in the list, so going back shows it selected.
    onError: () => { void qc.invalidateQueries({ queryKey: qk.worlds() }); return false; },
  });
  const canNext = Boolean(worldId && (worldId !== "new" || newWorldName.trim()));
  const ready = Boolean(title.trim() && (seatIds.length || newChar.trim()));
  return <Dialog open={open} onClose={() => { if (!create.isPending) onClose(); }} title="新建剧本" footer={<><Button disabled={step === 1 || create.isPending} onClick={() => { setStep(step - 1); }}>上一步</Button>{step < 3 ? <Button className="button-primary" disabledReason={canNext ? undefined : "先选择一个世界，或为新世界取名"} onClick={() => { setStep(step + 1); }}>下一步<Icon name="arrow" size={15} /></Button> : <Button className="button-primary" loading={create.isPending} disabledReason={ready ? undefined : "请填写剧本名，并选择或新建至少一位角色"} onClick={() => { create.mutate(); }}>创建剧本<Icon name="arrow" size={15} /></Button>}</>}>
    <div className="wizard-steps" aria-label={`第${String(step)}步，共3步`}>{["选择世界", "选择模式", "剧本与角色"].map((label, i) => <div className={`wizard-step${step >= i + 1 ? " active" : ""}`} key={label} aria-current={step === i + 1 ? "step" : undefined}><span>{i + 1}</span>{label}</div>)}</div>
    {step === 1 ? <><QueryState q={worlds}>{(ws) => <RadioGroup className="wizard-options" optionClassName="choice-card" aria-label="选择世界" value={worldId} onChange={chooseWorld} options={[...ws.map((w) => ({ value: w.id, label: <>{w.name}<small>{w.stats?.characters ?? 0} 位角色 · {w.stats?.facts ?? 0} 条设定</small></> })), { value: "new", label: "新建世界" }]} />}</QueryState>{worldId === "new" ? <div><Field label="世界名称"><TextInput value={newWorldName} onChange={setNewWorldName} placeholder="例如：长夜之后" maxLength={120} /></Field><Field label="世界描述" hint="选填，可描述时代、地点和背景。"><TextArea value={description} onChange={setDescription} placeholder="输入世界描述" rows={3} /></Field></div> : null}</> : null}
    {step === 2 ? <><p className="wizard-lead">创建后可在剧本设置中修改。</p><RadioGroup className="wizard-options" optionClassName="choice-card" aria-label="选择模式" value={preset} onChange={setPreset} options={[{ value: "screenwriter", label: <>编剧模式<small>指定剧情方向，由角色推演。</small></> }, { value: "trpg", disabled: !trpgEnabled, label: <>跑团模式<small>{trpgEnabled ? "设置场景与障碍，由角色行动，按规则裁定结果。" : "当前工作空间未启用跑团模式。"}</small></> }]} /></> : null}
    {step === 3 ? <><p className="wizard-lead">角色默认由 AI 扮演，创建后可切换为真人。</p><Field label="剧本名"><TextInput value={title} onChange={setTitle} placeholder="输入剧本名称" maxLength={120} /></Field>{worldId !== "new" ? <QueryState q={characters}>{(entities) => entities.length ? <fieldset><legend>选择登场角色</legend><MultiCheck options={entities.map((e) => ({ value: e.id, label: e.name }))} value={seatIds} onChange={setSeatIds} /></fieldset> : <p className="muted">暂无角色，请新建角色。</p>}</QueryState> : null}<Field label="新角色名称" hint="至少选择或新建一位角色，其他资料可在人物档案中编辑。"><TextInput value={newChar} onChange={setNewChar} placeholder="输入角色名称" maxLength={120} /></Field><Field label="故事主题" hint="自动生成会根据故事名称与世界背景设置配色和背景，创建后可在剧本设置中微调。"><Select value={themeTemplateId} options={[{ value: "", label: "根据故事自动生成" }, ...(themeTemplates.data ?? []).map((template) => ({ value: template.id, label: template.name }))]} onChange={setThemeTemplateId} /></Field>{themeTemplates.isError ? <small className="muted">共享模板暂时无法加载。仍可自动生成故事主题。<Button onClick={() => { void themeTemplates.refetch(); }}>重试</Button></small> : null}</> : null}
  </Dialog>;
}
