import { isFullActDetail } from "@fireside/api-client";
import { actDepthLabel, terms } from "@fireside/domain";
import { Button, Collapsible, Select } from "@fireside/ui";
import { useId, useState } from "react";
import { useSearchParams } from "react-router";
import { useActDetail, useAnnotations, useChannel } from "../entities/channel";
import { useSeatNames, useStageModel } from "../entities/stage";
import { QueryState } from "../shared/ui/QueryState";
import { Icon } from "../shared/ui/Icon";
import { useChannelScope } from "../shared/view/channelScope";
import { DriverTray } from "../widgets/stage/DriverTray";
import { HandTray } from "../widgets/stage/HandTray";
import { OpenActForm } from "../widgets/stage/OpenActForm";
import { ScriptPaper } from "../widgets/stage/ScriptPaper";
import { SeatTray } from "../widgets/stage/SeatTray";
import { AnnotationsPanel } from "../widgets/stage/AnnotationsPanel";
import { ScenePlate } from "../widgets/stage/ScenePlate";
import { selectedStageAct } from "../widgets/stage/stageSelection";
import { STORY_MODULES } from "../shared/modules";
import "../widgets/stage/creative.css";

export function StagePage() {
  const { channelId } = useChannelScope();
  const [params, setParams] = useSearchParams();
  const model = useStageModel();
  const [contextOpen, setContextOpen] = useState(false);
  const [nextActDisclosure, setNextActDisclosure] = useState<{ context: string; open: boolean } | null>(null);
  const contextId = useId();
  const composerId = useId();
  const annotations = useAnnotations(channelId, model.isAuthor);
  const channel = useChannel(channelId).data;
  const { seats, nameOf, seatName } = useSeatNames(channelId);
  const selectedAct = selectedStageAct(model.screen.data, model.currentActId);
  const selectedActId = selectedAct?.id ?? null;
  const viewingHistory = model.isAuthor && Boolean(selectedActId && selectedActId !== model.screen.data?.acts.at(-1)?.act.id);
  const nextActContext = `${model.branchId ?? ""}:${model.screen.data?.acts.at(-1)?.act.id ?? ""}`;
  const nextActOpen = nextActDisclosure?.context === nextActContext ? nextActDisclosure.open : model.screen.data?.acts.length === 0;
  const canOpenAct = model.isAuthor && !viewingHistory && !model.draftActId && Boolean(model.branchId) && model.screen.isSuccess;
  const detailQ = useActDetail(selectedActId);
  const detail = detailQ.data;
  const full = detail && isFullActDetail(detail) ? detail : undefined;
  const currentBlock = model.screen.data?.acts.find((b) => b.act.id === detail?.act.id);
  const subIds = [...new Set((currentBlock?.events ?? []).map((e) => e.sub_channel_id).filter(Boolean) as string[])];
  const tl = model.timeline.data;
  const revealTools = (id: string) => {
    if (window.matchMedia("(max-width: 760px)").matches) requestAnimationFrame(() => { document.getElementById(id)?.scrollIntoView({ block: "start" }); });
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
            <span className="stage-context-label">角色 {seats.filter((seat) => seat.role === "character").length}{model.isAuthor ? ` · ${terms.thread} ${annotations.isSuccess ? String(annotations.data.length) : annotations.isError ? "加载失败" : "…"}` : ""}</span><span className="stage-context-short">角色 {seats.filter((seat) => seat.role === "character").length}</span><Icon name="chevron" size={14} className="fs-disclosure-icon" />
          </Button>
          {model.isAuthor && (model.screen.data?.acts.length ?? 0) > 1 ? <Select aria-label="查看场次" value={selectedActId ?? ""} options={(model.screen.data?.acts ?? []).map(({ act }) => ({ value: act.id, label: `${actDepthLabel(act.depth)} · ${act.title ?? "未命名幕"}` }))} onChange={(act) => { setParams({ ...(model.branchId ? { branch: model.branchId } : {}), act }); }} /> : null}
          {canOpenAct ? <Button className="stage-write-toggle" aria-expanded={nextActOpen} aria-controls={composerId} onClick={() => { setNextActDisclosure({ context: nextActContext, open: !nextActOpen }); if (!nextActOpen) revealTools(composerId); }}>写下一幕<Icon name="chevron" size={14} className="fs-disclosure-icon" /></Button> : <a className="stage-tools-link" href={`#${composerId}`} aria-label="方向与工具">工具</a>}
      </div>
      <div className="stage-workspace">
        <div className="stage-manuscript">
          <ScenePlate actId={selectedActId} />
          {model.screen.hasMore ? <Button loading={model.screen.loadingOlder} onClick={model.screen.loadOlder}>加载更早的幕</Button> : null}
          {model.screen.olderError ? <p role="alert">更早的幕加载失败，可重新加载。</p> : null}
          <QueryState q={model.screen} loading="正在加载稿纸…">
            {(screen) => <ScriptPaper screen={screen} seatName={seatName} selectedActId={selectedActId} focusActId={params.get("act")} />}
          </QueryState>
        </div>
        <aside className="stage-inspector" aria-label="创作操作">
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
            ) : selectedActId ? (
              <QueryState q={detailQ} loading="正在加载席位…">{(record) => <HandTray key={record.act.id} detail={record} seats={seats} nameOf={nameOf} />}</QueryState>
            ) : <HandTray detail={undefined} seats={seats} nameOf={nameOf} />}
          </div> : null}
          <div className="stage-context-panel" id={contextId} hidden={!contextOpen}>
            <SeatTray presentSeatIds={detail?.record.present_seat_ids} />
            {model.isAuthor ? <AnnotationsPanel currentActId={model.draftActId} readOnly={viewingHistory} inline /> : null}
          </div>
        </aside>
      </div>
    </main>
  );
}
