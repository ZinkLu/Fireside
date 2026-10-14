import { isFullActDetail } from "@fireside/api-client";
import { actDepthLabel, terms } from "@fireside/domain";
import { Button, Collapsible, Select } from "@fireside/ui";
import { useId, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useActDetail, useChannel } from "../entities/channel";
import { useSeatNames, useStageModel } from "../entities/stage";
import { QueryState } from "../shared/ui/QueryState";
import { Icon } from "../shared/ui/Icon";
import { useChannelScope } from "../shared/view/channelScope";
import { DriverTray } from "../widgets/stage/DriverTray";
import { HandTray } from "../widgets/stage/HandTray";
import { OpenActForm } from "../widgets/stage/OpenActForm";
import { ScriptPaper } from "../widgets/stage/ScriptPaper";
import { CharacterInspector } from "../widgets/stage/CharacterInspector";
import { AnnotationsPanel } from "../widgets/stage/AnnotationsPanel";
import { ScenePlate } from "../widgets/stage/ScenePlate";
import { selectedStageAct } from "../widgets/stage/stageSelection";
import { STORY_MODULES } from "../shared/modules";
import "../widgets/stage/creative.css";
import "../widgets/stage/stageWorkspace.css";

export function StagePage() {
  const { channelId } = useChannelScope();
  const [params, setParams] = useSearchParams();
  const model = useStageModel();
  const [contextOpen, setContextOpen] = useState(() => window.matchMedia("(min-width: 1280px)").matches);
  const [selectedSeatId, setSelectedSeatId] = useState<string | null>(null);
  const [nextActDisclosure, setNextActDisclosure] = useState<{ context: string; open: boolean } | null>(null);
  const contextId = useId();
  const composerId = useId();
  const channel = useChannel(channelId).data;
  const { seats, nameOf, seatName } = useSeatNames(channelId);
  const selectedAct = selectedStageAct(model.screen.data, params.get("act") ?? model.currentActId);
  const selectedActId = selectedAct?.id ?? null;
  const viewingHistory = Boolean(selectedActId && selectedActId !== model.screen.data?.acts.at(-1)?.act.id);
  const nextActContext = `${model.branchId ?? ""}:${model.screen.data?.acts.at(-1)?.act.id ?? ""}`;
  const nextActOpen = nextActDisclosure?.context === nextActContext ? nextActDisclosure.open : model.screen.data?.acts.length === 0;
  const canOpenAct = model.isAuthor && !viewingHistory && !model.draftActId && Boolean(model.branchId) && model.screen.isSuccess;
  const detailQ = useActDetail(selectedActId);
  const detail = detailQ.data;
  const full = detail && isFullActDetail(detail) ? detail : undefined;
  const currentBlock = model.screen.data?.acts.find((b) => b.act.id === detail?.act.id);
  const subIds = [...new Set((currentBlock?.events ?? []).map((e) => e.sub_channel_id).filter(Boolean) as string[])];
  const tl = model.timeline.data;
  const characters = seats.filter((seat) => seat.role === "character");
  const visibleActs = model.screen.data?.acts ?? [];
  const revealTools = (id: string) => {
    if (window.matchMedia("(max-width: 1279px)").matches) requestAnimationFrame(() => { document.getElementById(id)?.scrollIntoView({ block: "start" }); });
  };
  const inspectSeat = (id: string, actId: string) => {
    if (actId !== selectedActId) {
      const next = new URLSearchParams(params);
      next.set("act", actId);
      if (model.branchId) next.set("branch", model.branchId);
      setParams(next);
    }
    setSelectedSeatId(id);
    setContextOpen(true);
    revealTools(contextId);
  };

  if (model.isAuthor && (!tl || !model.branch)) return <main className="creative-page stage-page"><header className="page-header"><h1>{channel?.title ?? STORY_MODULES.stage.label}</h1></header><QueryState q={model.timeline} loading="正在加载故事线…">{() => <p role="status">正在加载故事线…</p>}</QueryState></main>;

  return (
    <main className={`creative-page stage-page${model.screen.data?.acts.length === 0 ? " is-empty" : ""}`}>
      <h1 className="sr-only">{STORY_MODULES.stage.label}</h1>
      <div className="stage-context-toolbar">
        {model.isAuthor && tl ? <label className="stage-branch-picker"><span className="creative-label">{terms.branch}</span>
          <Select
            aria-label={`当前${terms.branch}`}
            value={model.branchId ?? ""}
            options={tl.branches.map((b) => ({ value: b.id, label: `${b.name}${b.id === tl.canon_branch_id && b.name !== "正传" ? "（正传）" : ""}` }))}
            onChange={(b) => { setParams({ branch: b }); }}
          />
        </label> : null}
          <Button className="stage-context-toggle" aria-expanded={contextOpen} aria-controls={contextId} onClick={() => { setContextOpen(!contextOpen); if (!contextOpen) revealTools(contextId); }}>
            <span>角色 {characters.length}</span><span className="stage-context-detail">与内心独白</span><Icon name="chevron" size={14} className="fs-disclosure-icon" />
          </Button>
          {model.isAuthor && visibleActs.length > 1 ? <div className="stage-mobile-act-picker"><Select aria-label="查看场次" value={selectedActId ?? ""} options={visibleActs.map(({ act }) => ({ value: act.id, label: `${actDepthLabel(act.depth)} · ${act.title ?? "未命名幕"}` }))} onChange={(act) => { setParams({ ...(model.branchId ? { branch: model.branchId } : {}), act }); }} /></div> : null}
          {canOpenAct ? <Button className="stage-write-toggle" aria-expanded={nextActOpen} aria-controls={composerId} onClick={() => { setNextActDisclosure({ context: nextActContext, open: !nextActOpen }); if (!nextActOpen) requestAnimationFrame(() => { document.getElementById(composerId)?.scrollIntoView({ block: "nearest" }); }); }}>写下一幕<Icon name="chevron" size={14} className="fs-disclosure-icon" /></Button> : <a className="stage-tools-link" href={`#${composerId}`} aria-label="方向与工具">工具</a>}
      </div>
      <div className={`stage-workspace stage-writing-workspace${contextOpen ? " has-context" : ""}${model.isAuthor ? " has-act-index" : ""}`}>
        {model.isAuthor ? <nav className="stage-act-index" aria-label="幕目录">
          <div className="section-heading"><h2>幕目录</h2><span className="creative-count">{model.screen.data?.window?.total_acts ?? visibleActs.length}</span></div>
          {model.screen.hasMore ? <Button className="stage-load-older" loading={model.screen.loadingOlder} onClick={model.screen.loadOlder}>加载更早的幕</Button> : null}
          {model.screen.olderError ? <p role="alert">更早的幕加载失败，可重新加载。</p> : null}
          <ol>{visibleActs.map(({ act }) => <li key={act.id}><Link to={`?${new URLSearchParams({ ...(model.branchId ? { branch: model.branchId } : {}), act: act.id }).toString()}`} aria-current={selectedActId === act.id ? "location" : undefined}>
            <span className="stage-act-index-depth">{actDepthLabel(act.depth)}{act.status === "draft" ? <i aria-label="草稿" /> : null}</span>
            <strong>{act.title ?? "未命名幕"}</strong>
            {act.scene?.place ? <small>{act.scene.place}</small> : null}
          </Link></li>)}</ol>
          {!visibleActs.length ? <p className="creative-muted">开幕后，这里会列出故事的每一幕。</p> : null}
        </nav> : null}
        <div className="stage-manuscript">
          <ScenePlate actId={selectedActId} />
          {model.screen.hasMore ? <div className={model.isAuthor ? "stage-mobile-load-older" : undefined}><Button loading={model.screen.loadingOlder} onClick={model.screen.loadOlder}>加载更早的幕</Button>{model.screen.olderError ? <p role="alert">更早的幕加载失败，可重新加载。</p> : null}</div> : null}
          <QueryState q={model.screen} loading="正在加载稿纸…">
            {(screen) => <ScriptPaper screen={screen} seatName={seatName} selectedActId={selectedActId} focusActId={params.get("act")} onInspectSeat={inspectSeat} />}
          </QueryState>
          {model.screen.isSuccess ? <div className="stage-composer" id={composerId} hidden={canOpenAct && !nextActOpen}>
            {model.isAuthor ? (
              viewingHistory ? (
                <section className="history-review">
                  <div className="stage-history-notice"><span>历史幕 · 只读</span><Button onClick={() => { setParams(model.branchId ? { branch: model.branchId } : {}); }}>{model.draftActId ? "返回当前草稿" : "回到最新一幕"}</Button></div>
                  <Collapsible summary="查看当时的创作方向"><QueryState q={detailQ} loading="正在加载本幕记录…">{(record) => isFullActDetail(record) ? <p>{record.record.direction?.text.length ? record.record.direction.text : "未记录方向。"}</p> : null}</QueryState></Collapsible>
                </section>
              ) : model.draftActId ? (
                full?.act.id === model.draftActId ? <DriverTray key={full.act.id} detail={full} seats={seats} nameOf={nameOf} screenSubIds={subIds} /> : <QueryState q={detailQ} loading="正在准备驱动席…">{() => null}</QueryState>
              ) : model.branchId ? (
                <OpenActForm key={nextActContext} branchId={model.branchId} seats={seats} nameOf={nameOf} />
              ) : null
            ) : viewingHistory ? (
              <section className="history-review"><div className="stage-history-notice"><span>历史幕 · 只读</span><Button onClick={() => { setParams(model.branchId ? { branch: model.branchId } : {}); }}>回到最新一幕</Button></div></section>
            ) : selectedActId ? (
              <QueryState q={detailQ} loading="正在加载席位…">{(record) => <HandTray key={record.act.id} detail={record} seats={seats} nameOf={nameOf} />}</QueryState>
            ) : <HandTray detail={undefined} seats={seats} nameOf={nameOf} />}
          </div> : null}
        </div>
        <aside className="stage-inspector" id={contextId} hidden={!contextOpen} aria-label="人物与本幕记录">
          <CharacterInspector key={selectedActId ?? "empty"} actId={selectedActId} events={currentBlock?.events ?? []} seats={seats} selectedSeatId={selectedSeatId} presentSeatIds={detail?.record.present_seat_ids} nameOf={nameOf} seatName={seatName} onSelectSeat={setSelectedSeatId} />
          <div className="stage-context-panel">
            {model.isAuthor ? <AnnotationsPanel currentActId={model.draftActId} readOnly={viewingHistory} inline /> : null}
          </div>
        </aside>
      </div>
    </main>
  );
}
