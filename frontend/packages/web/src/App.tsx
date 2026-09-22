// Fireside 容器：状态 + API 调用 + 组合。展示组件一律来自 @fireside/ui（规则见其 README）。
import {
  ActBlock,
  BranchList,
  CUSTOM_MODEL,
  DirectionInput,
  FactList,
  ModelPicker,
  PromptDialog,
  Select,
  SummaryPanel,
} from "@fireside/ui";
import type { ActLine, ActSummaryView } from "@fireside/ui";
import { useCallback, useEffect, useMemo, useState } from "react";

import { api } from "./api";
import type { ActView, ChannelBundle, ModelsResponse, TimelineView } from "./api";
import type { Act, Fact, Message } from "./domain";

function download(name: string, data: unknown) {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

export default function App() {
  const [models, setModels] = useState<ModelsResponse | null>(null);
  const [model, setModel] = useState("");
  const [customModel, setCustomModel] = useState("");
  const [bundle, setBundle] = useState<ChannelBundle | null>(null);
  const [branchId, setBranchId] = useState("");
  const [tl, setTl] = useState<TimelineView | null>(null);
  const [facts, setFacts] = useState<Fact[]>([]);
  const [direction, setDirection] = useState("");
  const [rounds, setRounds] = useState(2);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [branchFrom, setBranchFrom] = useState<Act | null>(null);

  const nameOf = useMemo(() => {
    const map = new Map<string, string>();
    bundle?.characters.forEach((c) => map.set(c.id, c.name));
    return (id: string | null) => (id ? (map.get(id) ?? "？") : "旁白");
  }, [bundle]);

  const toLines = useCallback(
    (messages: Message[]): ActLine[] =>
      messages.map((m) => ({ id: m.id, speaker: nameOf(m.speaker_character_id), content: m.content })),
    [nameOf],
  );

  const effectiveModel = model === CUSTOM_MODEL ? customModel : model;

  const refreshBundle = useCallback(async (channelId?: string) => {
    const bundles = await api.channels();
    if (!bundles.length) return;
    const next = channelId ? (bundles.find((b) => b.channel.id === channelId) ?? bundles[0]) : bundles[0];
    setBundle(next);
    setBranchId((cur) =>
      next.branches.some((b) => b.id === cur) ? cur : (next.canon_branch_id ?? next.branches[0]?.id ?? ""),
    );
    setFacts(await api.facts(next.world.id));
  }, []);

  const refreshTimeline = useCallback(async (id: string) => {
    if (!id) return;
    setTl(await api.timeline(id));
  }, []);

  useEffect(() => {
    api
      .models()
      .then((m) => {
        setModels(m);
        setModel(m.default);
      })
      .catch((e: Error) => setError(e.message));
    refreshBundle().catch((e: Error) => setError(e.message));
  }, [refreshBundle]);

  useEffect(() => {
    refreshTimeline(branchId).catch((e: Error) => setError(e.message));
  }, [branchId, refreshTimeline]);

  const wrap = (fn: () => Promise<void>) => () => {
    setError("");
    fn().catch((e: Error) => setError(e.message));
  };

  const handleRun = wrap(async () => {
    if (!direction.trim() || !branchId) return;
    setRunning(true);
    try {
      await api.runAct(branchId, direction.trim(), effectiveModel, rounds);
      setDirection("");
      await refreshTimeline(branchId);
    } finally {
      setRunning(false);
    }
  });

  const handleCommit = (actId: string) =>
    wrap(async () => {
      await api.commitAct(branchId, actId);
      await refreshTimeline(branchId);
      if (bundle) await refreshBundle(bundle.channel.id);
    })();

  const handleDiscard = (actId: string) =>
    wrap(async () => {
      await api.discardAct(actId);
      await refreshTimeline(branchId);
    })();

  const handleCreateBranch = (act: Act, name: string) =>
    wrap(async () => {
      if (!bundle) return;
      setBranchFrom(null);
      const branch = await api.createBranch(bundle.channel.id, act.id, name);
      await refreshBundle(bundle.channel.id);
      setBranchId(branch.id);
    })();

  const acceptedIds = useMemo(() => new Set(facts.map((f) => f.id)), [facts]);

  const summarySource: ActView | null = tl?.draft ?? tl?.entries[tl.entries.length - 1] ?? null;
  const summaryView: ActSummaryView | null =
    summarySource?.act.summary != null
      ? {
          actNo: summarySource.act.no,
          attainment: summarySource.act.summary.attainment,
          deviations: summarySource.act.summary.deviations,
          candidates: summarySource.act.summary.fact_candidates.map((f) => ({
            id: f.id,
            statement: f.statement,
            accepted: acceptedIds.has(f.id),
          })),
        }
      : null;

  const worldFacts = facts.filter((f) => f.layer === "world");
  const channelFacts = facts.filter((f) => f.layer === "channel");

  if (!bundle) {
    return <main className="loading">{error ? `加载失败：${error}` : "加载中……"}</main>;
  }

  return (
    <div className="app">
      <header>
        <div>
          <h1>Fireside</h1>
          <span className="tagline">Take your seat, let the story simmer.</span>
          <span className="world-name">
            {bundle.world.name} · {bundle.channel.name}
          </span>
        </div>
        <div className="toolbar">
          <ModelPicker
            models={(models?.models ?? []).map((m) => ({
              id: m.id,
              label: m.label,
              configured: m.configured,
              keyEnv: m.key_env,
            }))}
            value={model}
            customValue={customModel}
            onChange={setModel}
            onCustomChange={setCustomModel}
          />
          <label>
            每幕轮数
            <Select
              value={String(rounds)}
              options={[1, 2, 3].map((n) => ({ value: String(n), label: String(n) }))}
              onChange={(v) => setRounds(Number(v))}
            />
          </label>
          <button onClick={wrap(async () => download("模组.json", await api.exportModule(bundle.world.id)))}>
            导出模组
          </button>
          <button onClick={wrap(async () => download("剧本.json", await api.exportScript(branchId)))}>
            导出剧本
          </button>
        </div>
      </header>

      {error && <div className="error">{error}</div>}

      <div className="layout">
        <aside className="sidebar">
          <section>
            <h2>平行线</h2>
            <BranchList
              branches={bundle.branches}
              activeId={branchId}
              canonId={bundle.canon_branch_id}
              onSelect={setBranchId}
              onSetCanon={(id) =>
                wrap(async () => {
                  await api.setCanon(id);
                  await refreshBundle(bundle.channel.id);
                })()
              }
            />
          </section>

          <section>
            <h2>设定 · 属于世界</h2>
            <FactList facts={worldFacts} />
            <h2>设定 · 只属于这次</h2>
            <FactList
              facts={channelFacts}
              actionLabel="收进世界"
              onAction={(id) =>
                wrap(async () => {
                  await api.promoteFact(id);
                  setFacts(await api.facts(bundle.world.id));
                })()
              }
            />
          </section>

          <section>
            <h2>席位</h2>
            <FactList
              facts={bundle.seats.map((s) => ({ id: s.id, statement: `${nameOf(s.character_id)}（Agent）` }))}
            />
          </section>
        </aside>

        <main className="screen">
          {tl?.entries.length === 0 && !tl.draft && (
            <p className="dim intro">这条线还没有内容。在下方给出第一幕的方向——写意图和目的地，不写台词。</p>
          )}
          {tl?.entries.map((entry) => (
            <ActBlock
              key={entry.act.id}
              no={entry.act.no}
              direction={entry.act.direction}
              lines={toLines(entry.messages)}
              footer={
                <button className="minor" onClick={() => setBranchFrom(entry.act)}>
                  从这里开平行线
                </button>
              }
            />
          ))}
          {tl?.draft && (
            <ActBlock
              no={tl.draft.act.no}
              direction={tl.draft.act.direction}
              lines={toLines(tl.draft.messages)}
              draft
              footer={
                <>
                  <button onClick={() => handleCommit(tl.draft!.act.id)}>这一幕定稿</button>
                  <button className="minor" onClick={() => handleDiscard(tl.draft!.act.id)}>
                    弃掉重来
                  </button>
                </>
              }
            />
          )}

          <DirectionInput
            value={direction}
            onChange={setDirection}
            onSubmit={handleRun}
            busy={running}
            blocked={!!tl?.draft}
          />
        </main>

        <aside className="summary">
          <h2>幕总结</h2>
          <SummaryPanel
            summary={summaryView}
            onAcceptCandidate={(id) =>
              wrap(async () => {
                if (!summarySource) return;
                await api.acceptFact(summarySource.act.id, id);
                setFacts(await api.facts(bundle.world.id));
              })()
            }
          />
        </aside>
      </div>

      <PromptDialog
        open={branchFrom !== null}
        title={branchFrom ? `从第 ${branchFrom.no} 幕开一条平行线` : ""}
        defaultValue={branchFrom ? `平行线 · 第${branchFrom.no}幕分岔` : ""}
        placeholder="给这条平行线取个名字"
        confirmLabel="开线"
        onConfirm={(name) => branchFrom && handleCreateBranch(branchFrom, name)}
        onCancel={() => setBranchFrom(null)}
      />
    </div>
  );
}
