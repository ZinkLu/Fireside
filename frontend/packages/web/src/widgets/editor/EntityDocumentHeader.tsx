import workspaceEditorStyles from "./workspace-editor.module.css";
import { findDocTypeSchema, seatOptionOf, toIconName, type SeatOption } from "@/entities/documents";
import { useMediaAsset, faceImageUrl, stageImageUrl } from "@/entities/media";
import { documentLabel } from "@/shared/i18n/documentLabels";
import type { Entity, RuleDocumentSchema } from "@fireside/api-client";
import { exportEntryMarkdown, seatInitial } from "@fireside/domain";
import { loroToMarkdown } from "@fireside/editor";
import { Button, Icon, Menu, TextInput } from "@fireside/ui";
import { useState, type RefObject } from "react";
import { type useEntryCollaboration } from "./useEntryCollaboration";
import { type useDocumentEditor } from "./useDocumentEditor";


const SEAT_LABELS: Readonly<Record<SeatOption, string>> = {
  none: "不入座",
  player: "玩家",
  npc: "NPC",
};

interface HeaderProps {
  entity: Entity;
  editor: ReturnType<typeof useDocumentEditor>;
  sync: ReturnType<typeof useEntryCollaboration>;
  schema: RuleDocumentSchema;
  scope: "module" | "world" | "rule";
  moduleId?: string;
  frontPageTitle?: string;
  readingMode: boolean;
  deleting: boolean;
  properties: { open: boolean; id: string; toggle: () => void };
  triggerRef: RefObject<HTMLButtonElement | null>;
  onToggleReading: () => void;
  onOpenAvatar: () => void;
  onPreview: () => void;
  onOpenSource: () => void;
  onDelete: () => void;
}

export function EntityDocumentHeader({
  entity, editor, sync, schema, scope, frontPageTitle, moduleId, readingMode, deleting, properties, triggerRef,
  onToggleReading, onOpenAvatar, onPreview, onOpenSource, onDelete
}: HeaderProps) {
  const fields = editor.draft;
  const source = entity.source;
  const isRule = scope === "rule";
  const isCharacter = fields.doc_type === "character";
  const seat = seatOptionOf(fields.meta);
  const [addingAlias, setAddingAlias] = useState(false);
  const [aliasDraft, setAliasDraft] = useState("");
  const [addingSummary, setAddingSummary] = useState(false);

  const avatarImage = useMediaAsset(fields.avatar_ref).data?.image;
  const imageLabel = frontPageTitle ? (fields.avatar_ref ? "更换封面" : "设置封面") : (fields.avatar_ref ? "更换头像" : "设置头像");
  const avatarUrl = fields.avatar_ref && avatarImage ? faceImageUrl(avatarImage) : null;

  const typeSchema = findDocTypeSchema(fields.doc_type, schema);
  const typeLabel = documentLabel(typeSchema.key === fields.doc_type ? typeSchema.label : fields.doc_type);
  const aliases = fields.aliases.split(/[,，、]/).map(item => item.trim()).filter(Boolean);
  const attrCount = Object.keys(fields.attributes).filter(key => !(isRule && key === "core")).length;
  const isCore = fields.attributes.core === true;

  const commitAliases = (next: readonly string[]) => {
    editor.change({ aliases: next.join(", ") });
  };

  const submitAliasDraft = () => {
    const incoming = aliasDraft.split(/[,，、]/).map(item => item.trim()).filter(Boolean);

    if (incoming.length > 0) {
      const seen = new Set(aliases.map(item => item.toLocaleLowerCase()));
      const merged = [...aliases];

      for (const item of incoming) {
        const norm = item.toLocaleLowerCase();

        if (!seen.has(norm)) {
          seen.add(norm);
          merged.push(item);
        }
      }

      commitAliases(merged);
    }

    setAliasDraft("");
    setAddingAlias(false);
  };

  const exportMarkdown = () => {
    const text = exportEntryMarkdown({...fields, body_markdown: loroToMarkdown(sync.doc), meta: isCharacter ? fields.meta ?? null : null});
    const url = URL.createObjectURL(new Blob([text], {type: "text/markdown;charset=utf-8"}));
    const a = document.createElement("a");
    a.href = url; a.download = `${fields.name.replace(/[/\\]/g, "-")}.md`; a.click();
    window.setTimeout(() => { URL.revokeObjectURL(url); }, 1000);
  };

  const showSummary = (!isRule && isCharacter) || Boolean(fields.summary) || addingSummary;

  return <header data-testid="document-header" className={workspaceEditorStyles["ed-head"]}>
      <div className={workspaceEditorStyles["ed-title-row"]}>
        <Button
          variant="ghost"
          data-testid="editor-avatar-btn" className={frontPageTitle ? workspaceEditorStyles["ed-front-cover"] : workspaceEditorStyles["ed-avatar-btn"]}
          aria-label={imageLabel}
          title={imageLabel}
          disabled={deleting}
          onClick={() => { onOpenAvatar(); }}
        >
          {frontPageTitle ? <>
            {avatarImage && <img src={stageImageUrl(avatarImage, false)} alt="" />}
            <span>{imageLabel}</span>
          </> : <span data-testid="avatar" className={`fs-avatar fs-avatar--lg${fields.avatar_ref ? "" : " fs-avatar--empty"}`}>
            {avatarUrl ? <img src={avatarUrl} alt="" /> : <span data-testid="avatar-char" className="fs-avatar__char" aria-hidden="true">{seatInitial(fields.name)}</span>}
          </span>}
        </Button>
        <div className={workspaceEditorStyles["ed-title-main"]}>
          <div className={workspaceEditorStyles["ed-title-line"]}>
            {frontPageTitle ? <h1 className={workspaceEditorStyles["ed-title"]}>{frontPageTitle}</h1> : <TextInput className={workspaceEditorStyles["ed-title"]} aria-label="标题" placeholder="未命名" value={fields.name} readOnly={readingMode} disabled={deleting} onChange={name => { if (!readingMode) editor.change({name}); }} />}
            <div data-testid="editor-title-actions" className={workspaceEditorStyles["ed-title-actions"]}>
              <span data-testid="editor-saved" className={workspaceEditorStyles["ed-saved"]} role="status">{sync.failure ? "正文无法保存" : sync.disconnected ? "正在重新连接" : !sync.ready ? "正在同步正文…" : sync.dirty || editor.dirty ? "保存中…" : "已保存"}</span>
              <Button
                variant="ghost"
                size="sm"
                className={workspaceEditorStyles["ed-read-toggle"]}
                aria-pressed={readingMode}
                disabled={deleting}
                onClick={() => { onToggleReading(); }}
              >
                <Icon name={readingMode ? "edit" : "book"} size={14} />
                <span>{readingMode ? "编辑" : "阅读"}</span>
              </Button>
              {isRule ? (
                <Button
                  variant="ghost"
                  size="sm"
                  className={workspaceEditorStyles["ed-core-toggle"]}
                  aria-pressed={isCore}
                  disabled={deleting}
                  onClick={() => { editor.change({attributes: {...fields.attributes, core: !isCore}}); }}
                >
                  <Icon name="bookmark" size={14} weight={isCore ? "fill" : "regular"} />
                  <span>核心总纲</span>
                </Button>
              ) : null}
              <Menu label="文档操作" items={[
                {key: "export", label: "导出 Markdown", disabled: !sync.ready, onSelect: exportMarkdown},
                {key: "delete", label: "删除文档", danger: true, disabled: deleting || Boolean(frontPageTitle), onSelect: onDelete},
              ]} />
            </div>
          </div>
          {!frontPageTitle && showSummary ? (
            <TextInput
              className={workspaceEditorStyles["ed-summary"]}
              aria-label="公开简介"
              autoFocus={addingSummary && !fields.summary}
              placeholder={isCharacter ? "选座时公开的一句话简介…" : "一句话简介…"}
              value={fields.summary}
              disabled={deleting}
              onChange={summary => { editor.change({summary}); }}
              onBlur={() => { if (!fields.summary.trim()) setAddingSummary(false); }}
            />
          ) : null}
        </div>
      </div>

      {frontPageTitle ? <div className={workspaceEditorStyles["ed-meta-bar"]}>
        <span className={`${workspaceEditorStyles["ed-meta-pill"]} is-static`}><Icon name="book" size={14} />玩家扉页</span>
        <span className="muted">大厅卡片摘录正文首段</span>
        <Button size="sm" disabledReason={!sync.ready || sync.dirty || editor.dirty || editor.busy ? "正在保存扉页" : undefined}
          onClick={() => { onPreview(); }}>预览发布效果</Button>
      </div> : <div className={workspaceEditorStyles["ed-meta-bar"]}>
        <Button
          variant="ghost"
          size="sm"
          className={`${workspaceEditorStyles["ed-meta-pill"]} ${workspaceEditorStyles["ed-props-toggle"]}${properties.open ? " is-open" : ""}`}
          aria-expanded={properties.open}
          ref={triggerRef}
          aria-controls={properties.open ? properties.id : undefined}
          disabled={deleting}
          onClick={() => { properties.toggle(); }}
        >
          {!isRule ? (
            <>
              <Icon name={toIconName(typeSchema.icon)} size={13} />
              <span>{typeLabel}</span>
              {scope === "module" && isCharacter ? (
                <span className={`${workspaceEditorStyles["ed-meta-pill-sub"]}${seat !== "none" ? " is-seat-active" : ""}`}>
                  {SEAT_LABELS[seat]}
                </span>
              ) : null}
              <span className={`${workspaceEditorStyles["ed-meta-pill-sub"]} ${workspaceEditorStyles["ed-props-label"]}`}>
                <span>属性</span>
                {attrCount > 0 ? <span className={workspaceEditorStyles["ed-count-badge"]}>{attrCount}</span> : null}
              </span>
            </>
          ) : (
            <>
              <Icon name="sliders" size={13} />
              <span>属性</span>
              {attrCount > 0 ? <span className={workspaceEditorStyles["ed-count-badge"]}>{attrCount}</span> : null}
            </>
          )}
          <Icon name="chevron" size={12} className={workspaceEditorStyles["ed-props-chevron"]} />
        </Button>
        <div className={workspaceEditorStyles["ed-meta-details"]}>
          {source && moduleId ? (
            <span className={workspaceEditorStyles["ed-meta-source"]}>
              <span className={`${workspaceEditorStyles["ed-meta-pill"]} is-static`}>{source.overridden ? "模组改写" : "引用自世界"}</span>
              <Button variant="ghost" size="sm" onClick={() => { onOpenSource(); }}>查看来源</Button>
            </span>
          ) : null}
          {aliases.map(alias => (
            <span key={alias} className={workspaceEditorStyles["ed-alias-chip"]}>
              <span>{alias}</span>
              <Button
                variant="ghost"
                size="sm"
                icon
                className={workspaceEditorStyles["ed-alias-remove"]}
                aria-label={`移除别名 ${alias}`}
                disabled={deleting}
                onClick={() => { commitAliases(aliases.filter(item => item !== alias)); }}
              >
                <Icon name="close" size={11} />
              </Button>
            </span>
          ))}
          {addingAlias ? (
            <TextInput
              className={workspaceEditorStyles["ed-alias-input"]}
              aria-label="添加别名"
              placeholder="输入别名，回车添加"
              autoFocus
              value={aliasDraft}
              disabled={deleting}
              onChange={setAliasDraft}
              onBlur={submitAliasDraft}
              onKeyDown={event => {
                if (event.nativeEvent.isComposing) return;

                if (event.key === "Enter" || event.key === "," || event.key === "，" || event.key === "、") {
                  event.preventDefault();
                  submitAliasDraft();
                } else if (event.key === "Escape") {
                  event.preventDefault();
                  setAliasDraft("");
                  setAddingAlias(false);
                }
              }}
            />
          ) : (
            <Button
              variant="ghost"
              size="sm"
              className={workspaceEditorStyles["ed-meta-add"]}
              disabled={deleting}
              onClick={() => { setAddingAlias(true); }}
            >
              <Icon name="plus" size={12} />
              <span>别名</span>
            </Button>
          )}
          {!isRule && !isCharacter && !fields.summary && !addingSummary ? (
            <Button
              variant="ghost"
              size="sm"
              className={workspaceEditorStyles["ed-meta-add"]}
              disabled={deleting}
              onClick={() => { setAddingSummary(true); }}
            >
              <Icon name="plus" size={12} />
              <span>简介</span>
            </Button>
          ) : null}
        </div>
      </div>}
    </header>;
}
