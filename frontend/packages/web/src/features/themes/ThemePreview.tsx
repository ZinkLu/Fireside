import { themeVariables, type ThemeMode, type ThemeSpec } from "@fireside/theme";

export function ThemePreview({ spec, mode }: { spec: ThemeSpec; mode: ThemeMode }) {
  return <div className="theme-preview" data-theme={mode} style={themeVariables(spec, mode)} aria-label={`${mode === "dark" ? "深色" : "浅色"}主题预览`}>
    <div className="theme-preview-toolbar"><span>剧本工作台</span><span className="theme-preview-muted">草稿</span></div>
    <article className="theme-preview-paper">
      <strong>正文预览</strong>
      <p>这里显示故事正文。调整颜色、背景和字体后，可以在此检查阅读效果。</p>
      <div className="theme-preview-actions"><span className="theme-preview-chip">角色</span><span className="theme-preview-muted">旁白与对话</span></div>
      <div className="theme-preview-actions"><span className="theme-preview-button">继续创作</span><span className="theme-preview-outline">保存草稿</span></div>
    </article>
    <div className="theme-preview-status"><span>已保存</span><span>待确认</span><span>保存失败</span></div>
  </div>;
}
