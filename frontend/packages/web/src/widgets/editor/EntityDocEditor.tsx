import workspaceEditorStyles from "./workspace-editor.module.css";
import { createDocument, findDocTypeSchema, formatAttrValue, seatOptionOf, toIconName, type SeatOption } from "@/entities/documents";
import { restoreDocument } from "@/entities/modules";
import { uploadMedia, useMediaAsset, useMediaImages, faceImageUrl, stageImageUrl, toDocumentImageAsset } from "@/entities/media";
import { documentLabel } from "@/shared/i18n/documentLabels";
import type { ApiError, Entity, ImageView, RuleDocumentSchema, DocProperty } from "@fireside/api-client";
import { exportEntryMarkdown, isString, parseBodyImageBlock, seatInitial, type JsonValue } from "@fireside/domain";
import { DocumentEditor, insertBodyImageBlock, loroToMarkdown, type DocumentEditorInstance, type DocumentImageTools, type DocumentMention, type ResolvedDocumentMention } from "@fireside/editor";
import { Banner, Button, Dialog, Icon, Menu, TextInput } from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useId, useMemo, useRef, useState } from "react";
import { useAuthoring } from "@/features/authoring";
import { useClient } from "@/shared/api/client";
import type { DraftProblem } from "@fireside/editor/drafts";
import { errorText } from "@/shared/i18n/errors";
import { useEntryCollaboration } from "./useEntryCollaboration";
import { qk } from "@/shared/api/qk";
import { useAction } from "@/entities/mutations";
import { ResourceDocument } from "@/features/resources";
import { AvatarPickerDialog } from "./AvatarPickerDialog";
import { ModuleFrontPagePreview } from "@/features/modules";
import { DocumentPropertyPicker } from "./DocumentPropertyPicker";
import { useDocumentEditor } from "./useDocumentEditor";
import { trackEditorPosition } from "./workspacePosition";
import { SchemaProperties } from "./SchemaProperties";

interface Props {
  entity: Entity;
  schema: RuleDocumentSchema;
  mentions: readonly DocumentMention[];
  moduleId?: string;
  frontPageTitle?: string;
  resolveMention?: (id: string) => Promise<ResolvedDocumentMention | null>;
  scope: "module" | "world" | "rule";
  /** Open reference/SRD documents in reading mode by default (format toolbar hidden, selection tools kept). */
  defaultReadOnly?: boolean;
  onOpenDoc: (id: string) => void;
  deleting: boolean;
  onDelete: () => void;
}

/** Decode an edited property text into the JSON value stored in the attributes contract. */
function attribute(value: string, kind?: string): JsonValue {
  if (kind === "number" && value.trim() && Number.isFinite(Number(value))) return Number(value);

  if (kind === "boolean") return value === "true";

  if (kind === "text" || kind === "select") return value;

  try {
    // SAFETY: JSON.parse returns exactly the JSON encoding of the authored text, which the attributes contract stores verbatim.
    return JSON.parse(value) as JsonValue;
  } catch {
    return value;
  }
}

/** A resolved mention may be a bare label string or a rich mention record. */
function isMentionLabel(resolved: ResolvedDocumentMention | null): resolved is string {
  return typeof resolved === "string";
}

/** Why the body stopped saving. Edits not saved yet always stay on this device. */
function bodyFailureText(error: ApiError): string {
  switch (error.code) {
    case "E_NOT_FOUND": return "这份文档已被删除，正文无法再保存。尚未保存的修改仍留在此设备上。";
    case "E_VISIBILITY_DENIED": return "你没有编辑这份文档的权限，正文已改为只读。尚未保存的修改仍留在此设备上。";
    case "E_AUTH_REQUIRED": return "需要先验证身份，正文已改为只读。尚未保存的修改仍留在此设备上，重新打开后会继续保存。";
    case "E_PAYLOAD_TOO_LARGE": return "这次修改太大，无法保存，正文已改为只读。尚未保存的修改仍留在此设备上。";
    default: return "无法保存这次修改，正文已改为只读。尚未保存的修改仍留在此设备上。";
  }
}

const DRAFT_PROBLEM_TEXT: Readonly<Record<DraftProblem, string>> = {
  corrupt: "此设备上的一份正文草稿已损坏，无法读取，已单独保留，不会并入正文。",
  stale: "正文已被替换，此设备上尚未保存的修改无法并入新正文，已单独保留。",
};

const SEAT_LABELS: Readonly<Record<SeatOption, string>> = {
  none: "不入座",
  player: "玩家",
  npc: "NPC",
};

export function EntityDocEditor({entity, schema, mentions, moduleId, frontPageTitle, resolveMention, scope, defaultReadOnly = false, onOpenDoc, deleting, onDelete}: Props) {
  const editor = useDocumentEditor(entity);
  const fields = editor.draft;
  const sync = useEntryCollaboration(entity.container_id, entity.id);
  // A stable binding: the editor rebuilds its extensions whenever this object changes.
  const collaboration = useMemo(() => ({ doc: sync.doc, undoManager: sync.undoManager }), [sync.doc, sync.undoManager]);
  const bodyEditorRef = useRef<DocumentEditorInstance | null>(null);
  const [liveAssetIds, setLiveAssetIds] = useState<string[]>([]);
  const [localImages, setLocalImages] = useState<ReadonlyMap<string, ImageView>>(() => new Map());
  const [insertImageOpen, setInsertImageOpen] = useState(false);

  const trackPosition = useMemo(() => trackEditorPosition(entity.container_id, entity.id), [entity.container_id, entity.id]);

  const onEditorMount = useCallback((instance: DocumentEditorInstance) => {
    bodyEditorRef.current = instance;
    const stopTracking = trackPosition(instance);

    const syncAssets = () => {
      const ids = new Set<string>();
      instance.state.doc.descendants((node) => {
        if (node.type.name !== "sourceBlock") return;
        const raw: unknown = node.attrs.markdown;
        const parsed = isString(raw) ? parseBodyImageBlock(raw) : null;

        if (parsed) ids.add(parsed.assetId);
      });
      const nextIds = [...ids];
      setLiveAssetIds((prev) => (prev.length === nextIds.length && prev.every((v, idx) => v === nextIds[idx]) ? prev : nextIds));
    };

    syncAssets();
    instance.on("update", syncAssets);

    return () => {
      instance.off("update", syncAssets);
      bodyEditorRef.current = null;
      stopTracking?.();
    };
  }, [trackPosition]);

  const client = useClient();
  const ask = useAuthoring();
  const qc = useQueryClient();
  const [readingMode, setReadingMode] = useState(() => defaultReadOnly || Boolean(entity.source && !entity.source.overridden));
  const [propsOpen, setPropsOpen] = useState(false);
  const propsPanelId = useId();
  const propsTrigger = useRef<HTMLButtonElement>(null);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [avatarOpen, setAvatarOpen] = useState(false);
  const [sourceOpen, setSourceOpen] = useState(false);
  const [pickProperty, setPickProperty] = useState<string | null>(null);
  const [addingAlias, setAddingAlias] = useState(false);
  const [aliasDraft, setAliasDraft] = useState("");
  const [addingSummary, setAddingSummary] = useState(false);

  const missingBodyAssetIds = useMemo(
    () => liveAssetIds.filter((id) => !Object.hasOwn(entity.images ?? {}, id) && !localImages.has(id)),
    [liveAssetIds, entity.images, localImages],
  );

  const resolvedMissingImages = useMediaImages(missingBodyAssetIds);

  const uploadBodyImage = useCallback(async (file: File) => {
    const stem = file.name.replace(/\.[^.]+$/, "");

    try {
      const asset = await uploadMedia(client, entity.container_id, file, {
        title: stem,
        role: "reference",
      });

      await qc.invalidateQueries({ queryKey: qk.media(entity.container_id) });

      if (asset.image) {
        const view = asset.image;
        setLocalImages((prev) => new Map(prev).set(asset.id, view));
      }

      return { assetId: asset.id, alt: asset.title || stem };
    } catch {
      return null;
    }
  }, [client, entity.container_id, qc]);

  const imageTools = useMemo<DocumentImageTools>(() => ({
    resolve: (assetId: string) => {
      const fromEntity = entity.images && Object.hasOwn(entity.images, assetId) ? entity.images[assetId] : undefined;

      return toDocumentImageAsset(localImages.get(assetId) ?? fromEntity ?? resolvedMissingImages.get(assetId));
    },
    onPickImage: () => { setInsertImageOpen(true); },
    onUploadFile: uploadBodyImage,
  }), [entity.images, localImages, resolvedMissingImages, uploadBodyImage]);

  const isRule = scope === "rule";
  const isCharacter = fields.doc_type === "character";
  const seat = seatOptionOf(fields.meta);
  const changeSeat = (next: SeatOption) => { editor.change({ meta: next === "none" ? null : { seat: next } }); };
  const showSummary = (!isRule && isCharacter) || Boolean(fields.summary) || addingSummary;
  const source = entity.source;
  const avatarImage = useMediaAsset(fields.avatar_ref).data?.image;
  const imageLabel = frontPageTitle ? (fields.avatar_ref ? "更换封面" : "设置封面") : (fields.avatar_ref ? "更换头像" : "设置头像");
  const avatarUrl = fields.avatar_ref && avatarImage ? faceImageUrl(avatarImage) : null;

  const restore = useAction(() => restoreDocument(client, String(moduleId), entity.id), {
    invalidate: [qk.entityDirectory(entity.container_id), qk.allModuleDetails()],
    onSuccess: doc => { qc.setQueryData(qk.entity(doc.id), doc); setSourceOpen(false); },
  });

  const props: DocProperty[] = Object.entries(fields.attributes).map(([key, value]) => ({key, value: formatAttrValue(value)}));
  const type = schema.doc_types.find(t => t.key === fields.doc_type);
  const typeSchema = findDocTypeSchema(fields.doc_type, schema);
  const typeLabel = documentLabel(typeSchema.key === fields.doc_type ? typeSchema.label : fields.doc_type);
  const aliases = fields.aliases.split(/[,，、]/).map(item => item.trim()).filter(Boolean);
  const attrCount = Object.keys(fields.attributes).filter(key => !(isRule && key === "core")).length;
  const isCore = fields.attributes.core === true;
  const disabled = deleting;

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

  const saveProperties = (rows: DocProperty[], rename?: {from: string; to: string}) => {
    const attributes = Object.fromEntries(rows.map(({key, value}) => {
      const previous = fields.attributes[rename?.to === key ? rename.from : key];
      const property = type?.properties.find(p => p.key === key || p.aliases.includes(key));

      return [key, previous !== undefined && formatAttrValue(previous) === value ? previous : attribute(value, property?.kind)];
    }));

    editor.change({attributes});
  };

  const exportMarkdown = () => {
    const text = exportEntryMarkdown({...fields, body_markdown: loroToMarkdown(sync.doc), meta: isCharacter ? fields.meta ?? null : null});
    const url = URL.createObjectURL(new Blob([text], {type: "text/markdown;charset=utf-8"}));
    const a = document.createElement("a");
    a.href = url; a.download = `${fields.name.replace(/[/\\]/g, "-")}.md`; a.click();
    window.setTimeout(() => { URL.revokeObjectURL(url); }, 1000);
  };

  return <article className={workspaceEditorStyles["ed-doc"]} onKeyDown={event => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();

      if (editor.dirty && !editor.busy && !editor.changedExternally && fields.name.trim()) editor.save.mutate();
    }
  }}>
    <header data-testid="document-header" className={workspaceEditorStyles["ed-head"]}>
      <div className={workspaceEditorStyles["ed-title-row"]}>
        <Button
          variant="ghost"
          data-testid="editor-avatar-btn" className={frontPageTitle ? workspaceEditorStyles["ed-front-cover"] : workspaceEditorStyles["ed-avatar-btn"]}
          aria-label={imageLabel}
          title={imageLabel}
          disabled={disabled}
          onClick={() => { setAvatarOpen(true); }}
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
            {frontPageTitle ? <h1 className={workspaceEditorStyles["ed-title"]}>{frontPageTitle}</h1> : <TextInput className={workspaceEditorStyles["ed-title"]} aria-label="标题" placeholder="未命名" value={fields.name} readOnly={readingMode} disabled={disabled} onChange={name => { if (!readingMode) editor.change({name}); }} />}
            <div data-testid="editor-title-actions" className={workspaceEditorStyles["ed-title-actions"]}>
              <span data-testid="editor-saved" className={workspaceEditorStyles["ed-saved"]} role="status">{sync.failure ? "正文无法保存" : sync.disconnected ? "正在重新连接" : !sync.ready ? "正在同步正文…" : sync.dirty || editor.dirty ? "保存中…" : "已保存"}</span>
              <Button
                variant="ghost"
                size="sm"
                className={workspaceEditorStyles["ed-read-toggle"]}
                aria-pressed={readingMode}
                disabled={disabled}
                onClick={() => { setReadingMode((prev) => !prev); }}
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
                  disabled={disabled}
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
              disabled={disabled}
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
          onClick={() => { setPreviewOpen(true); }}>预览发布效果</Button>
      </div> : <div className={workspaceEditorStyles["ed-meta-bar"]}>
        <Button
          variant="ghost"
          size="sm"
          className={`${workspaceEditorStyles["ed-meta-pill"]} ${workspaceEditorStyles["ed-props-toggle"]}${propsOpen ? " is-open" : ""}`}
          aria-expanded={propsOpen}
          ref={propsTrigger}
          aria-controls={propsOpen ? propsPanelId : undefined}
          disabled={deleting}
          onClick={() => { setPropsOpen(open => !open); }}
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
              <Button variant="ghost" size="sm" onClick={() => { setSourceOpen(true); }}>查看来源</Button>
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
                disabled={disabled}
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
              disabled={disabled}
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
              disabled={disabled}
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
              disabled={disabled}
              onClick={() => { setAddingSummary(true); }}
            >
              <Icon name="plus" size={12} />
              <span>简介</span>
            </Button>
          ) : null}
        </div>
      </div>}
    </header>

    {propsOpen ? (
      <section id={propsPanelId} aria-label="文档属性" className={workspaceEditorStyles["ed-props-panel"]}>
        <div className={workspaceEditorStyles["ed-props-panel-head"]}>
          <span className={workspaceEditorStyles["ed-props-panel-title"]}>文档属性</span>
          <Button variant="ghost" size="sm" onClick={() => {
            setPropsOpen(false);
            propsTrigger.current?.focus();
          }}>收起</Button>
        </div>
        <SchemaProperties docType={fields.doc_type} schema={schema} disabled={disabled} scope={isRule ? "world" : scope} seat={seat} onSeatChange={changeSeat}
          onPickDocument={moduleId && resolveMention ? setPickProperty : undefined}
          properties={props} onPropertiesChange={saveProperties} seatPending={entity.doc_type !== "character"}
          onTypeChange={doc_type => { editor.change({doc_type}); }} />
      </section>
    ) : null}

    {editor.changedExternally || Boolean(editor.save.error) || sync.failure || sync.draftProblem ? (
      <div className={workspaceEditorStyles["ed-notices"]}>
        {editor.changedExternally && <Banner tone="warning">文档属性已在别处更新。<Button onClick={editor.cancel}>载入最新属性</Button></Banner>}
        {Boolean(editor.save.error) && <Banner tone="danger">{errorText(editor.save.error)} <Button onClick={() => { editor.save.mutate(); }}>重试</Button></Banner>}
        {sync.failure && <Banner tone="danger">{bodyFailureText(sync.failure)}</Banner>}
        {sync.draftProblem && <Banner tone="warning">{DRAFT_PROBLEM_TEXT[sync.draftProblem]} <Button onClick={sync.dismissDraftProblem}>丢弃</Button></Banner>}
      </div>
    ) : null}

    <div>
      {sync.ready && <DocumentEditor key={`${entity.id}:${String(sync.generation)}`} className={workspaceEditorStyles["ed-body"]} label="正文" documentTitle={fields.name} readOnly={readingMode || Boolean(sync.failure)} onMount={onEditorMount}
        collaboration={collaboration} disabled={deleting}
        mentions={mentions.filter(m => m.id !== entity.id)} onMentionClick={onOpenDoc} resolveMention={resolveMention}
        imageTools={imageTools}
        selectionTools={{
          entryKinds: schema.doc_types.map(t => ({value: t.key, label: documentLabel(t.label)})),
          onCreateEntry: async (name, doc_type) => {
            const doc = await createDocument(client, entity.container_id, {name, doc_type, aliases: [], summary: ""});
            await qc.invalidateQueries({queryKey: qk.entityDirectory(entity.container_id)});

            return {id: doc.id, label: doc.name};
          },
          onAskSelection: selectedText => { ask({surface: "drawer", worldId: entity.container_id, moduleId, entityId: entity.id, selectedText,
            mode: "ask", prompt: "Discuss this passage using the current documents."}); },
        }} />}
    </div>

    {previewOpen && moduleId && <ModuleFrontPagePreview moduleId={moduleId} onClose={() => { setPreviewOpen(false); }} />}
    {avatarOpen ? (
      <AvatarPickerDialog
        worldId={entity.container_id}
        mode={frontPageTitle ? "cover" : "avatar"}
        character={isCharacter}
        current={fields.avatar_ref}
        documentName={fields.name}
        onSelect={avatar_ref => { editor.change({avatar_ref}); }}
        onClose={() => { setAvatarOpen(false); }}
      />
    ) : null}

    {insertImageOpen ? (
      <AvatarPickerDialog
        worldId={entity.container_id}
        current={null}
        documentName={fields.name}
        mode="body"
        onPickAsset={(asset) => {
          if (asset.image) {
            const view = asset.image;
            setLocalImages((prev) => new Map(prev).set(asset.id, view));
          }

          if (bodyEditorRef.current && !bodyEditorRef.current.isDestroyed) {
            insertBodyImageBlock(bodyEditorRef.current, asset.id, asset.title);
          }
        }}
        onClose={() => { setInsertImageOpen(false); }}
      />
    ) : null}

    {sourceOpen && source && moduleId ? (
      <Dialog open title="固定版本的世界原文" onClose={() => { setSourceOpen(false); }}
        footer={source.overridden && <Button disabled={editor.dirty || editor.busy || sync.dirty} loading={restore.isPending} onClick={() => { restore.mutate(); }}>恢复世界版本</Button>}>
        <ResourceDocument scope={{kind: "module", id: moduleId}} entry={source} />
      </Dialog>
    ) : null}

    {pickProperty && resolveMention ? (
      <DocumentPropertyPicker property={pickProperty} mentions={mentions} resolve={async id => {
        const resolved = await resolveMention(id);

        return isMentionLabel(resolved) ? resolved : resolved?.label ?? null;
      }}
        onClose={() => { setPickProperty(null); }} onChoose={name => {
          const previous = editor.draft.attributes[pickProperty];
          const values: JsonValue[] = Array.isArray(previous) ? previous : previous ? [previous] : [];
          const link = `[[${name}]]`;

          if (!values.includes(link)) editor.change({attributes: {...editor.draft.attributes, [pickProperty]: [...values, link]}});
          setPickProperty(null);
        }} />
    ) : null}
  </article>;
}
