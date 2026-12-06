import type { DocumentDirectoryEntry, ImageView, RuleDocumentSchema, TreeNode } from "@fireside/api-client";
import { Button, EmptyState, Icon, type IconName } from "@fireside/ui";
import { useMemo, useState } from "react";
import { coverImageSrcSet, mediaImageUrl } from "../../shared/api/mediaImage";
import { documentLabel } from "../../shared/i18n/documentLabels";
import { computeWorkspaceCoverStats } from "./workspaceCover";

export interface WorkspaceCoverMedia {
  image: ImageView | null;
  hasCover: boolean;
  busy?: boolean;
  onPick: () => void;
  onClear: () => void;
}

export interface WorkspaceCoverProps {
  scope: "world" | "module" | "rule";
  title: string;
  description?: string;
  cover?: WorkspaceCoverMedia;
  docs: readonly DocumentDirectoryEntry[];
  tree: readonly TreeNode[];
  schema: RuleDocumentSchema;
  startDoc: DocumentDirectoryEntry | null;
  lastDoc: DocumentDirectoryEntry | null;
  onOpenDoc: (id: string) => void;
  onOpenSearch: () => void;
  onCreateFile: () => void;
}

const SCOPE_META: Record<WorkspaceCoverProps["scope"], { label: string; icon: IconName }> = {
  world: { label: "世界", icon: "world" },
  module: { label: "模组", icon: "module" },
  rule: { label: "规则", icon: "dice" },
};

const MAX_VISIBLE_TYPES = 6;

/** Frontispiece shown whenever a workspace has no active document selected. */
export function WorkspaceCover({
  scope,
  title,
  description,
  cover,
  docs,
  tree,
  schema,
  startDoc,
  lastDoc,
  onOpenDoc,
  onOpenSearch,
  onCreateFile,
}: WorkspaceCoverProps) {
  const [failedCoverKey, setFailedCoverKey] = useState<string | null>(null);

  const stats = useMemo(
    () => computeWorkspaceCoverStats(docs, tree, schema),
    [docs, tree, schema],
  );

  const meta = SCOPE_META[scope];
  const visibleTypes = stats.typeBreakdown.slice(0, MAX_VISIBLE_TYPES);
  const hiddenTypeCount = stats.typeBreakdown.length - visibleTypes.length;
  const trimmedDesc = description?.trim() ?? "";
  const coverImage = cover?.image ?? null;
  const showCoverImage = Boolean(coverImage) && failedCoverKey !== coverImage?.key;

  // On rule cover, "从这里开始" is always the primary action targeting the selection chain result.
  // On world/module cover, if a readable last-visited document exists, "继续上次" takes primary spot.
  const primaryIsContinue = scope !== "rule" && Boolean(lastDoc);
  const primaryDoc = primaryIsContinue ? lastDoc : startDoc;
  const showSecondaryContinue = !primaryIsContinue && Boolean(lastDoc) && lastDoc?.id !== primaryDoc?.id;

  return (
    <section className="ed-cover" aria-label="工作区扉页">
      <div className="ed-cover-card">
        {cover && showCoverImage && coverImage ? (
          <div className="ed-cover-art">
            <div className="ed-cover-art-frame">
              <img
                src={mediaImageUrl(coverImage.key, "medium")}
                srcSet={coverImageSrcSet(coverImage)}
                sizes="(max-width: 720px) 100vw, 600px"
                alt={`${title} 封面`}
                decoding="async"
                onError={() => { setFailedCoverKey(coverImage.key); }}
              />
            </div>
            <div className="ed-cover-art-actions">
              <Button size="sm" variant="ghost" disabled={cover.busy} onClick={cover.onPick}>更换封面</Button>
              <Button size="sm" variant="ghost" disabled={cover.busy} onClick={cover.onClear}>移除封面</Button>
            </div>
          </div>
        ) : null}
        <header className="ed-cover-head">
          <div className="ed-cover-eyebrow-row">
            <span className="ed-cover-eyebrow">
              <Icon name={meta.icon} size={14} />
              <span>{meta.label}</span>
            </span>
            {cover && !showCoverImage ? (
              <div className="ed-cover-eyebrow-actions">
                <Button size="sm" variant="ghost" disabled={cover.busy} onClick={cover.onPick}>
                  {cover.hasCover ? "更换封面" : "设置封面"}
                </Button>
                {cover.hasCover ? (
                  <Button size="sm" variant="ghost" disabled={cover.busy} onClick={cover.onClear}>移除封面</Button>
                ) : null}
              </div>
            ) : null}
          </div>
          <h1 className="ed-cover-title">{title}</h1>
          {trimmedDesc ? <p className="ed-cover-desc">{trimmedDesc}</p> : null}
        </header>

        <dl className="ed-cover-stats" aria-label="工作区统计">
          <div className="ed-cover-stat">
            <dt>文档</dt>
            <dd>{stats.documentCount.toLocaleString("zh-CN")}</dd>
          </div>
          {stats.folderCount > 0 ? (
            <div className="ed-cover-stat">
              <dt>文件夹</dt>
              <dd>{stats.folderCount.toLocaleString("zh-CN")}</dd>
            </div>
          ) : null}
          {scope === "rule" ? (
            <div className="ed-cover-stat">
              <dt>文档类型</dt>
              <dd>{stats.schemaTypeCount.toLocaleString("zh-CN")}</dd>
            </div>
          ) : scope === "module" ? (
            <>
              <div className="ed-cover-stat">
                <dt>入座人物</dt>
                <dd>{stats.castCount.toLocaleString("zh-CN")}</dd>
              </div>
              {stats.referenceCount > 0 ? (
                <div className="ed-cover-stat">
                  <dt>引用资料</dt>
                  <dd>{stats.referenceCount.toLocaleString("zh-CN")}</dd>
                </div>
              ) : null}
            </>
          ) : stats.typeBreakdown.length > 0 ? (
            <div className="ed-cover-stat">
              <dt>文档分类</dt>
              <dd>{stats.typeBreakdown.length.toLocaleString("zh-CN")}</dd>
            </div>
          ) : null}
        </dl>

        {visibleTypes.length > 0 ? (
          <div className="ed-cover-types" aria-label="分类统计">
            {visibleTypes.map((item) => (
              <span key={item.key} className="ed-cover-type-chip">
                <span>{documentLabel(item.label)}</span>
                <strong>{item.count.toLocaleString("zh-CN")}</strong>
              </span>
            ))}
            {hiddenTypeCount > 0 ? (
              <span className="ed-cover-type-chip is-muted">其余 {hiddenTypeCount} 类</span>
            ) : null}
          </div>
        ) : null}

        {stats.documentCount === 0 ? (
          <div className="ed-cover-empty">
            <EmptyState
              tone="invite"
              icon="file"
              title="第一页还空着。"
              hint="写下一个人物、一处地点，或一段开场。"
              action={<Button variant="primary" onClick={onCreateFile}>新建文档</Button>}
            />
          </div>
        ) : (
          <div className="ed-cover-footer">
            <div className="ed-cover-actions">
              {primaryDoc ? (
                <Button variant="primary" onClick={() => { onOpenDoc(primaryDoc.id); }}>
                  <Icon name={primaryIsContinue ? "clock" : "book"} size={15} />
                  {primaryIsContinue ? "继续上次" : "从这里开始"}
                </Button>
              ) : null}
              {showSecondaryContinue && lastDoc ? (
                <Button onClick={() => { onOpenDoc(lastDoc.id); }}>
                  <Icon name="clock" size={15} />
                  继续上次
                </Button>
              ) : null}
              <Button onClick={onOpenSearch}>
                <Icon name="search" size={15} />
                搜索文档
              </Button>
              <Button onClick={onCreateFile}>
                <Icon name="file-new" size={15} />
                新建文档
              </Button>
            </div>
            {primaryDoc ? (
              <p className="ed-cover-hint">
                {primaryIsContinue ? "上次阅读" : "推荐入口"}：《{primaryDoc.name || "未命名"}》
              </p>
            ) : null}
          </div>
        )}
      </div>
    </section>
  );
}
