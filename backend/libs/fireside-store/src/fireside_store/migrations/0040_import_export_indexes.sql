-- export / import 作业的查询索引（transfer 段 0040–0049）
CREATE INDEX IF NOT EXISTS idx_exports_status ON exports(status, created_at);
CREATE INDEX IF NOT EXISTS idx_imports_status ON imports(status, created_at);
CREATE INDEX IF NOT EXISTS idx_imports_world ON imports(world_id);
CREATE INDEX IF NOT EXISTS idx_import_items_dedupe ON import_items(job_id, dedupe_key);
CREATE INDEX IF NOT EXISTS idx_import_chunks_status ON import_chunks(job_id, status, idx);
