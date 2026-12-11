import workspaceEditorStyles from "./workspace-editor.module.css";
import type { DocumentDirectoryEntry, RuleDocumentSchema, TreeNode } from "@fireside/api-client";
import { Button, EmptyState, Icon, type IconName } from "@fireside/ui";
import { useMemo } from "react";
import { documentLabel } from "@/shared/i18n/documentLabels";
import { computeWorkspaceCoverStats } from "./workspaceCover";

export interface WorkspaceCoverProps {
  scope: "world" | "module" | "rule";
  title: string;
  description?: string;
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
  docs,
  tree,
  schema,
  startDoc,
  lastDoc,
  onOpenDoc,
  onOpenSearch,
  onCreateFile,
}: WorkspaceCoverProps) {
  const stats = useMemo(
    () => computeWorkspaceCoverStats(docs, tree, schema),
    [docs, tree, schema],
  );

  const meta = SCOPE_META[scope];
  const visibleTypes = stats.typeBreakdown.slice(0, MAX_VISIBLE_TYPES);
  const hiddenTypeCount = stats.typeBreakdown.length - visibleTypes.length;
  const trimmedDesc = description?.trim() ?? "";

  // On rule cover, the start action is always the primary action targeting the selection chain result.
  // On world/module cover, if a readable last-visited document exists, the resume action takes primary spot.
  const primaryIsContinue = scope !== "rule" && Boolean(lastDoc);
  const primaryDoc = primaryIsContinue ? lastDoc : startDoc;
  const showSecondaryContinue = !primaryIsContinue && Boolean(lastDoc) && lastDoc?.id !== primaryDoc?.id;

  return (
    <section className={workspaceEditorStyles["ed-cover"]} aria-label="工作区扉页">
      <div data-testid="editor-cover-card" className={workspaceEditorStyles["ed-cover-card"]}>
        <header className={workspaceEditorStyles["ed-cover-head"]}>
          <div className={workspaceEditorStyles["ed-cover-eyebrow-row"]}>
            <span className={workspaceEditorStyles["ed-cover-eyebrow"]}>
              <Icon name={meta.icon} size={14} />
              <span>{meta.label}</span>
            </span>
          </div>
          <h1 className={workspaceEditorStyles["ed-cover-title"]}>{title}</h1>
          {trimmedDesc ? <p className={workspaceEditorStyles["ed-cover-desc"]}>{trimmedDesc}</p> : null}
        </header>

        <dl className={workspaceEditorStyles["ed-cover-stats"]} aria-label="工作区统计">
          <div className={workspaceEditorStyles["ed-cover-stat"]}>
            <dt>文档</dt>
            <dd>{stats.documentCount.toLocaleString("zh-CN")}</dd>
          </div>
          {stats.folderCount > 0 ? (
            <div className={workspaceEditorStyles["ed-cover-stat"]}>
              <dt>文件夹</dt>
              <dd>{stats.folderCount.toLocaleString("zh-CN")}</dd>
            </div>
          ) : null}
          {scope === "rule" ? (
            <div className={workspaceEditorStyles["ed-cover-stat"]}>
              <dt>文档类型</dt>
              <dd>{stats.schemaTypeCount.toLocaleString("zh-CN")}</dd>
            </div>
          ) : scope === "module" ? (
            <>
              <div className={workspaceEditorStyles["ed-cover-stat"]}>
                <dt>入座人物</dt>
                <dd>{stats.castCount.toLocaleString("zh-CN")}</dd>
              </div>
              {stats.referenceCount > 0 ? (
                <div className={workspaceEditorStyles["ed-cover-stat"]}>
                  <dt>引用资料</dt>
                  <dd>{stats.referenceCount.toLocaleString("zh-CN")}</dd>
                </div>
              ) : null}
            </>
          ) : stats.typeBreakdown.length > 0 ? (
            <div className={workspaceEditorStyles["ed-cover-stat"]}>
              <dt>文档分类</dt>
              <dd>{stats.typeBreakdown.length.toLocaleString("zh-CN")}</dd>
            </div>
          ) : null}
        </dl>

        {visibleTypes.length > 0 ? (
          <div className={workspaceEditorStyles["ed-cover-types"]} aria-label="分类统计">
            {visibleTypes.map((item) => (
              <span key={item.key} className={workspaceEditorStyles["ed-cover-type-chip"]}>
                <span>{documentLabel(item.label)}</span>
                <strong>{item.count.toLocaleString("zh-CN")}</strong>
              </span>
            ))}
            {hiddenTypeCount > 0 ? (
              <span className={`${workspaceEditorStyles["ed-cover-type-chip"]} is-muted`}>其余 {hiddenTypeCount} 类</span>
            ) : null}
          </div>
        ) : null}

        {stats.documentCount === 0 ? (
          <div className={workspaceEditorStyles["ed-cover-empty"]}>
            <EmptyState
              tone="invite"
              icon="file"
              title="第一页还空着。"
              hint="写下一个人物、一处地点，或一段开场。"
              action={<Button variant="primary" onClick={onCreateFile}>新建文档</Button>}
            />
          </div>
        ) : (
          <div className={workspaceEditorStyles["ed-cover-footer"]}>
            <div className={workspaceEditorStyles["ed-cover-actions"]}>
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
              <p className={workspaceEditorStyles["ed-cover-hint"]}>
                {primaryIsContinue ? "上次阅读" : "推荐入口"}：《{primaryDoc.name || "未命名"}》
              </p>
            ) : null}
          </div>
        )}
      </div>
    </section>
  );
}
