# 本地作品与固定版本（v1）

本工作空间的作者可以把模组或已定稿剧本保存为作品版本。作品库不是外部市场；v1 全部端点要求作者视角，访客与角色视角返回 `E_VISIBILITY_DENIED / 403`。阅读内容是固定的公开投影，排除主持资料、秘密设定、私下场次、作者批注与用量；取用的完整资料仍受新剧本的邀请和知晓范围约束。

## 1. 固定快照与取用

- 模组保存世界层设定的初始值；取用后创建独立世界、剧本与首幕草稿。
- 剧本保存一条版本线截至指定已定稿幕的历史；不含草稿。取用后复制这段已定稿历史并打开下一幕草稿，继续推演。
- 版本有从 1 开始的递增编号，内容、阅读文本与素材 bundle 一旦保存不可修改。作品保留名称和说明。新版本不能覆盖旧版本。
- 快照使用独立的 `publications/<version_id>/` 产物目录，数据库不依赖源世界、版本线或临时导出作业的外键。源资料修改/删除、导出删除后，固定版本仍可阅读与取用。
- 撤回只改变版本状态为 `withdrawn`：作者仍能阅读；禁止新的取用，已有游戏不受影响。
- 同一作品的重复内容拒绝 `E_PUBLICATION_DUPLICATE / 409`；没有已定稿幕的剧本拒绝 `E_VALIDATION / 400`。取用撤回版本返回 `E_PUBLICATION_WITHDRAWN / 409`。
- 所有发布、阅读与取用均不调用模型。取用创建新 id，保存来源版本；不修改原世界或作品版本。

## 2. DTO

`Work`:

```ts
type Work = {
  id: string;
  kind: 'script' | 'module';
  title: string;
  description: string;
  created_at: string;
  updated_at: string;
  versions_count: number;
  latest_version_id: string | null;
  latest_version_number: number | null;
};
```

`WorkVersion`:

```ts
type WorkVersion = {
  id: string;
  work_id: string;
  number: number;
  status: 'published' | 'withdrawn';
  created_at: string;
  withdrawn_at: string | null;
  world_id: string;
  branch_id: string | null;
  to_act_id: string | null;
  acts_count: number;
};
```

`WorkSource` 为 `{ world_id?: string, branch_id?: string, to_act_id?: string }`。模组必须提供 `world_id`；剧本必须提供 `branch_id`，省略 `to_act_id` 时取该线最后一个已定稿幕。指定的幕必须位于所选线的已定稿血统中。

## 3. REST

前缀 `/api/v1`，全部为作者权限。

| 方法/路径 | 输入 | 输出 |
|---|---|---|
| `GET /works` | 无 | `Work[]`，更新时间倒序 |
| `POST /works` | `{kind,title,description?:'',...WorkSource}` | `201 {work:Work,version:WorkVersion}` |
| `GET /works/{work_id}` | 无 | `{work:Work,versions:WorkVersion[]}`，版本编号倒序 |
| `POST /works/{work_id}/versions` | `WorkSource` | `201 WorkVersion`，种类继承作品 |
| `GET /work-versions/{version_id}` | 无 | `{work:Work,version:WorkVersion,reading:{format:'markdown',content:string}}` |
| `POST /work-versions/{version_id}/withdraw` | 空 | `WorkVersion`，重复撤回幂等 |
| `POST /work-versions/{version_id}/use` | 可为空，或 `{title?:string}` | `201 {world_id,channel_id,branch_id,act_id,source_version_id}`，id 均非 null；界面导航 `/channels/{channel_id}` |

名称去除两端空白后不得为空；未知作品/版本返回 `E_NOT_FOUND / 404`。公共阅读只返回 Markdown 文本，不向浏览器提供完整交换文档或素材生成描述。完整版本的取用只能由作者发起。
