// export 域：与 backend/packages/fireside-export 一一对应。
// 模组 = 世界层 fact；剧本 = fact + event。导出是查询，不是生成。

import type { Event } from "./channel";
import type { Fact } from "./world";

export interface ModuleExport {
  world_id: string;
  facts: Fact[];
}

export interface ScriptExport {
  branch_id: string;
  facts: Fact[];
  events: Event[];
}
