// 新故事向导：选世界 → 选写法 → 摆席位 → POST /channels。
import type { Channel, Entity, World } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Button, Dialog, Field, MultiCheck, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useNavigate } from "react-router";
import { useEntities, useWorlds } from "../entities/world";
import { usePolicy } from "../entities/settings";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";

export function NewStoryWizard({ open, onClose, presetWorldId }: { open: boolean; onClose: () => void; presetWorldId?: string }) {
  const c = useClient();
  const nav = useNavigate();
  const worlds = useWorlds().data ?? [];
  const policy = usePolicy().data;
  const [step, setStep] = useState(1);
  const [worldId, setWorldId] = useState(presetWorldId ?? "");
  const [newWorldName, setNewWorldName] = useState("");
  const [preset, setPreset] = useState<"screenwriter" | "trpg">("screenwriter");
  const [title, setTitle] = useState("");
  const [seatIds, setSeatIds] = useState<string[]>([]);
  const [newChar, setNewChar] = useState("");
  const characters = useEntities(worldId && worldId !== "new" ? worldId : undefined, "character").data ?? [];
  const trpgEnabled = policy?.trpg_enabled !== false;

  const create = useAction(
    async () => {
      let wid = worldId;
      if (wid === "new") wid = (await c.POST<World>("/worlds", { body: { name: newWorldName } })).id;
      const ids = [...seatIds];
      if (newChar.trim()) {
        const ent = await c.POST<Entity>(`/worlds/${wid}/entities`, { body: { kind: "character", name: newChar.trim() } });
        ids.push(ent.id);
      }
      return c.POST<Channel>("/channels", {
        body: {
          world_id: wid,
          title: title || "未命名的剧本",
          preset,
          seats: ids.map((entity_id) => ({ entity_id, occupant: { kind: "agent" } })),
        },
      });
    },
    {
      invalidate: [["channels"], qk.worlds()],
      onSuccess: (ch) => {
        onClose();
        void nav(`/channels/${ch.id}`);
      },
    },
  );

  const canNext = step === 1 ? Boolean(worldId && (worldId !== "new" || newWorldName.trim())) : true;
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={`新故事 · 第${["一", "二", "三"][step - 1]}步`}
      footer={
        <>
          <Button disabled={step === 1} onClick={() => { setStep(step - 1); }}>上一步</Button>{" "}
          {step < 3 ? (
            <Button disabledReason={canNext ? undefined : "先选一个世界"} onClick={() => { setStep(step + 1); }}>下一步</Button>
          ) : (
            <Button loading={create.isPending} onClick={() => { create.mutate(); }}>开局</Button>
          )}
          <p><small>世界是长期的家当，剧本只是一次演出。</small></p>
        </>
      }
    >
      {step === 1 ? (
        <fieldset>
          <legend>一 · 选世界</legend>
          {worlds.map((w) => (
            <div key={w.id}>
              <label>
                <input type="radio" name="world" checked={worldId === w.id} onChange={() => { setWorldId(w.id); }} /> {w.name}
              </label>
            </div>
          ))}
          <div>
            <label>
              <input type="radio" name="world" checked={worldId === "new"} onChange={() => { setWorldId("new"); }} /> 新建空白世界
            </label>{" "}
            {worldId === "new" ? <TextInput value={newWorldName} onChange={setNewWorldName} placeholder="世界的名字" /> : null}
          </div>
        </fieldset>
      ) : null}
      {step === 2 ? (
        <fieldset>
          <legend>二 · 选{terms.mode}</legend>
          <label>
            <input type="radio" name="preset" checked={preset === "screenwriter"} onChange={() => { setPreset("screenwriter"); }} /> 编剧：你给目的地，偏离是意外收获
          </label>
          <br />
          <label>
            <input type="radio" name="preset" disabled={!trpgEnabled} checked={preset === "trpg"} onChange={() => { setPreset("trpg"); }} /> 跑团：你给障碍，角色不听话才测得出模组{trpgEnabled ? "" : "（后续）"}
          </label>
        </fieldset>
      ) : null}
      {step === 3 ? (
        <fieldset>
          <legend>三 · 摆{terms.seat}</legend>
          <Field label="剧本名">
            <TextInput value={title} onChange={setTitle} />
          </Field>
          <MultiCheck options={characters.map((e) => ({ value: e.id, label: e.name }))} value={seatIds} onChange={setSeatIds} />
          <Field label="＋ 新角色">
            <TextInput value={newChar} onChange={setNewChar} placeholder="名字" />
          </Field>
          {seatIds.length === 0 && !newChar ? <p><small>至少留一个席位给角色，戏才演得起来</small></p> : null}
          <p><small>全部先由 Agent 演，开局后随时换人。</small></p>
        </fieldset>
      ) : null}
    </Dialog>
  );
}
