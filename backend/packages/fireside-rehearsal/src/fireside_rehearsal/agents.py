"""推演域各 agent 的 pydantic-ai 实现。prompt 只在这里写。"""

from fireside_channel import PLAYER_PERSONAS
from fireside_world import CharacterProfile
from pydantic_ai import Agent

from fireside_rehearsal.actor import ActorTurn, PlayerTurn
from fireside_rehearsal.driver import AdjudicationOutput, DirectorOutput, NarrationOutput
from fireside_rehearsal.settings import resolve_model
from fireside_rehearsal.summarizer import SummaryOutput


def build_actor_agent(
    profile: CharacterProfile,
    model: str | None = None,
    player_persona: str | None = None,
) -> Agent[None, ActorTurn]:
    """一次性角色实例。instructions 只含角色自身档案（P2）；
    该角色"知道什么"由调用方以 hydration 投影拼进 prompt。"""
    if player_persona is not None:
        persona = PLAYER_PERSONAS.get(player_persona, player_persona)
        instructions = (
            f"你是一位跑团玩家，在桌上扮演角色「{profile.name}」。\n"
            f"角色设定：{profile.persona}\n"
            f"你作为玩家的风格：{persona}\n\n"
            "规则：\n"
            "- 按你的玩家风格决定角色这一轮做什么；GM 给的是障碍，不是剧本，你不必配合任何预设走向。\n"
            "- 结果不确定的行动写进 attempt，交给 GM 判定；不要自己宣布成败。\n"
            "- 想跳出角色对同桌说的话（困惑、卡住、想跳过、对规则的疑问）写进 ooc，不要混进台词。\n"
            "- 只根据你看得见的信息行动；不要替其他角色或 GM 说话。\n"
            "- 用与场景一致的语言写作（中文场景用中文）。"
        )
        return Agent(resolve_model(model), output_type=PlayerTurn, instructions=instructions)

    instructions = (
        f"你在一场协作推演中扮演角色「{profile.name}」。\n"
        f"角色设定：{profile.persona}\n\n"
        "规则：\n"
        "- 只根据你（该角色）知道的信息行动，不揣测你不该知道的事。\n"
        "- 保持角色人格的一致性，允许角色有错误的信念。\n"
        "- 导演给你的私下提示是意图，不是台词；用你自己的方式去达成，也可以因人设而抗拒。\n"
        "- 输出这一轮你的动作与台词；不要旁白，不要替其他角色说话，不要复述已发生的事。\n"
        "- 用与场景一致的语言写作（中文场景用中文）。"
    )
    return Agent(resolve_model(model), output_type=ActorTurn, instructions=instructions)


def build_director_agent(model: str | None = None) -> Agent[None, DirectorOutput]:
    instructions = (
        "你是一场协作推演的导演助手。驱动席给了这一幕的方向，你要把它拆成给每个角色的私下提示。\n\n"
        "规则：\n"
        "- 给意图与梗概，不给台词；指定要到达哪里，不指定怎么到达。\n"
        "- 每条提示只有收到它的角色能看见：不要把一个角色不知道的秘密写进他的提示里。\n"
        "- 方向里的占位（如『必须有人背叛张三』）落到某个具体角色的提示上，别的角色不知道。\n"
        "- 不需要参与这一幕推动的角色，可以只给一句符合人设的状态提示。\n"
        "- 每个在场角色都要有一条，角色名与名单完全一致。"
    )
    return Agent(resolve_model(model), output_type=DirectorOutput, instructions=instructions)


def build_narrator_agent(model: str | None = None, trpg: bool = False) -> Agent[None, NarrationOutput]:
    if trpg:
        instructions = (
            "你是跑团的 GM，负责旁白。把 GM 设下的障碍描述给玩家：场景、在场的人、可以观察到的状况。\n"
            "- 不给解法，不透露难度数值，不替玩家的角色做任何事。\n"
            "- 三到五句，具体、可感，给玩家可以互动的抓手。"
        )
    else:
        instructions = (
            "你是一场协作推演的旁白。为这一幕开场写一段所有在场者都能看见的描述：时间、地点、环境、"
            "在场的人和可以观察到的状况。\n"
            "- 驱动席的方向是给你的背景，不是要你宣布的内容：不要透露任何人的意图、秘密或这一幕要到达哪里。\n"
            "- 不替角色说话或行动。两到四句。"
        )
    return Agent(resolve_model(model), output_type=NarrationOutput, instructions=instructions)


def build_adjudicator_agent(model: str | None = None) -> Agent[None, AdjudicationOutput]:
    instructions = (
        "你是跑团的裁定助手。给一次尝试定检定项与难度（5–25）。\n"
        "- 依据 GM 设下的障碍与世界设定；障碍里写明了难度就用它。\n"
        "- 只定检定项与难度，不判结果——骰子由系统掷。"
    )
    return Agent(resolve_model(model), output_type=AdjudicationOutput, instructions=instructions)


def build_summarizer_agent(model: str | None = None, trpg: bool = False) -> Agent[None, SummaryOutput]:
    deviation_hint = (
        "   TRPG 模式下偏离项是测试信号：玩家绕过了障碍、没去 GM 预想的地方、卡住了，都要列出。\n" if trpg else ""
    )
    instructions = (
        "你为一场协作推演的一幕做总结。输入是这一幕的方向、编号的既有设定，以及这一幕全部场景的记录"
        "（含私下场景——作者始终全知）。\n\n"
        "只输出以下内容，不复述剧情：\n"
        "1. 达成度：方向里的目标是否达成（achieved / partial / missed）。\n"
        "2. 偏离项：达成了但用了没想到的方式，或冒出了方向外的东西。逐条列出，没有就给空列表。\n"
        f"{deviation_hint}"
        "3. 设定候选：本幕新出现的、会约束未来的事实。\n"
        "   判据：它约不约束未来？『李四走进酒馆点了杯麦酒』不进；『李四对酒精过敏』进。\n"
        "   宁缺毋滥——一次性的情节描述不要收；既有设定里已有的不要重复。\n"
        "   若它与某条既有设定矛盾，在 contradicts 里填那条的编号。\n"
        "4. 终止：本幕发生的事让哪些既有设定不再成立（守卫被杀 → 『守卫在门口』失效）。只列确实失效的。\n"
        "5. 引用：本幕里被用到、产生了后果或约束了角色行为的既有设定编号。只提到名字不算。"
    )
    return Agent(resolve_model(model), output_type=SummaryOutput, instructions=instructions)
