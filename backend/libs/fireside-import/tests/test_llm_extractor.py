"""LlmExtractor：purpose 与受限输出；模型调用带 job_id（INV-9）；不在写事务内（步进结构）。"""

from __future__ import annotations

from fireside_import import (
    ImporterRegistry,
    ImportRunnerService,
    LlmExtractor,
    RulebookImporter,
    RulebookImportService,
    ScriptImporter,
)


class Gw:
    def __init__(self):
        self.calls = []

    async def call(self, purpose, messages, *, ctx, output_schema=None, **kw):
        job_id = ctx.job_id if hasattr(ctx, "job_id") else ctx["job_id"]
        self.calls.append((purpose, job_id))
        return output_schema.model_validate({"entities": [], "facts": [{"statement": "雾中会迷路"}]}), None


async def test_llm_extractor_purpose_and_attribution(env):
    async with env.write():
        job = await (await env.load(RulebookImportService)).start_rulebook_import(
            "# 总则\n雾中会迷路。".encode(), filename="r.md"
        )
    gw = Gw()
    rulebook = await RulebookImporter.construct(env.container, extractor=LlmExtractor(gw))
    reg = await ImporterRegistry.construct(env.container, rulebook=rulebook)
    assert reg.kinds() == ["rulebook", "script"] and reg.for_filename("x.md") == ["rulebook", "script"]
    assert reg.for_filename("x.pdf") == ["rulebook"]
    assert reg.get("rulebook") is rulebook and isinstance(reg.get("script"), ScriptImporter)
    done = await (await env.load(ImportRunnerService)).continue_import(job.id, reg.get("rulebook"))
    assert done.status == "proposed" and gw.calls == [("rulebook_extract", job.id)]
    assert done.stats.extract_calls == len(gw.calls)
