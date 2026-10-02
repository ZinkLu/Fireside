"""LlmExtractor：purpose 与受限输出；模型调用带 job_id（INV-9）；不在写事务内（步进结构）。"""

from __future__ import annotations

from fireside_store.orm.transaction import transaction_scope

from fireside_store.testing import make_env

from fireside_import import ImporterRegistry, LlmExtractor, RulebookImporter, continue_import, start_rulebook_import


class Gw:
    def __init__(self):
        self.calls = []

    async def call(self, purpose, messages, *, ctx, output_schema=None, **kw):
        job_id = ctx.job_id if hasattr(ctx, "job_id") else ctx["job_id"]
        self.calls.append((purpose, job_id))
        return output_schema.model_validate({"entities": [], "facts": [{"statement": "雾中会迷路"}]}), None


async def test_llm_extractor_purpose_and_attribution(env):
    async with env.write() as u:
        job = await start_rulebook_import(u, "# 总则\n雾中会迷路。".encode(), filename="r.md")
    gw = Gw()
    reg = ImporterRegistry.default(extractor=LlmExtractor(gw), load_entry_points=False)
    assert reg.kinds() == ["rulebook"] and reg.for_filename("x.md") == ["rulebook"]
    assert isinstance(reg.get("rulebook"), RulebookImporter)
    done = await continue_import(env.repos, transaction_scope, job.id, reg.get("rulebook"))
    assert done.status == "proposed" and gw.calls == [("rulebook_extract", job.id)]
    assert done.stats.extract_calls == len(gw.calls)
