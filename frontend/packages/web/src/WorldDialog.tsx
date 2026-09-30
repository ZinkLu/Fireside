// 世界与剧本的管理：新建世界、编辑世界与角色档案、开一部新剧本（选模式与入席角色）。
// 首次运行之后，"我自己的世界"从这里开始（PRD §13.2：从零跑完一个 channel）。
import { CheckList, Dialog, Select, Tabs, TextArea, TextInput } from "@fireside/ui";
import { useCallback, useEffect, useState } from "react";

import { api } from "./api";
import type { WorldBundle } from "./api";
import type { CharacterProfile, Mode, World } from "./domain";

interface WorldDialogProps {
  open: boolean;
  initialWorldId: string;
  onClose: () => void;
  onOpenChannel: (channelId: string) => void;
  onChanged: () => void; // 世界 / 角色 / 剧本变了，让外层刷新
  onError: (message: string) => void;
}

const MODE_LABEL: Record<Mode, string> = { screenwriter: "编剧", trpg: "跑团" };

function CharacterEditor({
  profile,
  onSave,
  onDelete,
}: {
  profile: CharacterProfile;
  onSave: (name: string, persona: string) => void;
  onDelete: () => void;
}) {
  const [name, setName] = useState(profile.name);
  const [persona, setPersona] = useState(profile.persona);
  const dirty = name !== profile.name || persona !== profile.persona;
  return (
    <div className="character-editor">
      <TextInput value={name} onChange={setName} placeholder="名字" />
      <TextArea value={persona} onChange={setPersona} rows={2} placeholder="档案：身份、性格、秘密、说话方式" />
      <div className="row-actions">
        <button className="minor" onClick={onDelete}>
          删除
        </button>
        <button className="minor" disabled={!dirty || !name.trim()} onClick={() => onSave(name.trim(), persona.trim())}>
          保存
        </button>
      </div>
    </div>
  );
}

export function WorldDialog({ open, initialWorldId, onClose, onOpenChannel, onChanged, onError }: WorldDialogProps) {
  const [worlds, setWorlds] = useState<World[]>([]);
  const [worldId, setWorldId] = useState(initialWorldId);
  const [bundle, setBundle] = useState<WorldBundle | null>(null);
  const [worldName, setWorldName] = useState("");
  const [worldDesc, setWorldDesc] = useState("");
  const [newWorld, setNewWorld] = useState("");
  const [newChar, setNewChar] = useState({ name: "", persona: "" });
  const [newChannel, setNewChannel] = useState<{ name: string; mode: Mode; cast: string[] }>({
    name: "",
    mode: "screenwriter",
    cast: [],
  });

  const guard = (fn: () => Promise<void>) => () => {
    fn().catch((e: Error) => onError(e.message));
  };

  const load = useCallback(async (id: string) => {
    const [all, current] = await Promise.all([api.worlds(), id ? api.world(id) : Promise.resolve(null)]);
    setWorlds(all);
    setBundle(current);
    setWorldName(current?.world.name ?? "");
    setWorldDesc(current?.world.description ?? "");
    setNewChannel((c) => ({ ...c, cast: current?.characters.map((ch) => ch.id) ?? [] }));
  }, []);

  useEffect(() => {
    if (!open) return;
    setWorldId(initialWorldId);
    load(initialWorldId).catch((e: Error) => onError(e.message));
  }, [open, initialWorldId, load, onError]);

  const reload = async () => {
    await load(worldId);
    onChanged();
  };

  return (
    <Dialog open={open} title="世界与剧本" onClose={onClose} wide>
      <div className="world-toolbar">
        <Select
          value={worldId}
          options={worlds.map((w) => ({ value: w.id, label: w.name }))}
          onChange={(id) => {
            setWorldId(id);
            load(id).catch((e: Error) => onError(e.message));
          }}
        />
        <TextInput value={newWorld} onChange={setNewWorld} placeholder="新世界的名字" />
        <button
          className="minor"
          disabled={!newWorld.trim()}
          onClick={guard(async () => {
            const world = await api.createWorld(newWorld.trim(), "");
            setNewWorld("");
            setWorldId(world.id);
            await load(world.id);
            onChanged();
          })}
        >
          新建世界
        </button>
      </div>

      {bundle && (
        <>
          <section className="world-section">
            <h4>世界</h4>
            <TextInput value={worldName} onChange={setWorldName} placeholder="世界的名字" />
            <TextArea value={worldDesc} onChange={setWorldDesc} rows={2} placeholder="一段简介：时代、地点、基调" />
            <div className="row-actions">
              <button
                className="minor"
                disabled={worldName === bundle.world.name && worldDesc === bundle.world.description}
                onClick={guard(async () => {
                  await api.updateWorld(bundle.world.id, { name: worldName.trim(), description: worldDesc.trim() });
                  await reload();
                })}
              >
                保存
              </button>
            </div>
          </section>

          <section className="world-section">
            <h4>人物（{bundle.characters.length}）</h4>
            {bundle.characters.map((ch) => (
              <CharacterEditor
                key={`${ch.id}-${ch.name}-${ch.persona}`}
                profile={ch}
                onSave={(name, persona) => guard(async () => {
                  await api.updateCharacter(ch.id, { name, persona });
                  await reload();
                })()}
                onDelete={guard(async () => {
                  await api.deleteCharacter(ch.id);
                  await reload();
                })}
              />
            ))}
            <div className="character-editor new">
              <TextInput value={newChar.name} onChange={(name) => setNewChar((c) => ({ ...c, name }))} placeholder="新人物的名字" />
              <TextArea
                value={newChar.persona}
                onChange={(persona) => setNewChar((c) => ({ ...c, persona }))}
                rows={2}
                placeholder="档案：沿几条轴写清楚，免得几个人物说话一个样（身份 / 信条 / 秘密 / 说话方式）"
              />
              <div className="row-actions">
                <button
                  className="minor"
                  disabled={!newChar.name.trim()}
                  onClick={guard(async () => {
                    await api.createCharacter(bundle.world.id, newChar.name.trim(), newChar.persona.trim());
                    setNewChar({ name: "", persona: "" });
                    await reload();
                  })}
                >
                  添加人物
                </button>
              </div>
            </div>
          </section>

          <section className="world-section">
            <h4>剧本</h4>
            <ul className="channel-list">
              {bundle.channels.map((ch) => (
                <li key={ch.id}>
                  <span>
                    {ch.name} <span className="dim">· {MODE_LABEL[ch.mode]}</span>
                  </span>
                  <button className="minor" onClick={() => onOpenChannel(ch.id)}>
                    打开
                  </button>
                </li>
              ))}
            </ul>
            <div className="character-editor new">
              <div className="row">
                <TextInput
                  value={newChannel.name}
                  onChange={(name) => setNewChannel((c) => ({ ...c, name }))}
                  placeholder="新剧本的名字"
                />
                <Tabs
                  items={[
                    { value: "screenwriter", label: "编剧" },
                    { value: "trpg", label: "跑团" },
                  ]}
                  value={newChannel.mode}
                  onChange={(mode) => setNewChannel((c) => ({ ...c, mode: mode as Mode }))}
                />
              </div>
              <span className="dim">
                {newChannel.mode === "screenwriter"
                  ? "编剧：驱动席给目的地，导演私下给每个人提示；偏离是意外收获。"
                  : "跑团：驱动席给障碍、不给结局；有判定、有桌外；偏离是测试信号。"}
              </span>
              <span className="dim">入席的人物：</span>
              <CheckList
                options={bundle.characters.map((ch) => ({ value: ch.id, label: ch.name }))}
                values={newChannel.cast}
                onChange={(cast) => setNewChannel((c) => ({ ...c, cast }))}
              />
              <div className="row-actions">
                <button
                  className="minor"
                  disabled={!newChannel.name.trim() || newChannel.cast.length === 0}
                  onClick={guard(async () => {
                    const created = await api.createChannel(
                      bundle.world.id,
                      newChannel.name.trim(),
                      newChannel.mode,
                      newChannel.cast,
                    );
                    setNewChannel((c) => ({ ...c, name: "" }));
                    onChanged();
                    onOpenChannel(created.channel.id);
                  })}
                >
                  开这部剧本
                </button>
              </div>
            </div>
          </section>
        </>
      )}
    </Dialog>
  );
}
