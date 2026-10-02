"""import 配置段（YAML: ``import:``；根模型字段名 ``import_``）。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ImportConfig(BaseModel):
    allow_pdf: bool = Field(default=False, description="policy.import.allow_pdf（D-024）：缺省不接受 PDF")
    max_upload_mb: int = Field(default=50, ge=1)
    imports_dir: str | None = Field(default=None, description="原件目录；缺省 $FIRESIDE_HOME/imports")
    chunk_max_chars: int = Field(default=2000, ge=200, description="规则书单块字符上限（Q-013）")
    load_entry_points: bool = Field(default=True, description="是否加载 fireside.importers 扩展导入器")
