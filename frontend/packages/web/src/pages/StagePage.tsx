import { isFullActDetail } from "@fireside/api-client";
import { actDepthLabel } from "@fireside/domain";
import { Button, Select } from "@fireside/ui";
import { Link, useSearchParams } from "react-router";
import { useActDetail, useChannel } from "../entities/channel";
import { useSeatNames, useStageModel } from "../entities/stage";
import { QueryState } from "../shared/ui/QueryState";
import { useChannelScope } from "../shared/view/channelScope";
import { DriverTray } from "../widgets/stage/DriverTray";
import { HandTray } from "../widgets/stage/HandTray";
import { OpenActForm } from "../widgets/stage/OpenActForm";
import { ScriptPaper } from "../widgets/stage/ScriptPaper";
import { SeatTray } from "../widgets/stage/SeatTray";
import { AnnotationsPanel } from "../widgets/stage/AnnotationsPanel";
import { ScenePlate } from "../widgets/stage/ScenePlate";
import { selectedStageAct } from "../widgets/stage/stageSelection";
import "../widgets/stage/creative.css";

export function StagePage() {
  const { channelId } = useChannelScope();
  const [params, setParams] = useSearchParams();
  const model = useStageModel();
  const channel = useChannel(channelId).data;
  const { seats, nameOf, seatName } = useSeatNames(channelId);
  const selectedAct = selectedStageAct(model.screen.data, model.currentActId);
  const selectedActId = selectedAct?.id ?? null;
  const viewingHistory = model.isAuthor && Boolean(selectedActId && selectedActId !== model.screen.data?.acts.at(-1)?.act.id);
  const detailQ = useActDetail(selectedActId);
  const detail = detailQ.data;
  const full = detail && isFullActDetail(detail) ? detail : undefined;
  const currentBlock = model.screen.data?.acts.find((b) => b.act.id === detail?.act.id);
  const subIds = [...new Set((currentBlock?.events ?? []).map((e) => e.sub_channel_id).filter(Boolean) as string[])];
  const tl = model.timeline.data;

  return (
    <main className="creative-page stage-page">
      <header className="page-header">
        <div><p className="page-eyebrow">{model.isAuthor ? "作者视图 · 舞台" : "角色视图 · 舞台"}</p><h1>{channel?.title ?? "舞台"}</h1></div>
        {model.isAuthor && tl ? <div className="toolbar stage-branch-picker"><span className="creative-label">当前故事线</span>
          <Select
            value={model.branchId ?? ""}
            options={tl.branches.map((b) => ({ value: b.id, label: `${b.name}${b.id === tl.canon_branch_id ? "（正传）" : ""}` }))}
            onChange={(b) => { setParams({ branch: b }); }}
          />
        </div> : null}
      </header>
      <div className="stage-workspace">
        <aside className="stage-sidebar">
          <SeatTray presentSeatIds={detail?.record.present_seat_ids} />
          {model.isAuthor ? <div className="stage-notebook"><AnnotationsPanel currentActId={model.draftActId} readOnly={viewingHistory} /><Link to={`/channels/${channelId}/lines`}>平行线 <span aria-hidden="true">↗</span></Link></div> : null}
        </aside>
        <div className="stage-manuscript">
          <ScenePlate actId={selectedActId} />
          <div className="manuscript-meta"><span>稿纸</span><span>{model.screen.data?.acts.length ?? 0} 幕 · {model.draftActId ? "正在书写" : "等待下一幕"}</span></div>
          <QueryState q={model.screen} loading="正在加载稿纸…">
            {(screen) => <ScriptPaper screen={screen} seatName={seatName} selectedActId={selectedActId} focusActId={model.isAuthor ? params.get("act") : null} />}
          </QueryState>
          <div className="stage-composer">
            {model.isAuthor ? (
              viewingHistory ? (
                <section className="history-review">
                  <div className="section-heading"><div><p className="page-eyebrow">正在回看</p><h2>{selectedAct ? actDepthLabel(selectedAct.depth) : "历史幕"} · {selectedAct?.title ?? "未命名幕"}</h2></div><span className="creative-badge">已定稿</span></div>
                  <QueryState q={detailQ} loading="正在加载本幕记录…">{(record) => isFullActDetail(record) ? <><p className="creative-label">当时的方向</p><p>{record.record.direction.text || "未记录方向。"}</p></> : null}</QueryState>
                  <p className="creative-muted">历史幕仅供查看。编辑请返回最新一幕。</p>
                  <Button className="button-primary" onClick={() => { setParams(model.branchId ? { branch: model.branchId } : {}); }}>{model.draftActId ? "返回当前草稿" : "回到最新一幕"} →</Button>
                </section>
              ) : model.draftActId ? (
                full?.act.id === model.draftActId ? <DriverTray key={full.act.id} detail={full} seats={seats} nameOf={nameOf} screenSubIds={subIds} /> : <QueryState q={detailQ} loading="正在准备驱动席…">{() => null}</QueryState>
              ) : model.branchId ? (
                <OpenActForm key={model.branchId} branchId={model.branchId} seats={seats} nameOf={nameOf} />
              ) : null
            ) : selectedActId ? (
              <QueryState q={detailQ} loading="正在加载席位…">{(record) => <HandTray key={record.act.id} detail={record} seats={seats} nameOf={nameOf} />}</QueryState>
            ) : <HandTray detail={undefined} seats={seats} nameOf={nameOf} />}
          </div>
        </div>
        <aside className="stage-act-rail" aria-label="场次导航"><span className="creative-label">场次</span>{model.screen.data?.acts.map((block) => <button key={block.act.id} type="button" className={block.act.id === selectedActId ? "is-current" : ""} title={block.act.title ?? actDepthLabel(block.act.depth)} onClick={() => {
          if (model.isAuthor) setParams({ ...(model.branchId ? { branch: model.branchId } : {}), act: block.act.id });
          else {
            const section = document.getElementById(`act-${block.act.id}`);
            const disclosure = section?.querySelector<HTMLDetailsElement>(":scope > details");
            if (disclosure) disclosure.open = true;
            section?.scrollIntoView({ block: "start" });
          }
        }}>{String(block.act.depth).padStart(2, "0")}</button>)}</aside>
      </div>
    </main>
  );
}
