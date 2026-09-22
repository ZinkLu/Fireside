"""actor / summarizer 协议的 pydantic-ai 实现。"""

from pydantic_ai import Agent
from fireside_world import CharacterProfile

from fireside_rehearsal.actor import ActorTurn
from fireside_rehearsal.settings import resolve_model
from fireside_rehearsal.summarizer import SummaryOutput


def build_actor_agent(profile: CharacterProfile, model: str | None = None) -> Agent[None, ActorTurn]:
    """一次性角色实例。instructions 只含角色自身档案（P2）；
    该角色"知道什么"由调用方以 hydration 投影拼进 prompt。"""
    instructions = (
        f"你在一场协作推演中扮演角色「{profile.name}」。\n"
        f"角色设定：{profile.persona}\n\n"
        "规则：\n"
        "- 只根据你（该角色）知道的信息行动，不揣测你不该知道的事。\n"
        "- 保持角色人格的一致性，允许角色有错误的信念。\n"
        "- 输出这一轮你的动作与台词；不要旁白，不要替其他角色说话，不要复述已发生的事。\n"
        "- 用与场景一致的语言写作（中文场景用中文）。"
    )
    return Agent(resolve_model(model), output_type=ActorTurn, instructions=instructions)


def build_summarizer_agent(model: str | None = None) -> Agent[None, SummaryOutput]:
    instructions = (
        "你为一场协作推演的一幕做总结。输入是这一幕的方向与公屏记录。\n\n"
        "只输出三项，不复述剧情：\n"
        "1. 达成度：方向里的目标是否达成（achieved / partial / missed）。\n"
        "2. 偏离项：达成了但用了没想到的方式，或冒出了方向外的东西。逐条列出，没有就给空列表。\n"
        "3. 设定候选：本幕新出现的、会约束未来的事实。\n"
        "   判据：它约不约束未来？『李四走进酒馆点了杯麦酒』不进；『李四对酒精过敏』进。\n"
        "   宁缺毋滥——一次性的情节描述不要收。"
    )
    return Agent(resolve_model(model), output_type=SummaryOutput, instructions=instructions)
