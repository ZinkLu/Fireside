// Fireside 容器：状态 + API 调用 + 组合。展示组件一律来自 @fireside/ui（规则见其 README）。
import {
  ActBlock,
  CUSTOM_MODEL,
  DirectionInput,
  MenuButton,
  ModelPicker,
  PromptDialog,
  ReminderList,
  Select,
  TextArea,
  Toggle,
  TurnInput,
  ViewBanner,
} from "@fireside/ui";
import { useCallback, useEffect, useMemo, useState } from "react";

import { api } from "./api";
import type { ActView, BranchFactsView, ChannelBundle, ExportFormat, ModelsResponse, TimelineView } from "./api";
import type { Act, DiagnosisReport, Reminder } from "./domain";
import { usageText } from "./format";
import { RightPanel } from "./RightPanel";
import { toScenes, whereOf } from "./scenes";
import { SegmentDialog } from "./SegmentDialog";
import type { SegmentChoice } from "./SegmentDialog";
import { Sidebar } from "./Sidebar";
import { WorldDialog } from "./WorldDialog";

function downloadBlob(name: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

const bornText = (r: Reminder) => (r.born_act_no === 0 ? "世界设定" : `第 ${r.born_act_no} 幕确立`);

export default function App() {
  const [models, setModels] = useState<ModelsResponse | null>(null);
  const [model, setModel] = useState("");
  const [customModel, setCustomModel] = useState("");
  const [rounds, setRounds] = useState(2);

  const [bundles, setBundles] = useState<ChannelBundle[]>([]);
  const [channelId, setChannelId] = useState("");
  const [branchId, setBranchId] = useState("");
  const [viewer, setViewer] = useState(""); // "" = 作者视图
  const [tl, setTl] = useState<TimelineView | null>(null);
  const [facts, setFacts] = useState<BranchFactsView | null>(null);
  const [report, setReport] = useState<DiagnosisReport | null>(null);
  const [reminders, setReminders] = useState<Reminder[]>([]);

  const [direction, setDirection] = useState("");
  const [narrate, setNarrate] = useState(true);
  const [autoDirect, setAutoDirect] = useState(true);
  const [showNotes, setShowNotes] = useState(false);
  const [notes, setNotes] = useState<Record<string, string>>({});

  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [branchFrom, setBranchFrom] = useState<Act | null>(null);
  const [segmentKind, setSegmentKind] = useState<"public" | "private" | null>(null);
  const [narrationOpen, setNarrationOpen] = useState(false);
  const [worldOpen, setWorldOpen] = useState(false);

  const bundle = bundles.find((b) => b.channel.id === channelId) ?? null;
  const trpg = bundle?.channel.mode === "trpg";
  const effectiveModel = model === CUSTOM_MODEL ? customModel : model;

  const nameOf = useMemo(() => {
    const map = new Map<string, string>();
    bundle?.characters.forEach((c) => map.set(c.id, c.name));
    return (id: string | null | undefined) => (id ? (map.get(id) ?? "？") : "旁白");
  }, [bundle]);

  const cast = useMemo(
    () => (bundle?.seats ?? []).filter((s) => !s.is_driver).map((s) => ({ id: s.character_id, name: nameOf(s.character_id) })),
    [bundle, nameOf],
  );

  // ---- 数据加载 ----

  const refreshBundles = useCallback(async (preferChannel?: string) => {
    const all = await api.channels();
    setBundles(all);
    setChannelId((cur) => {
      const want = preferChannel ?? cur;
      return all.some((b) => b.channel.id === want) ? want : (all[0]?.channel.id ?? "");
    });
  }, []);

  useEffect(() => {
    if (!bundle) return;
    setBranchId((cur) =>
      bundle.branches.some((b) => b.id === cur) ? cur : (bundle.canon_branch_id ?? bundle.branches[0]?.id ?? ""),
    );
    setViewer((v) => (bundle.seats.some((s) => s.character_id === v) ? v : ""));
  }, [bundle]);

  // 一条线的公屏、设定、诊断、提醒一起刷新：它们都取决于所在的平行线
  const refreshLine = useCallback(async (id: string, as: string) => {
    if (!id) return;
    const [timeline, branchFacts, diagnosis, rem] = await Promise.all([
      api.timeline(id, as || undefined),
      api.branchFacts(id),
      api.diagnosis(id),
      api.reminders(id),
    ]);
    setTl(timeline);
    setFacts(branchFacts);
    setReport(diagnosis);
    setReminders(rem);
  }, []);

  const refresh = useCallback(() => refreshLine(branchId, viewer), [refreshLine, branchId, viewer]);

  useEffect(() => {
    api
      .models()
      .then((m) => {
        setModels(m);
        setModel(m.models.some((x) => x.id === m.default) ? m.default : CUSTOM_MODEL);
        if (!m.models.some((x) => x.id === m.default)) setCustomModel(m.default);
      })
      .catch((e: Error) => setError(e.message));
    refreshBundles().catch((e: Error) => setError(e.message));
  }, [refreshBundles]);

  useEffect(() => {
    refresh().catch((e: Error) => setError(e.message));
  }, [refresh]);

  const wrap = (fn: () => Promise<void>) => () => {
    setError("");
    fn().catch((e: Error) => setError(e.message));
  };

  // 调模型的动作：推演中锁住输入，结束（成功或失败）都刷新这条线
  const run = (fn: () => Promise<unknown>) =>
    wrap(async () => {
      setRunning(true);
      try {
        await fn();
      } finally {
        setRunning(false);
        await refresh();
      }
    })();

  // ---- 推演 ----

  const draft = tl?.draft ?? null;
  const awaiting = draft?.act.awaiting ?? null;

  const handleRun = () =>
    run(async () => {
      if (!direction.trim() || !branchId) return;
      await api.runAct(branchId, {
        direction: direction.trim(),
        model: effectiveModel,
        rounds,
        narrate,
        director_notes: showNotes ? notes : {},
        auto_direct: autoDirect,
      });
      setDirection("");
      setNotes({});
    });

  const handleSegment = (choice: SegmentChoice) => {
    if (!draft) return;
    setSegmentKind(null);
    run(() =>
      api.addSegment(draft.act.id, {
        kind: choice.kind,
        model: effectiveModel,
        rounds: choice.rounds,
        member_ids: choice.memberIds,
        location: choice.location,
        setup: choice.setup,
        narration: choice.narration,
        narrate: choice.narrate,
      }),
    );
  };

  const exportTo = (kind: "module" | "script", format: ExportFormat) =>
    wrap(async () => {
      if (!bundle) return;
      const id = kind === "module" ? bundle.world.id : branchId;
      const url = api.exportUrl(kind, id, format);
      if (format === "html") {
        window.open(url, "_blank");
        return;
      }
      const res = await fetch(url);
      if (!res.ok) throw new Error("导出失败");
      const base = kind === "module" ? `${bundle.world.name}·模组` : `${bundle.channel.name}·${tl?.branch.name ?? "剧本"}`;
      downloadBlob(`${base}.${format}`, await res.blob());
    });

  if (!bundle) {
    return <main className="loading">{error ? `加载失败：${error}` : "加载中……"}</main>;
  }

  const viewerName = viewer ? nameOf(viewer) : "";
  const directionLabel = trpg ? "障碍" : "方向";

  const actBlock = (view: ActView, isDraft: boolean) => (
    <ActBlock
      key={view.act.id}
      no={view.act.no}
      direction={view.act.direction}
      directionLabel={directionLabel}
      scenes={toScenes(view, nameOf, viewer || null)}
      draft={isDraft}
      busy={view.busy || (isDraft && running)}
      meta={viewer ? undefined : usageText(view.act.usage)}
      footer={
        viewer ? undefined : isDraft ? (
          !awaiting && (
            <>
              <button onClick={wrap(async () => {
                await api.commitAct(branchId, view.act.id);
                await refreshBundles(channelId);
                await refresh();
              })} disabled={running}>
                这一幕定稿
              </button>
              <button className="minor" onClick={() => setSegmentKind("public")} disabled={running}>
                再推一段公屏
              </button>
              {cast.length >= 2 && (
                <button className="minor" onClick={() => setSegmentKind("private")} disabled={running}>
                  开一段私下场景
                </button>
              )}
              <button className="minor" onClick={() => setNarrationOpen(true)} disabled={running}>
                插一句旁白
              </button>
              <button
                className="minor"
                onClick={wrap(async () => {
                  await api.discardAct(view.act.id);
                  await refresh();
                })}
                disabled={running}
              >
                弃掉重来
              </button>
            </>
          )
        ) : (
          <button className="minor" onClick={() => setBranchFrom(view.act)}>
            从这里开平行线
          </button>
        )
      }
    />
  );

  return (
    <div className="app">
      <header>
        <div className="brand">
          <h1>Fireside</h1>
          <span className="tagline">Take your seat, let the story simmer.</span>
          <Select
            value={channelId}
            options={bundles.map((b) => ({
              value: b.channel.id,
              label: `${b.world.name} · ${b.channel.name}`,
              hint: b.channel.mode === "trpg" ? "跑团" : "编剧",
            }))}
            onChange={(id) => {
              setChannelId(id);
              setViewer("");
            }}
          />
          <button className="minor" onClick={() => setWorldOpen(true)}>
            世界与剧本
          </button>
        </div>
        <div className="toolbar">
          <label>
            视角
            <Select
              value={viewer}
              options={[{ value: "", label: "作者（全知）" }, ...cast.map((c) => ({ value: c.id, label: c.name }))]}
              onChange={setViewer}
            />
          </label>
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
              options={[1, 2, 3, 4].map((n) => ({ value: String(n), label: String(n) }))}
              onChange={(v) => setRounds(Number(v))}
            />
          </label>
          <MenuButton
            label="导出"
            groups={[
              {
                title: `剧本 · ${tl?.branch.name ?? ""}（已定稿的幕）`,
                items: [
                  { label: "打印版", hint: "浏览器里存成 PDF", onSelect: exportTo("script", "html") },
                  { label: "Markdown", onSelect: exportTo("script", "md") },
                  { label: "JSON", hint: "可交换格式", onSelect: exportTo("script", "json") },
                ],
              },
              {
                title: `模组 · ${bundle.world.name}（属于世界的设定）`,
                items: [
                  { label: "打印版", hint: "浏览器里存成 PDF", onSelect: exportTo("module", "html") },
                  { label: "Markdown", onSelect: exportTo("module", "md") },
                  { label: "JSON", hint: "可交换格式", onSelect: exportTo("module", "json") },
                ],
              },
            ]}
          />
        </div>
      </header>

      {viewer && <ViewBanner characterName={viewerName} onExit={() => setViewer("")} />}
      {error && (
        <div className="error" onClick={() => setError("")}>
          {error}
        </div>
      )}

      <div className="layout">
        <Sidebar
          bundle={bundle}
          branchId={branchId}
          facts={facts}
          viewer={viewer}
          nameOf={nameOf}
          onSelectBranch={setBranchId}
          onError={setError}
          onChanged={async () => {
            await refreshBundles(channelId);
            await refresh();
          }}
        />

        <main className="screen">
          {tl?.entries.length === 0 && !draft && (
            <p className="dim intro">
              {viewer
                ? "这条线还没有内容。"
                : trpg
                  ? "这一桌还没开始。在下方写下第一个障碍——给处境与阻碍，不给结局。"
                  : "这条线还没有内容。在下方给出第一幕的方向——写意图和目的地，不写台词。"}
            </p>
          )}
          {tl?.entries.map((entry) => actBlock(entry, false))}
          {draft && actBlock(draft, true)}

          {awaiting && awaiting.character_id && (!viewer || viewer === awaiting.character_id) && (
            <TurnInput
              key={`${draft?.act.id}-${draft?.messages.length}`}
              who={nameOf(awaiting.character_id)}
              where={draft ? whereOf(draft, awaiting.channel_id, awaiting.character_id, nameOf) : ""}
              trpg={trpg}
              busy={running}
              onPeek={viewer ? undefined : () => setViewer(awaiting.character_id ?? "")}
              onSubmit={(turn) =>
                draft &&
                run(() => api.submitTurn(draft.act.id, { character_id: awaiting.character_id ?? "", ...turn }))
              }
            />
          )}

          {!viewer && (
            <>
              {!draft && (
                <ReminderList
                  items={reminders.map((r) => ({ id: r.fact.id, text: r.fact.statement, source: bornText(r) }))}
                />
              )}
              <DirectionInput
                value={direction}
                onChange={setDirection}
                onSubmit={handleRun}
                busy={running}
                blocked={!!draft}
                submitLabel={trpg ? "开这一幕" : "推这一幕"}
                placeholder={
                  trpg
                    ? "这一幕的障碍：给处境与阻碍，不给结局。例：渡口的门由两个守卫把着，天亮前必须过河；说服难度 15。"
                    : undefined
                }
              >
                {!trpg && (
                  <div className="option-row">
                    <Toggle checked={narrate} onChange={setNarrate} label="开场旁白" />
                    <Toggle checked={autoDirect} onChange={setAutoDirect} label="导演助手给每个人私下提示" />
                    <Toggle checked={showNotes} onChange={setShowNotes} label="我来亲笔写提示" />
                  </div>
                )}
                {!trpg && showNotes && (
                  <div className="notes-grid">
                    {cast.map((c) => (
                      <label key={c.id}>
                        <span>给{c.name}（只有这个角色看得见）</span>
                        <TextArea
                          value={notes[c.id] ?? ""}
                          onChange={(v) => setNotes((n) => ({ ...n, [c.id]: v }))}
                          rows={2}
                          placeholder={autoDirect ? "留空则由导演助手补" : "留空则不给提示"}
                        />
                      </label>
                    ))}
                  </div>
                )}
                {trpg && <span className="dim">跑团不设导演提示：障碍经旁白交给玩家，结果交给判定。</span>}
              </DirectionInput>
            </>
          )}
        </main>

        <RightPanel
          bundle={bundle}
          branchId={branchId}
          timeline={tl}
          facts={facts}
          report={report}
          viewer={viewer}
          model={effectiveModel}
          onError={setError}
          onChanged={refresh}
        />
      </div>

      <PromptDialog
        open={branchFrom !== null}
        title={branchFrom ? `从第 ${branchFrom.no} 幕开一条平行线` : ""}
        defaultValue={branchFrom ? `平行线 · 第${branchFrom.no}幕分岔` : ""}
        placeholder="给这条平行线取个名字"
        confirmLabel="开线"
        onConfirm={(name) =>
          branchFrom &&
          wrap(async () => {
            setBranchFrom(null);
            const branch = await api.createBranch(bundle.channel.id, branchFrom.id, name);
            await refreshBundles(channelId);
            setBranchId(branch.id);
          })()
        }
        onCancel={() => setBranchFrom(null)}
      />
      <PromptDialog
        open={narrationOpen}
        title="插一句旁白（公屏上所有人都看得见）"
        placeholder="门外传来马蹄声。"
        confirmLabel="写上"
        onConfirm={(content) =>
          draft &&
          wrap(async () => {
            setNarrationOpen(false);
            await api.addNarration(draft.act.id, content);
            await refresh();
          })()
        }
        onCancel={() => setNarrationOpen(false)}
      />
      <SegmentDialog
        kind={segmentKind}
        branchId={branchId}
        cast={cast}
        onConfirm={handleSegment}
        onClose={() => setSegmentKind(null)}
      />
      <WorldDialog
        open={worldOpen}
        initialWorldId={bundle.world.id}
        onClose={() => setWorldOpen(false)}
        onOpenChannel={(id) => {
          setWorldOpen(false);
          refreshBundles(id).catch((e: Error) => setError(e.message));
          setViewer("");
        }}
        onChanged={() => refreshBundles(channelId).catch((e: Error) => setError(e.message))}
        onError={setError}
      />
    </div>
  );
}
