import moduleTitlePageStyles from "./module-title-page.module.css";
import { qk } from "@/shared/api/qk";
import { getFrontPage } from "@/entities/modules";
import { Dialog, Segmented } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useClient } from "@/shared/api/client";
import { QueryState } from "@/entities/queries";
import { AdventureListing } from "./AdventureListing";
import { ModuleTitlePage } from "./ModuleTitlePage";

export function ModuleFrontPagePreview({ moduleId, onClose }: { moduleId: string; onClose: () => void }) {
  const [view, setView] = useState<"page" | "card">("page");
  const client = useClient();

  const page = useQuery({
    queryKey: qk.modulePreview(moduleId),
    queryFn: () => getFrontPage(client, moduleId),
    gcTime: 0,
  });

  return <Dialog open wide title="发布预览" onClose={onClose}>
    <Segmented aria-label="预览视图" value={view} onChange={setView}
      options={[{ value: "page", label: "玩家扉页" }, { value: "card", label: "大厅卡片" }]} />
    <QueryState q={page}>{data => view === "page" ? (
      <ModuleTitlePage page={data} moduleId={moduleId} action={<span data-variant="primary" className="fs-btn fs-btn--primary">选择角色</span>} />
    ) : (
      <div className={moduleTitlePageStyles["module-card-preview"]}>
        <AdventureListing id={moduleId} title={data.title} cover={data.cover} description={data.description}
          actions={<><span className="fs-btn fs-btn--ghost fs-btn--sm">直接选角</span><span className="fs-btn fs-btn--sm">开一局</span></>} />
      </div>
    )}</QueryState>
  </Dialog>;
}
