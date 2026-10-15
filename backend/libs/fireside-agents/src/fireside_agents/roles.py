"""各角色实例（20-agents.md §3.1）。提示词是实施细节；这里只保证设计要求写进提示词的约束：

- 演员只知道自己知道的（INV-1 由输入构造保证，提示词只是重申）；不替别人说话或行动；
- 导演"给梗概不给台词"、不泄露其他席位的指令（PRD §8.2 规则一）；
- 旁白在编剧写法下绝不含方向原文（D-010：方向原文根本不传给旁白的开场调用，见 rehearsal）；
- 总结：闸一（约束未来吗）、报告偏离不复述剧情、偏离两类定义、facts_invoked 含义（PRD §7.1 / §8.4）。
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence

from fireside_llm import CallContext, Gateway

from fireside_agents.config import AgentsConfig
from fireside_agents.contracts import SeatInfo, TurnHints, participating_cast_text
from fireside_agents.drafts import TurnDrafter, text_projector
from fireside_agents.instance import AgentInstance, InstanceResult
from fireside_agents.loop import AgentLoop
from fireside_agents.model import AgentProfile, AgentTemplate, TraceContext
from fireside_agents.monologue import InnerContext, InnerVoice
from fireside_agents.outputs import (
    PREDICATE_HINT,
    DirectionOut,
    InstructionOut,
    NarrationOut,
    PickOut,
    SuggestionsOut,
    SummaryOut,
    TurnOutput,
)
from fireside_agents.ports import TraceSink
from fireside_agents.tools import TurnDeps

logger = logging.getLogger(__name__)


class ActorInstance(AgentInstance):
    """角色席位。工具：内心独白 / 回想 / 我知道的 / 看看四周（全部角色视角，INV-1）。"""

    purpose = "actor_turn"

    def __init__(
        self,
        profile: AgentProfile,
        *,
        gateway: Gateway,
        loop: AgentLoop,
        inner_voice: InnerVoice,
        template: AgentTemplate | None = None,
        traces: TraceSink | None = None,
        config: AgentsConfig | None = None,
    ) -> None:
        super().__init__(profile, gateway=gateway, loop=loop, template=template, traces=traces, config=config)
        self.inner_voice = inner_voice

    def _base(self, seat: SeatInfo, hints: TurnHints) -> str:
        persona_line = (
            f"你在扮演一位玩家，玩家风格：{hints.player_persona}。你操纵的角色是{seat.name}。"
            if hints.persona_kind == "player"
            else f"你是{seat.name}。"
        )
        mono = self.profile.monologue.mode
        tool = self.loop.tool_names.visible  # 提示词里的工具名按这台引擎上模型看到的写（22-tool-layer §3.4）
        # 只提本回合目录里有的工具：档案可以去掉其中几件，提到没有的工具会诱使模型调用目录外的工具（外部引擎上即中断）
        tools = set(self.agent.tools)
        lookups = "、".join(
            f"用 {tool(name)} {what}"
            for name, what in (
                ("recall", "回想"),
                ("what_i_know_about", "想想你对某人某物知道什么"),
                ("look_around", "看看四周"),
            )
            if name in tools
        )
        return "\n".join(
            line
            for line in (
                persona_line,
                "只根据下面'你知道的'和'你记得的'行动；你不知道的事，你就是不知道。不要替别人说话或行动。",
                "【本幕】按顺序标明事件类型与场合；署你名字的台词、动作是你已经说过、做过的，从那之后接着演。",
                "导演指令是意图和建议，不是已经发生的动作；不要每回合重演同一段指令。"
                "若指令与最新已发生的动作冲突，保留意图并从当前局面继续，不重置物件位置或人物行动。",
                "台词是说话人的说法或承诺，不等于其中的事已经发生；私下交流不当成当众说过。",
                "独白只是念头，包括猜测、误解和心理比喻；可以据此表达态度或决定下一步，"
                "但不能仅凭念头改变已经发生的动作、人物位置或物件状态，仍须依据可见事件续接。",
                f"当前交流范围：{hints.scope_label}。",
                "输出你这一回合说的话（speech）和 / 或做的事（action）。"
                "speech 只写角色实际说出口的内容；未说出口的动作、姿态和舞台说明写入 action。"
                "同一回合内的变化按先后写清，行动的起点、经过与结果要彼此相容。",
                "如果你的言行确立了一件会约束之后剧情的事，可以在 structured 里用实体 id 写成三元组。" + PREDICATE_HINT,
                (
                    "如果你想与本幕参与角色中的某些人私下说话，"
                    "可以在 request_sub_channel 里申请（只能申请，不能自己开）。"
                    if hints.allow_private_request
                    else "不要申请私下说话。"
                ),
                (
                    "当你的行动成败不确定时，可以在 check_request 里请求检定（skill / intent）。"
                    if hints.allow_check
                    else "不要请求检定。"
                ),
                "上一条是检定的结果，请承接它做出反应。" if hints.after_check_result else "",
                (
                    f"开口之前，可以先用 {tool('inner_monologue')} 在心里想一想；那是只有你自己知道的念头，别人听不见。"
                    if mono == "on_demand" and "inner_monologue" in tools
                    else ""
                ),
                f"需要时可以{lookups}。" if lookups else "",
            )
            if line
        )

    async def take_turn(
        self,
        context_text: str,
        seat: SeatInfo,
        hints: TurnHints,
        ctx: CallContext,
        *,
        context: TraceContext | None = None,
    ) -> InstanceResult[TurnOutput]:
        present = "、".join(f"{p.name}（席位 {p.seat_id}）" for p in hints.present)
        lens = hints.lens
        recent_inner = tuple(await lens.recent_inner(3)) if lens is not None else ()
        moment = f"当前交流范围：{hints.scope_label}。\n{participating_cast_text(present)}"
        inner_ctx = InnerContext(
            name=seat.name,
            persona=seat.persona,
            context_text=context_text,
            moment=moment,
            recent_inner=recent_inner,
        )
        drafter = TurnDrafter(hints.on_draft) if hints.on_draft is not None else None
        deps = TurnDeps(
            profile=self.profile,
            ctx=ctx,
            drafter=drafter,
            config=self.config,
            seat_lens=lens,
            inner_voice=self.inner_voice,
            inner_context=inner_ctx,
            context=context,
            dry_run=hints.dry_run,
        )
        pre_thought = ""
        if self.profile.monologue.mode == "every_turn":
            # 系统先替它想一次（AC-AGT-08）：不依赖模型会不会用工具
            pre_thought = await self.inner_voice.aspeak(
                self.profile, inner_ctx, "此刻", ctx, on_output=drafter.thought if drafter else None
            )
            deps.inner_monologues.append(pre_thought)
            if drafter is not None:
                drafter.thought_done(pre_thought)
        prompt = "\n\n".join(
            part
            for part in (
                context_text,
                f"你心里刚闪过的念头：{pre_thought}" if pre_thought else "",
                participating_cast_text(present) if present else "",
                "实体：" + "；".join(hints.entity_index) if hints.entity_index else "",
                "轮到你了。",
            )
            if part
        )
        return await self.run(
            prompt=prompt,
            base_instructions=self._base(seat, hints),
            output_type=TurnOutput,
            deps=deps,
            on_output=drafter.output if drafter is not None else None,
        )


class DirectorInstance(AgentInstance):
    purpose = "director_instruct"

    BASE = (
        "你是导演。根据本幕方向，给指定的一位演员写一段幕前指令：只写梗概与意图（他想要什么、可以怎么做），"
        "绝不写台词；不要透露给其他演员的指令；占位符（如'必须有人背叛'）缺省不指派给具体的人。"
        "给你的设定与经过只是这位演员知道、看见的；不要替他补上他不知道的事实或别人心里的事。"
        "续接前幕已发生的事；历史窗口被省略不代表演员不知道，不把已披露或已承诺的事重置为首次发生。"
        "人物台词中的自述只代表该人物的说法，不当作已核实事实；已给的生效设定优先。"
        "执行范围只供你规划指令，不把调度说明或系统约束写给角色。"
    )

    async def instruct(
        self,
        direction_text: str,
        placeholders: str,
        digest_text: str,
        seat: SeatInfo,
        deps: TurnDeps,
        *,
        on_text: Callable[[str], None] | None = None,
    ) -> str:
        """``on_text`` 收到指令已经写出的部分（草稿，D-070）。"""
        prompt = (
            f"本幕方向：{direction_text}\n占位：{placeholders or '无'}\n\n{digest_text}\n\n"
            f"这段指令给：{seat.name}（{seat.persona}）"
        )
        res = await self.run(
            prompt=prompt,
            base_instructions=self.BASE,
            output_type=InstructionOut,
            deps=deps,
            on_output=text_projector(on_text, field="instruction") if on_text is not None else None,
        )
        return res.output.instruction.strip() or f"这一幕里，{seat.name}按自己的想法行动。"

    async def pick_next(self, digest_text: str, candidates: Sequence[SeatInfo], deps: TurnDeps) -> str:
        prompt = digest_text + "\n\n下一个由谁行动？候选：" + "、".join(f"{c.name}={c.seat_id}" for c in candidates)
        res = await self.run(
            prompt=prompt,
            base_instructions="你是导演，决定下一个由谁行动。只回答候选里的一个席位 id。",
            output_type=PickOut,
            deps=deps,
        )
        return res.output.seat_id


class NarratorInstance(AgentInstance):
    purpose = "narrator"

    BASES = {
        "scene_opening": "你是旁白。用两三句话交代场景：时间、地点、气氛、谁在场。不要替角色做决定，不要预告剧情走向，"
        "不要暗示给你的设定以外的事。",
        "obstacle": "你是主持人。把下面这道障碍以公开的方式呈现给在场所有角色，描述局面，不要替角色做决定。",
        "interlude": "你是旁白。用一两句话承接刚才发生的事。",
    }

    async def narrate(
        self,
        kind: str,
        source_text: str,
        digest_text: str,
        deps: TurnDeps,
        *,
        on_text: Callable[[str], None] | None = None,
    ) -> str:
        """``on_text`` 收到旁白已经写出的部分（草稿，D-070）。"""
        res = await self.run(
            prompt=f"{source_text}\n\n{digest_text}",
            base_instructions=self.BASES.get(kind, "你是旁白。"),
            output_type=NarrationOut,
            deps=deps,
            on_output=text_projector(on_text) if on_text is not None else None,
        )
        return res.output.text.strip() or "（夜色渐深。）"


class SummarizerInstance(AgentInstance):
    purpose = "summary"

    BASE = "\n".join(
        [
            "你在给一幕推演做总结，只输出三项：",
            "1. achievement：方向里的每个目标达成了吗（achieved/partial/missed），给出证据事件 id；",
            "2. deviations：报告偏离，不复述剧情。within_direction = 在方向允许范围内的意外；"
            "outside_direction = 越出了方向；",
            "3. candidates：值得记成设定的新事实。闸一：只收'会约束未来'的事（例：'守卫被杀'约束未来；"
            "'他咳嗽了一声'不约束）。每条给出 gate1_reason 与证据事件 id，可选三元组。" + PREDICATE_HINT,
            "另外列出 facts_invoked：本幕里哪些既有设定实际起了作用（用设定 id）。",
            "不要输出设定的归属与知晓者——那由系统根据出处计算。",
            "输入的每条事件附有原文与来源元信息：按 author_seat_id / author_entity_id 区分作者，同名角色也不能混用"
            "（元信息只用于判断，不要写进 candidates 的陈述）；"
            "区分作者直接自述与转述、引文：直接自述中的第一人称归于作者，引文中的第一人称按原文指代，"
            "不要把甲的经历写成乙的经历。",
            "candidates 可以来自主场或私下事件，但只写证据实际支持的内容。台词里的自述先记为该人物的说法；"
            "承诺、打算不等于已经完成，导演指令不等于已经发生；没有其他证据支持时不要改写成客观事实。",
            "条件与未决状态必须原样保留：'如果…就…'、'愿/打算/待…/尚未'、本人'未认未否'的指称，"
            "都不得写成既成事实；status_is 与 holds 只用于当场已发生或本人已确认的状态，"
            "意愿用 wants、承诺用 owes、说法保留'声称/自述'限定。",
            "导演指令（direction_note）与内心独白不是世界里发生的事，绝不能作为 candidates 的证据事件 id。",
            "场合不等于受众：知晓者按证据事件的 audience_seat_ids 计算。只引用真正支持该陈述的事件，"
            "不要混入无关的公开事件扩大知晓范围，也不要把既有秘密或没说出口的念头补进候选。",
        ]
    )

    async def summarize(
        self,
        direction_text: str,
        event_lines: Sequence[str],
        fact_lines: Sequence[str],
        entity_index: Sequence[str],
        deps: TurnDeps,
    ) -> InstanceResult[SummaryOut]:
        prompt = "\n\n".join(
            [
                f"本幕方向：{direction_text or '（无）'}",
                "本幕发生的事：\n" + "\n".join(event_lines),
                "既有设定：\n" + "\n".join(fact_lines),
                "实体：" + "；".join(entity_index),
            ]
        )
        return await self.run(prompt=prompt, base_instructions=self.BASE, output_type=SummaryOut, deps=deps)


class DirectionAssistantInstance(AgentInstance):
    purpose = "direction_suggest"

    BASE = (
        "你在帮作者想下一幕的方向。沿着指定的分歧方向，为每个允许的取值各写一条方向："
        "给意图不给台词；每条一两句。axis_value 必须原样取自允许的取值。"
    )

    async def suggest(self, axis: str, values: Sequence[str], digest_text: str, deps: TurnDeps) -> SuggestionsOut:
        prompt = f"分歧方向：{axis}\n允许的取值：{'、'.join(values)}\n\n{digest_text}"
        return (
            await self.run(prompt=prompt, base_instructions=self.BASE, output_type=SuggestionsOut, deps=deps)
        ).output


class DriverInstance(AgentInstance):
    purpose = "driver_autopilot"

    async def propose(self, kind: str, digest_text: str, deps: TurnDeps) -> DirectionOut:
        base = "你坐在驱动席上，为下一幕写方向。" + (
            "写成目的地：这一幕要走到哪里，给意图不给台词。"
            if kind == "destination"
            else "写成障碍：这一幕角色们要面对什么局面，不规定他们怎么应对。"
        )
        return (await self.run(prompt=digest_text, base_instructions=base, output_type=DirectionOut, deps=deps)).output


__all__ = [
    "ActorInstance",
    "DirectionAssistantInstance",
    "DirectorInstance",
    "DriverInstance",
    "NarratorInstance",
    "SummarizerInstance",
]
