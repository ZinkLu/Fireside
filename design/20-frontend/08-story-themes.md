# 故事主题系统

实现目录：前端 `frontend/packages/theme`、后端 `backend/libs/fireside-theme`。
故事对应现有 `channel` 聚合。本系统负责显示主题，不改变世界设定、角色可见性或素材生成画风。

## 1. 边界与依赖

```text
fireside-theme/domain + application
        ↑                         ↑
fireside-store                 fireside-server
ORM、迁移、仓储                HTTP、权限、事务、创建故事编排

@fireside/theme ← @fireside/ui ← web/features/themes
纯主题类型、渲染器    展示组件      查询、编辑、预览、路由生命周期
```

前端主题包不依赖 React、路由、查询库或 API 客户端。它只接受 JSON 主题规格，返回 CSS 自定义属性，或把属性应用到指定 DOM 范围。后端主题领域不依赖 ORM 或 HTTP；仓储通过 Protocol 注入，用例使用现有 BaseService 与外层事务约定。

模板目录只有后端数据库一份。前端保留一套随包发布的离线回退主题，供书房、首次加载与失败状态使用，不再保存另一份可选模板目录。

## 2. 变量层次

| 层 | 内容 | 数据归属 |
| --- | --- | --- |
| 基础设计变量 | 字号阶梯、间距阶梯、字体栈、阴影、动画时长 | 版本化渲染器 |
| 主题规格 | 浅/深色各 12 个语义颜色，背景、字体、密度、圆角选项 | 后端 JSON 列 |
| 运行时语义变量 | `--fs-color-*`、`--fs-background-*`、`--fs-font-*`、`--fs-space-*` 等 | 由规格安全计算 |
| 组件样式 | 按钮、输入框、面板、稿纸、对话、私下/导演/桌外场景、图谱 | 只引用语义变量 |

`--ty-*`、`--accent` 等历史变量只作为兼容别名保留，由主题包统一生成。现有 UI 与页面样式已转向 `--fs-*`。页面的网格宽度、图标几何与响应式断点仍属于布局，不存成可执行 CSS 模板。

故事内颜色与背景作用于整个界面；字体、间距、密度和圆角仅写入稿纸/剧场阅读面。`density` 调整阅读面间距和控件高度，不缩小正文，应用控件尺寸保持默认。`typography` 选择安全的本地字体栈；圆角选项映射到小/中/大三档。错误、提醒、成功和提示保留各自的语义颜色，不全部变成主色。

## 3. ThemeSpec v1

```ts
interface ThemeSpec {
  version: 1;
  light: ThemePalette;
  dark: ThemePalette;
  background: {
    kind: "solid" | "gradient" | "pattern";
    color: string;             // #RRGGBB
    secondary: string;         // #RRGGBB
    angle: number;             // 0–360
    pattern: "none" | "grain" | "grid";
    opacity: number;           // 0–1，作为背景强度
  };
  typography: "sans" | "serif";
  density: "comfortable" | "compact";
  radius: "soft" | "square" | "round";
}
```

每个 `ThemePalette` 含 `background / surface / panel / text / muted / border / accent / accent_text / danger / success / warning / info`。规格只接受六位十六进制颜色与受限枚举，拒绝未知字段及任意 CSS、HTML、脚本、URL 或字体导入。当前背景是程序生成的纯色、渐变与纹理；照片、插画及远程资源不属于 v1。

渲染器会约束浅/深色纸面的亮度并校正文字与按钮对比度；背景混色、中间渐变色、状态底色也参与可读性检查。存储值保留用户选择，展示值可能经过校正。未知规格版本或异常字段在渲染侧安全回退；服务端写入严格校验。

## 4. 数据库与共享

Alembic 修订 `0003_story_themes` 新增：

| 表 | 主键与字段 | 行为 |
| --- | --- | --- |
| `theme_templates` | id、name、description、spec_json、builtin、created_at、updated_at | 启动时幂等安装 5 套模板；作者可创建共享模板 |
| `story_themes` | channel_id、template_id、name、spec_json、source、revision、created_at、updated_at | 每个故事一份完整快照；revision 条件更新 |

`story_themes.channel_id` 引用故事，删除故事时级联删除主题。`template_id` 记录模板来源；主题保存完整规格，即使未来模板改变也不联动覆盖故事。微调后 `source=custom`，仍可保留来源信息。分享只复制显示规格与用户填写的名称/说明，不包含正文、提示词或世界设定。

“共享”范围为同一 Fireside 后端工作空间。使用该工作空间的作者能选到数据库中的共享模板。v1 不提供跨安装云目录；没有外部上传或发布动作。

## 5. 生成与生命周期

1. 创建故事时，在原有事务中初始化主题。向导默认自动生成，也可用 `theme_template_id` 指定共享模板。模板不存在则整体回滚本次故事创建。
2. 自动配色使用故事名称、世界描述和近期公屏叙事，以确定性规则选择色系并细调色相。新故事没有正文时仍可生成。同一素材产生相同结果，不调用模型、不产生模型费用。
3. 公开正文仅取主公屏的叙事类型及所有当前席位均可见的事件；私聊、独白、导演备注和受限受众不参与生成。上下文不写入主题或模板，也不返回客户端。
4. 旧故事首次读取时在短事务内幂等补齐主题。已有主题始终保留，不随每轮演出或页面加载自动覆盖。
5. 作者点击“按故事重新生成”时重新读取最新内容，替换本故事的主题。未保存微调必须先保存或撤销。
6. 舞台与剧场经过访问检查后读取同一主题。离开故事路由恢复全局回退主题；异步请求和旧路由卸载不会把主题串到另一故事。

根元素由 Theme 唯一写入：storyChromeSpec 只合并故事浅/深配色与背景；useStoryThemeSurface 仅写 surfaceThemeVariables 的排版与几何变量。StoryThemeBinding 在当前视角作用域读取主题与身份，二者就绪或 800ms 到期后一起发布到 activeStory。跨故事等待期间保持旧主题，离开故事才恢复默认，旧拥有者不能清掉新路由状态。

THEME_TRANSITION_TOKENS 的字面颜色与背景角度通过 @property 注册，在根元素过渡约 700ms，减少动态效果时为 0s。纯色、渐变、点纹与网格共用固定背景图，起止颜色、角度与纹理透明度插值；编辑器预览保持即时。meta theme-color 跟随根主题。细节与性能门槛见 [12](12-story-shell-and-stage.md) §3；`theme-transition.spec.ts` 与 `access-scale.spec.ts` 覆盖跨故事不闪默认色、几何不变及 5000 条事件的过渡记录。

浅色/深色/跟随系统继续使用个人偏好，与故事主题规格分开。编辑面板里的浅/深色切换只控制编辑和预览，不改变个人偏好。

## 6. REST 契约

所有路径以 `/api/v1` 为前缀，模板列表返回数组。

| 方法与路径 | 请求 | 响应/权限 |
| --- | --- | --- |
| `GET /themes/templates` | — | ThemeTemplate[]；作者 |
| `POST /themes/templates` | name、description、spec | ThemeTemplate；作者 |
| `GET /channels/{id}/theme` | — | StoryTheme；作者或该故事授权席位 |
| `PUT /channels/{id}/theme` | name、spec、expected_revision | StoryTheme；作者 |
| `POST /channels/{id}/theme/apply` | template_id、expected_revision | StoryTheme；作者 |
| `POST /channels/{id}/theme/generate` | expected_revision | StoryTheme；作者；仅首次初始化可省版本 |

StoryTheme 包含 channel_id、template_id、name、spec、source、revision 与时间戳。已存在主题的全部写入按 `expected_revision` 比较并原子递增；过期写入返回 `409 / E_THEME_CONFLICT`，不会静默覆盖。

前端查询缓存也保持 revision 单调增加，防止较早发出的读取响应覆盖较晚保存的主题。冲突或后台刷新失败时保留编辑草稿，用户可以明确选择载入最新主题。

## 7. 验证

- 主题核心：异常输入、未来规格回退、CSS 注入拒绝、浅/深色对比度、背景与排版、局部预览隔离、乱序清理与原样恢复。
- 前端状态：旧读取/旧写入响应不能让主题版本回退；切换故事不沿用其他故事的版本。
- 后端：模板持久化和独立快照、幂等初始化、生成可复现与私密内容隔离、所有写接口的版本冲突、席位权限、数据库迁移与创建回滚。
- 集成：新故事向导、预览/保存/刷新、共享后复用、浅深色切换、离开故事恢复书房主题。

主题默认值变动后需运行 `pnpm --filter @fireside/theme tokens`，保持 CSS 回退文件与运行时生成器同源。
