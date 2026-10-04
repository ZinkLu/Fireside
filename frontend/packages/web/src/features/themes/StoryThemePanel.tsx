import { isApiError } from "@fireside/api-client";
import type { StoryTheme, ThemeBackground, ThemeMode, ThemePalette, ThemeSpec, ThemeTemplate } from "@fireside/theme";
import { Banner, Button, ColorInput, Field, RangeInput, Select, TextInput, Collapsible } from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useClient } from "../../shared/api/client";
import { useAction } from "../../shared/api/useAction";
import { QueryState } from "../../shared/ui/QueryState";
import { storyThemeKey, themeTemplatesKey, useStoryTheme, useThemeTemplates } from "./queries";
import { ThemePreview } from "./ThemePreview";
import { latestStoryTheme } from "./themeState";
import "./themes.css";

const COLORS: { key: keyof ThemePalette; label: string }[] = [
  { key: "accent", label: "主题色" }, { key: "background", label: "页面底色" },
  { key: "surface", label: "正文纸面" }, { key: "panel", label: "面板底色" },
  { key: "text", label: "正文颜色" }, { key: "muted", label: "次要文字" },
  { key: "border", label: "分隔线" }, { key: "accent_text", label: "主按钮文字" },
  { key: "success", label: "成功状态" }, { key: "warning", label: "提醒状态" },
  { key: "danger", label: "错误状态" }, { key: "info", label: "提示状态" },
];

function ColorField({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  return <div className="theme-color-field"><span>{label}</span><ColorInput aria-label={label} value={value} onChange={onChange} /></div>;
}

function ShareThemeForm({ spec, initialName, onClose }: { spec: ThemeSpec; initialName: string; onClose: () => void }) {
  const client = useClient();
  const [name, setName] = useState(initialName);
  const [description, setDescription] = useState("");
  const share = useAction(() => client.POST<ThemeTemplate>("/themes/templates", { body: { name: name.trim(), description: description.trim(), spec } }), {
    invalidate: [themeTemplatesKey], successText: "已保存为共享模板", onSuccess: onClose,
  });
  return <form className="settings-section" onSubmit={(event) => { event.preventDefault(); if (name.trim() && !share.isPending) share.mutate(); }}>
    <h3>保存为共享模板</h3>
    <p className="muted">工作空间内的其他故事可使用此模板。仅共享配色、背景和显示设置。</p>
    <Field label="模板名称"><TextInput maxLength={80} value={name} onChange={setName} disabled={share.isPending} autoFocus required /></Field>
    <Field label="模板说明（可选）"><TextInput maxLength={300} value={description} onChange={setDescription} disabled={share.isPending} /></Field>
    <div className="toolbar"><Button type="submit" className="button-primary" loading={share.isPending} disabled={!name.trim()}>保存模板</Button><Button disabled={share.isPending} onClick={onClose}>取消</Button></div>
  </form>;
}

function ThemeEditor({ current }: { current: StoryTheme }) {
  const client = useClient();
  const qc = useQueryClient();
  const templates = useThemeTemplates();
  const [base, setBase] = useState(current);
  const [spec, setSpec] = useState(current.spec);
  const [name, setName] = useState(current.name);
  const [templateId, setTemplateId] = useState<string | null>(null);
  const [mode, setMode] = useState<ThemeMode>("light");
  const [sharing, setSharing] = useState(false);
  const [conflict, setConflict] = useState(false);
  const dirty = name !== base.name || JSON.stringify(spec) !== JSON.stringify(base.spec) || templateId !== null;
  const newer = current.revision > base.revision;
  const reset = (value: StoryTheme) => {
    setBase(value); setSpec(value.spec); setName(value.name); setTemplateId(null); setConflict(false);
  };
  const saved = (value: StoryTheme) => {
    reset(value);
    qc.setQueriesData<StoryTheme>({ queryKey: storyThemeKey(current.channel_id) }, (previous) => latestStoryTheme(previous, value));
  };
  const handleError = (error: unknown) => {
    if (isApiError(error) && error.status === 409) {
      setConflict(true);
      void qc.invalidateQueries({ queryKey: storyThemeKey(current.channel_id) });
    }
    return false;
  };
  const save = useAction(() => templateId
    ? client.POST<StoryTheme>(`/channels/${current.channel_id}/theme/apply`, { body: { template_id: templateId, expected_revision: base.revision } })
    : client.PUT<StoryTheme>(`/channels/${current.channel_id}/theme`, { body: { name: name.trim(), spec, expected_revision: base.revision } }),
  { onSuccess: saved, onError: handleError, successText: "故事主题已保存" });
  const generate = useAction(() => client.POST<StoryTheme>(`/channels/${current.channel_id}/theme/generate`, { body: { expected_revision: base.revision } }), {
    onSuccess: saved, onError: handleError, successText: "已根据故事更新主题",
  });
  const busy = save.isPending || generate.isPending;
  const change = (next: ThemeSpec) => { setSpec(next); setTemplateId(null); };
  const color = (key: keyof ThemePalette, value: string) => { change({ ...spec, [mode]: { ...spec[mode], [key]: value } }); };
  const background = (patch: Partial<ThemeBackground>) => { change({ ...spec, background: { ...spec.background, ...patch } }); };
  const chooseTemplate = (id: string) => {
    const template = templates.data?.find((item) => item.id === id);
    if (template) { setSpec(template.spec); setName(template.name); setTemplateId(template.id); }
  };

  return <>
    <div className="section-heading"><div><h2>故事主题</h2><p className="muted">修改先在预览中显示，保存后应用于这部故事及其剧场。</p></div><span className="theme-source">{base.source === "generated" ? "故事生成" : base.source === "template" ? "共享模板" : "自定义"}</span></div>
    {newer || conflict ? <Banner tone="danger" action={<Button disabled={!newer || busy} onClick={() => { reset(current); }}>载入最新主题</Button>}>主题已在其他页面更新。当前修改保留在预览中，载入最新主题会放弃这些修改。</Banner> : null}
    <div className="theme-editor-layout">
      <div className="theme-editor-controls">
        <fieldset disabled={busy} className="theme-fields">
          <Field label="主题名称"><TextInput value={name} maxLength={80} onChange={(value) => { setName(value); setTemplateId(null); }} /></Field>
          <QueryState q={templates} loading="正在加载共享模板…">{(items) => <Field label="共享模板"><Select aria-label="共享模板" value={templateId ?? ""} placeholder="选择模板预览" options={items.map((item) => ({ value: item.id, label: `${item.name}${item.builtin ? " · 内置" : ""}` }))} onChange={chooseTemplate} /></Field>}</QueryState>
          <div className="theme-mode-switch" role="group" aria-label="编辑与预览的显示模式"><Button aria-pressed={mode === "light"} onClick={() => { setMode("light"); }}>浅色</Button><Button aria-pressed={mode === "dark"} onClick={() => { setMode("dark"); }}>深色</Button></div>
          <div className="theme-color-grid">{COLORS.slice(0, 4).map(({ key, label }) => <ColorField key={key} label={label} value={spec[mode][key]} onChange={(value) => { color(key, value); }} />)}</div>
          <Collapsible  summary={<>文字、分隔线与状态色</>}><div className="theme-color-grid">{COLORS.slice(4).map(({ key, label }) => <ColorField key={key} label={label} value={spec[mode][key]} onChange={(value) => { color(key, value); }} />)}</div></Collapsible>
          <small className="muted">显示时会自动校正文字对比度。浅色与深色的选择遵循个人偏好。</small>
          <Collapsible summary={<>背景与排版</>}><div className="theme-fields">
          <Field label="背景类型"><Select value={spec.background.kind} options={[{ value: "solid", label: "纯色" }, { value: "gradient", label: "渐变" }, { value: "pattern", label: "纹理" }]} onChange={(kind) => { background({ kind }); }} /></Field>
          <div className="theme-color-grid"><ColorField label="背景颜色" value={spec.background.color} onChange={(value) => { background({ color: value }); }} />{spec.background.kind !== "solid" ? <ColorField label="辅助颜色" value={spec.background.secondary} onChange={(value) => { background({ secondary: value }); }} /> : null}</div>
          {spec.background.kind === "pattern" ? <Field label="纹理样式"><Select value={spec.background.pattern} options={[{ value: "none", label: "无纹理" }, { value: "grain", label: "点纹" }, { value: "grid", label: "网格" }]} onChange={(pattern) => { background({ pattern }); }} /></Field> : null}
          {spec.background.kind === "gradient" ? <Field label={`渐变角度 · ${String(spec.background.angle)}°`}><RangeInput aria-label="渐变角度" min={0} max={360} value={spec.background.angle} onChange={(angle) => { background({ angle }); }} /></Field> : null}
          <Field label={`背景强度 · ${String(Math.round(spec.background.opacity * 100))}%`}><RangeInput aria-label="背景强度" min={0} max={1} step={0.01} value={spec.background.opacity} onChange={(opacity) => { background({ opacity }); }} /></Field>
          <div className="form-grid"><Field label="正文字体"><Select value={spec.typography} options={[{ value: "serif", label: "宋体" }, { value: "sans", label: "无衬线" }]} onChange={(typography) => { change({ ...spec, typography }); }} /></Field><Field label="界面密度"><Select value={spec.density} options={[{ value: "comfortable", label: "宽松" }, { value: "compact", label: "紧凑" }]} onChange={(density) => { change({ ...spec, density }); }} /></Field><Field label="圆角"><Select value={spec.radius} options={[{ value: "soft", label: "柔和" }, { value: "square", label: "方正" }, { value: "round", label: "圆润" }]} onChange={(radius) => { change({ ...spec, radius }); }} /></Field></div>
          </div></Collapsible>
        </fieldset>
      </div>
      <div className="theme-preview-column"><ThemePreview spec={spec} mode={mode} /><p className="muted" role="status">{dirty ? "有未保存的修改" : "已保存"}</p></div>
    </div>
    <div className="theme-save-actions toolbar"><Button className="button-primary" disabled={!dirty || !name.trim() || busy || newer || conflict} loading={save.isPending} onClick={() => { save.mutate(); }}>保存主题</Button><Button disabled={!dirty || busy} onClick={() => { reset(base); }}>撤销修改</Button><Button disabled={busy} aria-expanded={sharing} onClick={() => { setSharing(!sharing); }}>保存为共享模板</Button></div>
    {sharing ? <ShareThemeForm spec={spec} initialName={name} onClose={() => { setSharing(false); }} /> : null}
    <div className="theme-generate-row"><div><h3>根据故事生成</h3><p className="muted">根据故事名称、世界背景与已生成的公开正文重新配色，并替换当前主题。不会调用付费模型。</p></div><Button loading={generate.isPending} disabled={busy || newer || conflict} disabledReason={dirty ? "请先保存或撤销修改" : undefined} onClick={() => { generate.mutate(); }}>按故事重新生成</Button></div>
  </>;
}

export function StoryThemePanel({ channelId }: { channelId: string }) {
  const theme = useStoryTheme(channelId);
  return <section className="panel story-theme-panel" id="story-theme">
    {theme.data ? <>
      {theme.isError ? <Banner tone="danger" action={<Button loading={theme.isFetching} onClick={() => { void theme.refetch(); }}>重试</Button>}>暂时无法检查最新主题。当前修改已保留。</Banner> : null}
      <ThemeEditor key={channelId} current={theme.data} />
    </> : <QueryState q={theme} loading="正在加载故事主题…">{(current) => <ThemeEditor key={channelId} current={current} />}</QueryState>}
  </section>;
}
