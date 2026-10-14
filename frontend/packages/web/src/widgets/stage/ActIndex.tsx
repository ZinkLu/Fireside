import { actDepthLabel, terms } from "@fireside/domain";
import { Button, Select } from "@fireside/ui";
import { useEffect, useRef } from "react";
import { Link, useSearchParams } from "react-router";
import { useShellSlots } from "../../shared/view/shellSlots";
import type { useStageModel } from "../../entities/stage";

export function ActIndex({ model, selectedActId }: { model: ReturnType<typeof useStageModel>; selectedActId: string | null }) {
  const [params, setParams] = useSearchParams();
  const { closeNavigation } = useShellSlots();
  const root = useRef<HTMLElement>(null);
  const acts = model.screen.data?.acts ?? [];
  useEffect(() => { root.current?.querySelector('[aria-current="location"]')?.scrollIntoView({ block: "nearest" }); }, [selectedActId, acts.length]);
  return <nav className="stage-act-index" aria-label="幕目录" ref={root}>
    <div className="act-index-heading"><h2>幕目录 <span>{model.screen.data?.window?.total_acts ?? acts.length}</span></h2>
      {model.isAuthor && (model.timeline.data?.branches.length ?? 0) > 1 ? <Select aria-label={terms.branch} value={model.branchId ?? ""} options={(model.timeline.data?.branches ?? []).map(branch => ({ value: branch.id, label: branch.name }))} onChange={branch => { const next = new URLSearchParams(params); next.set("branch", branch); next.delete("act"); setParams(next); }} /> : null}
    </div>
    {model.screen.hasMore ? <Button className="stage-load-older" loading={model.screen.loadingOlder} onClick={model.screen.loadOlder}>加载更早的幕</Button> : null}
    {model.screen.olderError ? <p role="alert">更早的幕加载失败，可重新加载。</p> : null}
    <ol>{acts.map(({ act }) => <li key={act.id}><Link onClick={closeNavigation} to={`?${new URLSearchParams({ ...(model.branchId ? { branch: model.branchId } : {}), act: act.id }).toString()}`} aria-current={selectedActId === act.id ? "location" : undefined}>
      <span className="stage-act-index-depth">{actDepthLabel(act.depth)}{act.status === "draft" ? <i aria-label="草稿" /> : null}</span>
      <strong>{act.title ?? "未命名幕"}</strong>{act.scene?.place ? <small>{act.scene.place}</small> : null}
    </Link></li>)}</ol>
    {!acts.length ? <p className="creative-muted">开幕后，这里会列出故事的每一幕。</p> : null}
  </nav>;
}
