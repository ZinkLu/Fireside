import { actDepthLabel } from "@fireside/domain";
import { Button } from "@fireside/ui";
import { Link } from "react-router";
import type { useStageModel } from "../../entities/stage";

export function ActPager({ model, selectedActId, onSelect }: { model: ReturnType<typeof useStageModel>; selectedActId: string | null; onSelect: (id: string) => void }) {
  const acts = model.screen.data?.acts ?? [];
  const index = acts.findIndex(block => block.act.id === selectedActId);
  if (index < 0) return null;
  const previous = acts.at(index - 1);
  const next = acts.at(index + 1);
  const path = (id: string) => `?${new URLSearchParams({ ...(model.branchId ? { branch: model.branchId } : {}), act: id }).toString()}`;
  const loadPrevious = async () => {
    const result = await model.screen.fetchOlder();
    const earlier = result.data?.acts.at(-1)?.act;
    if (earlier) onSelect(earlier.id);
  };
  return <nav className="act-pager" aria-label="幕间翻页">
    <div>{index > 0 && previous ? <Link to={path(previous.act.id)}>‹ 上一幕 · {actDepthLabel(previous.act.depth)} {previous.act.title}</Link> : model.screen.hasMore ? <Button loading={model.screen.loadingOlder} onClick={() => { void loadPrevious(); }}>‹ 上一幕</Button> : null}</div>
    <div>{next ? <Link to={path(next.act.id)}>下一幕 · {actDepthLabel(next.act.depth)} {next.act.title} ›</Link> : null}</div>
  </nav>;
}
