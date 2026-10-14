import { isFullActDetail } from "@fireside/api-client";
import { Button, Collapsible, Drawer, Tabs } from "@fireside/ui";
import { useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useSearchParams } from "react-router";
import { useActDetail, useAnnotations } from "../entities/channel";
import { useSeatNames, useStageModel } from "../entities/stage";
import { STORY_MODULES } from "../shared/modules";
import { QueryState } from "../shared/ui/QueryState";
import { useMediaQuery } from "../shared/ui/useMediaQuery";
import { useChannelScope } from "../shared/view/channelScope";
import { useStoryIndexSlot } from "../shared/view/shellSlots";
import { ActBar } from "../widgets/stage/ActBar";
import { ActIndex } from "../widgets/stage/ActIndex";
import { ActPager } from "../widgets/stage/ActPager";
import { AnnotationsPanel } from "../widgets/stage/AnnotationsPanel";
import { CharacterInspector } from "../widgets/stage/CharacterInspector";
import { DriverTray } from "../widgets/stage/DriverTray";
import { HandTray } from "../widgets/stage/HandTray";
import { OpenActForm } from "../widgets/stage/OpenActForm";
import { ScriptPaper } from "../widgets/stage/ScriptPaper";
import { StageDock } from "../widgets/stage/StageDock";
import { selectedStageAct } from "../widgets/stage/stageSelection";
import "../widgets/stage/creative.css";
import "../widgets/stage/stageWorkspace.css";

export function StagePage() {
  const { channelId, viewMode } = useChannelScope();
  const [params, setParams] = useSearchParams();
  const model = useStageModel();
  const indexSlot = useStoryIndexSlot();
  const wide = useMediaQuery("(min-width: 1280px)");
  const storageKey = `fireside:characters:${channelId}:${viewMode.kind}`;
  const [panel, setPanel] = useState(() => ({ key: storageKey, open: sessionStorage.getItem(storageKey) === "open" }));
  const contextOpen = panel.key === storageKey ? panel.open : sessionStorage.getItem(storageKey) === "open";
  const opener = useRef<HTMLElement | null>(null);
  const [selectedSeatId, setSelectedSeatId] = useState<string | null>(null);
  const [contextTab, setContextTab] = useState("characters");
  const [inspectEvents, setInspectEvents] = useState(false);
  const contextId = useId();
  const { seats, nameOf, seatName } = useSeatNames(channelId);
  const annotations = useAnnotations(channelId, model.isAuthor).data ?? [];
  const selectedAct = selectedStageAct(model.screen.data, params.get("act") ?? model.currentActId);
  const selectedActId = selectedAct?.id ?? null;
  const viewingHistory = Boolean(selectedActId && selectedActId !== model.screen.data?.acts.at(-1)?.act.id);
  const detailQ = useActDetail(selectedActId);
  const detail = detailQ.data;
  const full = detail && isFullActDetail(detail) ? detail : undefined;
  const currentBlock = model.screen.data?.acts.find(b => b.act.id === selectedActId);
  const subIds = [...new Set((currentBlock?.events ?? []).flatMap(e => e.sub_channel_id ? [e.sub_channel_id] : []))];
  const selectAct = (act: string) => { setParams({ ...(model.branchId ? { branch: model.branchId } : {}), act }); };
  const showCharacters = (open: boolean) => {
    if (open) opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setPanel({ key: storageKey, open });
    sessionStorage.setItem(storageKey, open ? "open" : "closed");
    if (!open && wide) requestAnimationFrame(() => { opener.current?.focus(); });
  };
  const inspectSeat = (id: string, actId: string) => {
    if (actId !== selectedActId) selectAct(actId);
    setSelectedSeatId(id);
    setContextTab("characters");
    showCharacters(true);
  };
  if (model.isAuthor && (!model.timeline.data || !model.branch)) return <main className="creative-page stage-page"><h1 className="sr-only">{STORY_MODULES.stage.label}</h1><QueryState q={model.timeline} loading="正在加载故事线…">{() => <p role="status">正在加载故事线…</p>}</QueryState></main>;

  const panelContent = <Tabs value={contextTab} onChange={setContextTab} items={[
    { key: "characters", label: "登场人物" },
    { key: "annotations", label: `伏笔 ${String(annotations.length)}`, hidden: !model.isAuthor },
  ]}>
    {contextTab === "characters" || !model.isAuthor ? <CharacterInspector key={selectedActId ?? "empty"} actId={selectedActId} events={currentBlock?.events ?? []} seats={seats} selectedSeatId={selectedSeatId} presentSeatIds={detail?.record.present_seat_ids} nameOf={nameOf} seatName={seatName} onSelectSeat={setSelectedSeatId} /> : <AnnotationsPanel currentActId={model.draftActId} readOnly={viewingHistory} inline />}
  </Tabs>;
  const history = <section className="history-review">
    <div className="stage-history-notice"><span>历史幕 · 只读</span><Button className="button-primary" onClick={() => { setParams(model.branchId ? { branch: model.branchId } : {}); }}>{model.draftActId ? "返回当前草稿" : "回到最新一幕"}</Button></div>
    {model.isAuthor ? <Collapsible summary="查看当时的创作方向"><QueryState q={detailQ} loading="正在加载本幕记录…">{record => isFullActDetail(record) ? <p>{record.record.direction?.text.length ? record.record.direction.text : "未记录方向。"}</p> : null}</QueryState></Collapsible> : null}
  </section>;

  return <main className={`creative-page stage-page${model.screen.data?.acts.length === 0 ? " is-empty" : ""}`}>
    <h1 className="sr-only">{STORY_MODULES.stage.label}</h1>
    {indexSlot ? createPortal(<ActIndex model={model} selectedActId={selectedActId} />, indexSlot) : null}
    <div className={`stage-writing-workspace${contextOpen && wide ? " has-context" : ""}`}>
      <div className="stage-manuscript">
        <QueryState q={model.screen} loading="正在加载稿纸…">{screen => <ScriptPaper screen={screen} layout="single-act" seatName={seatName} selectedActId={selectedActId} focusActId={params.get("act")} onInspectSeat={inspectSeat} showEvents={inspectEvents}
          toolbar={<ActBar block={currentBlock} acts={screen.acts} history={viewingHistory} inspectEvents={inspectEvents} onInspectEvents={() => { setInspectEvents(!inspectEvents); }} onSelectAct={selectAct} charactersOpen={contextOpen} charactersId={contextId} onCharacters={() => { showCharacters(!contextOpen); }} />}
          footer={<ActPager model={model} selectedActId={selectedActId} onSelect={selectAct} />} />}</QueryState>
        {model.screen.olderError ? <p role="alert">更早的幕加载失败，可重新加载。</p> : null}
        {model.screen.isSuccess ? <StageDock isAuthor={model.isAuthor}>
          {viewingHistory ? history : model.isAuthor ? model.draftActId ? full?.act.id === model.draftActId
            ? <DriverTray key={full.act.id} detail={full} seats={seats} nameOf={nameOf} screenSubIds={subIds} />
            : <QueryState q={detailQ} loading="正在准备创作…">{() => null}</QueryState>
            : model.branchId ? <OpenActForm key={`${model.branchId}:${selectedActId ?? "empty"}`} branchId={model.branchId} seats={seats} nameOf={nameOf} defaultExpanded={model.screen.data.acts.length === 0} /> : null
            : selectedActId ? <QueryState q={detailQ} loading="正在加载席位…">{record => <HandTray embedded key={record.act.id} detail={record} seats={seats} nameOf={nameOf} />}</QueryState> : <HandTray embedded detail={undefined} seats={seats} nameOf={nameOf} />}
        </StageDock> : null}
      </div>
      {wide && contextOpen ? <aside className="stage-characters" id={contextId} aria-label="人物与本幕记录"><div className="section-heading"><h2>人物</h2><Button aria-label="关闭人物面板" onClick={() => { showCharacters(false); }}>×</Button></div>{panelContent}</aside> : null}
    </div>
    {!wide ? <Drawer open={contextOpen} onClose={() => { showCharacters(false); }} title="人物"><div id={contextId}>{panelContent}</div></Drawer> : null}
  </main>;
}
