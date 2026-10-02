"""export 配置段（YAML: ``export:``）。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ExportConfig(BaseModel):
    exports_dir: str | None = Field(default=None, description="产物目录；缺省 $FIRESIDE_HOME/exports")
    retention_days: int | None = Field(default=None, description="产物保留天数；缺省不自动清理")
    prose_polish_default: bool = Field(default=False, description="新建导出时润色开关的缺省值")
    polish_batch_size: int = Field(default=20, ge=1, le=100)
    load_entry_points: bool = Field(default=True, description="是否加载 fireside.renderers 扩展渲染器")
