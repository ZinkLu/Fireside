"""创作工具只定义一次；所有运行引擎经同一个工具宿主使用同一组 LoopTool（22-tool-layer.md）。

工具函数只做业务：上限、取消、状态文字与调用记录都在工具宿主（``fireside_agents.tool_host.ToolHost``）里；
状态文字声明在工具定义上（``define_tool(..., status=…)``），由宿主在调用开始时发出。
"""

from dataclasses import dataclass, field

from fireside_agents.loop import LoopTool
from fireside_agents.tools import TurnDeps, check_tool_names, define_tool
from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import WorldId
from pydantic import TypeAdapter

from fireside_authoring.application.reading import AuthoringReadService
from fireside_authoring.domain.model import Citation

PAGE_CHARS = 12000


@dataclass(kw_only=True)
class AuthoringTools:
    world_id: WorldId
    sources: tuple[Citation, ...]
    reader: AuthoringReadService
    seen: list[Citation] = field(default_factory=list)
    stories: dict[tuple[str, str], Citation] = field(default_factory=dict)

    def page(self, source: Citation, offset: int) -> str:
        if offset < 0:
            raise ValidationError("读取位置不能为负数")
        excerpt = source.excerpt[offset : offset + PAGE_CHARS]
        citation = source.model_copy(update={"excerpt": excerpt})
        self.seen.append(citation)
        end = offset + len(excerpt)
        more = f"\n尚未读完；继续读取 offset={end}。" if end < len(source.excerpt) else "\n已读完。"
        return citation.model_dump_json() + more

    async def search_wiki(self, deps: TurnDeps, query: str = "", offset: int = 0) -> str:
        """查询当前世界的 Wiki 名称、别名、档案和设定；空 query 列出全部，每页 20 项，offset 是条目位置。"""
        if offset < 0:
            raise ValidationError("读取位置不能为负数")
        needle = query.strip().casefold()
        matches = [c for c in self.sources if needle in (c.label + c.excerpt).casefold()]
        page = tuple(c.model_copy(update={"excerpt": c.excerpt[:600]}) for c in matches[offset : offset + 20])
        self.seen.extend(page)
        more = f"\n共 {len(matches)} 项；下一页 offset={offset + 20}。" if offset + 20 < len(matches) else "\n已列完。"
        return TypeAdapter(tuple[Citation, ...]).dump_json(page).decode() + more

    async def read_wiki(self, deps: TurnDeps, id: str, offset: int = 0) -> str:
        """读取当前世界的词条或设定完整档案（含 profile）；id 来自 search_wiki，offset 为字符位置。"""
        source = next((c for c in self.sources if c.id == id), None)
        if source is None:
            raise ValidationError("资料不在当前世界中")
        return self.page(source, offset)

    async def list_stories(self, deps: TurnDeps) -> str:
        """列出当前世界的剧本及分支 id，供审阅剧情时选择读取范围。"""
        return await self.reader.stories(self.world_id)

    async def read_story(self, deps: TurnDeps, channel_id: str, branch_id: str, offset: int = 0) -> str:
        """读取指定剧本分支的幕、席位、事件和生效设定（作者视角），offset 是字符位置；按提示继续读取。"""
        key = (channel_id, branch_id)
        if key not in self.stories:
            self.stories[key] = await self.reader.story(self.world_id, channel_id, branch_id)
        return self.page(self.stories[key], offset)

    def library(self) -> tuple[LoopTool, ...]:
        return tuple(
            define_tool(fn, status=status)
            for fn, status in (
                (self.search_wiki, "正在查找世界资料…"),
                (self.read_wiki, "正在阅读词条…"),
                (self.list_stories, "正在查看剧本列表…"),
                (self.read_story, "正在阅读剧本…"),
            )
        )


#: 创作工具的规范名（与 ``AuthoringTools.library`` 同一组方法）；导入期自检：合规、不与角色工具重名（AC-TOOL-11）。
TOOL_NAMES: tuple[str, ...] = check_tool_names(
    fn.__name__
    for fn in (
        AuthoringTools.search_wiki,
        AuthoringTools.read_wiki,
        AuthoringTools.list_stories,
        AuthoringTools.read_story,
    )
)
