// 左栏：平行线、这条线上的设定（属于世界 / 只属于这条线 / 别的平行线上 / 已不再成立）、席位。
import { BranchList, FactList, SeatList, TextInput, Toggle } from "@fireside/ui";
import type { FactItem } from "@fireside/ui";
import { useState } from "react";

import { api } from "./api";
import type { BranchFactsView, ChannelBundle } from "./api";
import type { Fact } from "./domain";

interface SidebarProps {
  bundle: ChannelBundle;
  branchId: string;
  facts: BranchFactsView | null;
  /** 角色视图的角色 id；非空时只显示众所周知的设定、不给任何编辑动作（P3：人占席位也受同样的可见性约束） */
  viewer: string;
  nameOf: (id: string | null | undefined) => string;
  onSelectBranch: (id: string) => void;
  onError: (message: string) => void;
  onChanged: () => Promise<void>;
}

export function Sidebar({ bundle, branchId, facts, viewer, nameOf, onSelectBranch, onError, onChanged }: SidebarProps) {
  const [newFact, setNewFact] = useState("");
  const [newSecret, setNewSecret] = useState(false);

  const act = (fn: () => Promise<unknown>) => () => {
    fn()
      .then(onChanged)
      .catch((e: Error) => onError(e.message));
  };

  const worldFact = (f: Fact): FactItem => ({
    id: f.id,
    statement: f.statement,
    tag: f.secret ? "仅作者可见" : undefined,
    actions: [
      {
        label: f.secret ? "设为众所周知" : "设为仅作者可见",
        onClick: act(() => api.updateFact(f.id, { secret: !f.secret })),
      },
      ...(f.born_act_id === null ? [{ label: "删除", onClick: act(() => api.deleteFact(f.id)) }] : []),
    ],
  });

  const effective = facts?.effective ?? [];
  const worldFacts = effective.filter((f) => f.layer === "world");
  const lineFacts = effective.filter((f) => f.layer === "channel");
  const createFact = act(async () => {
    if (!newFact.trim()) return;
    await api.createFact(bundle.world.id, newFact.trim(), newSecret);
    setNewFact("");
  });

  const seated = new Set(bundle.seats.map((s) => s.character_id));
  const trpg = bundle.channel.mode === "trpg";

  if (viewer) {
    return (
      <aside className="sidebar">
        <section>
          <h2>平行线</h2>
          <BranchList
            branches={bundle.branches}
            activeId={branchId}
            canonId={bundle.canon_branch_id}
            onSelect={onSelectBranch}
          />
        </section>
        <section>
          <h2>设定 · 众所周知</h2>
          <FactList
            facts={worldFacts.filter((f) => !f.secret).map((f) => ({ id: f.id, statement: f.statement }))}
          />
          <p className="dim hint">
            {nameOf(viewer)}知道的其余事情，来自自己的档案与亲历的场景——都在中间的记录里。
          </p>
        </section>
      </aside>
    );
  }

  return (
    <aside className="sidebar">
      <section>
        <h2>平行线</h2>
        <BranchList
          branches={bundle.branches}
          activeId={branchId}
          canonId={bundle.canon_branch_id}
          onSelect={onSelectBranch}
          onSetCanon={(id) => act(() => api.setCanon(id))()}
        />
      </section>

      <section>
        <h2>设定 · 属于世界</h2>
        <FactList facts={worldFacts.map(worldFact)} />
        <div className="fact-add">
          <TextInput value={newFact} onChange={setNewFact} onEnter={createFact} placeholder="写下一条世界设定" />
          <button className="minor" onClick={createFact} disabled={!newFact.trim()}>
            写入
          </button>
        </div>
        <Toggle checked={newSecret} onChange={setNewSecret} label="仅作者可见（角色不知道）" />

        <h2>设定 · 只属于这条线</h2>
        <FactList
          facts={lineFacts.map((f) => ({
            id: f.id,
            statement: f.statement,
            actions: [{ label: "收进世界", onClick: act(() => api.promoteFact(f.id)) }],
          }))}
        />

        {(facts?.elsewhere.length ?? 0) > 0 && (
          <>
            <h2>设定 · 别的平行线上</h2>
            <FactList
              facts={(facts?.elsewhere ?? []).map((f) => ({
                id: f.id,
                statement: f.statement,
                actions: [{ label: "带到这条线", onClick: act(() => api.cherryPick(branchId, f.id)) }],
              }))}
            />
          </>
        )}

        {(facts?.terminated.length ?? 0) > 0 && (
          <>
            <h2>设定 · 在这条线上已不再成立</h2>
            <FactList facts={(facts?.terminated ?? []).map((f) => ({ id: f.id, statement: f.statement, muted: true }))} />
          </>
        )}
      </section>

      <section>
        <h2>席位</h2>
        <SeatList
          seats={bundle.seats
            .filter((s) => !s.is_driver)
            .map((s) => ({
              id: s.id,
              name: nameOf(s.character_id),
              human: s.occupant === "human",
              persona: s.player_persona,
            }))}
          personas={trpg ? bundle.player_personas : undefined}
          onToggleHuman={(id) => {
            const seat = bundle.seats.find((s) => s.id === id);
            if (seat) act(() => api.updateSeat(id, { occupant: seat.occupant === "human" ? "agent" : "human" }))();
          }}
          onPersona={(id, persona) => act(() => api.updateSeat(id, { player_persona: persona }))()}
          onRemove={(id) => act(() => api.deleteSeat(id))()}
          addable={bundle.characters.filter((c) => !seated.has(c.id)).map((c) => ({ id: c.id, name: c.name }))}
          onAdd={(cid) => act(() => api.addSeat(bundle.channel.id, cid))()}
        />
        <p className="dim hint">"人"的席位轮到时会停下来等你写；换成 Agent 就由模型来演。</p>
      </section>
    </aside>
  );
}
