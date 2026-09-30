"""测试夹具：内存存储 + 脚本化模型。

脚本化模型按 agent 的输出类型（ActorTurn / SummaryOutput / ……）分派，可以逐类覆盖返回值，
并记下每类 agent 收到的 prompt——可见性测试靠它断言"不该知道的没进 context"。
"""

from collections import defaultdict
from collections.abc import Callable
from typing import Any

import pytest
from fireside_rehearsal import register_model
from fireside_server.container import Container
from fireside_server.seed import seed_if_empty
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

Handler = Callable[[str, str], dict[str, Any]]  # (prompt, instructions) → 输出参数

DEFAULTS: dict[str, dict[str, Any]] = {
    "DirectorOutput": {"notes": []},
    "NarrationOutput": {"text": "雾很大，渡口的灯笼在风里晃。"},
    "ActorTurn": {"action": "点了点头", "dialogue": "嗯。"},
    "PlayerTurn": {"action": "", "dialogue": "走吧。", "attempt": "", "ooc": ""},
    "AdjudicationOutput": {"skill": "力量", "difficulty": 10},
    "SummaryOutput": {
        "attainment": "achieved",
        "deviations": [],
        "fact_candidates": [],
        "terminations": [],
        "referenced_facts": [],
    },
    "MatchOutput": {"pairs": []},
}


class Script:
    def __init__(self) -> None:
        self.handlers: dict[str, Handler] = {}
        self.prompts: dict[str, list[str]] = defaultdict(list)
        self.instructions: dict[str, list[str]] = defaultdict(list)

    def on(self, output: str, handler: Handler | dict[str, Any]) -> None:
        self.handlers[output] = handler if callable(handler) else (lambda _p, _i, h=handler: h)

    def model(self) -> FunctionModel:
        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            tool = info.output_tools[0]
            title = tool.parameters_json_schema.get("title", "")
            prompt = "\n".join(
                str(part.content)
                for message in messages
                for part in getattr(message, "parts", [])
                if isinstance(part, UserPromptPart)
            )
            instructions = next((m.instructions for m in reversed(messages) if getattr(m, "instructions", None)), "")
            self.prompts[title].append(prompt)
            self.instructions[title].append(instructions or "")
            handler = self.handlers.get(title)
            args = handler(prompt, instructions or "") if handler else DEFAULTS[title]
            return ModelResponse(parts=[ToolCallPart(tool.name, args)])

        return FunctionModel(respond)


@pytest.fixture(autouse=True)
def memory_db(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIRESIDE_DB", ":memory:")


@pytest.fixture
def script() -> Script:
    s = Script()
    register_model("scripted", s.model())
    return s


@pytest.fixture
def container() -> Container:
    c = Container()
    seed_if_empty(c)
    return c


class World:
    """示例世界的便捷访问。"""

    def __init__(self, c: Container) -> None:
        self.c = c
        channels = c.channels.list_channels()
        self.drama = next(ch for ch in channels if ch.mode == "screenwriter")
        self.table = next(ch for ch in channels if ch.mode == "trpg")
        self.main = c.timeline.canon(self.drama.id)
        self.first_table = c.timeline.canon(self.table.id)
        by_name = {ch.name: ch for ch in c.worlds.list_characters(self.drama.world_id)}
        self.zhang = by_name["张铁生"]
        self.liu = by_name["柳先生"]
        self.qin = by_name["秦捕头"]

    def fact(self, statement: str):  # noqa: ANN201
        return next(f for f in self.c.wikipedia.list_facts(self.drama.world_id) if f.statement == statement)

    def seat(self, channel_id: str, character_id: str):  # noqa: ANN201
        return next(s for s in self.c.channels.list_seats(channel_id) if s.character_id == character_id)


@pytest.fixture
def w(container: Container) -> World:
    return World(container)
