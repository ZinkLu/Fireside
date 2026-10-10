"""离线 ``test`` 模型下的创作助手应答：``FIRESIDE_MODEL=test`` 时也能走通完整的创作与审阅流程。

应答读请求里的真实世界上下文（``GenerationRequest``），产出可审阅、可采纳的确定性内容，内容只供功能验证。
组合根调用 ``install()`` 把它登记到 ``fireside_llm`` 的测试提供方：llm 不认识创作助手的请求格式，
这份知识只留在本包里（请求模型、缺省提示词与应答在同一个包内一起演进）。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from fireside_llm import Message, Purpose
from fireside_llm.testing import TestProviderControl
from pydantic import ValidationError

from fireside_authoring.application.prompts import FRAMEWORK_PROMPT
from fireside_authoring.domain.model import AuthoringOutput, Citation, GenerationRequest, Operation, ProfileDraft

logger = logging.getLogger(__name__)

_NOTICE = "离线测试提供方的内容仅供功能验证。"
_ENTRY_NAMES = {
    "character": "巡行者",
    "place": "边境驿站",
    "item": "星图碎片",
    "faction": "档案议会",
    "concept": "记忆契约",
}


def install() -> None:
    """把创作助手的两个用途登记到测试提供方（重复调用只是覆盖）。"""
    for purpose in (Purpose.authoring_chat, Purpose.authoring_generate):
        TestProviderControl.register_responder(purpose, respond)


def respond(messages: Sequence[Message], seed: int) -> str:
    request = _request(messages)
    if request is None:
        logger.warning("offline authoring responder found no generation request")
        return AuthoringOutput(answer="没有读到创作请求。" + _NOTICE).model_dump_json()
    citation_ids = tuple(source.id for source in request.sources[:4])
    if request.mode == "ask":
        output = _answer(request.sources, citation_ids)
    elif request.entity_id is None and not request.selected_text.strip() and request.prompt == FRAMEWORK_PROMPT:
        output = _framework(request, seed, citation_ids)
    else:
        output = _entry(request, seed, citation_ids)
    logger.debug("offline authoring response mode=%s operations=%d", request.mode, len(output.operations))
    return output.model_dump_json(exclude_none=True)


def _request(messages: Sequence[Message]) -> GenerationRequest | None:
    """最后一条能解析成 ``GenerationRequest`` 的 user 消息（历史里的 user 消息是纯文本）。"""
    for message in reversed(messages):
        if message.role != "user":
            continue
        try:
            return GenerationRequest.model_validate_json(message.content)
        except ValidationError:
            continue
    return None


def _answer(sources: tuple[Citation, ...], citation_ids: tuple[str, ...]) -> AuthoringOutput:
    if not sources or (len(sources) == 1 and not sources[0].excerpt):
        answer = "当前世界还没有词条或基础设定。可以先创建人物、地点或一条世界规则。"
    else:
        answer = "当前 Base Wiki 中的资料：\n" + "\n".join(f"{s.label}：{s.excerpt[:500]}" for s in sources[:4])
    return AuthoringOutput(answer=answer, citation_ids=citation_ids)


def _entry(request: GenerationRequest, seed: int, citation_ids: tuple[str, ...]) -> AuthoringOutput:
    kind = request.kind or "concept"
    label = request.selected_text.strip()[:100] or (
        f"{request.world_name}·{_ENTRY_NAMES.get(kind, '设定')} {seed % 10000:04}"
    )
    summary = f"{label}与现有世界的历史和规则相关。它为居民提供信息交换与合作的机会，也带来资源分配的分歧。"
    if request.prompt:
        summary += "\n创作要求：" + request.prompt[:600]
    if request.entity_id:
        operation = Operation(action="update_entity", entity_id=request.entity_id, summary=summary)
    else:
        profile = (
            ProfileDraft(
                persona="谨慎，重视承诺",
                voice="说话简洁，先确认事实",
                motivation="寻找失散同伴并保护自己的记录",
                initial_beliefs=(),
                play_notes="遇到新的证据时愿意调整判断",
            )
            if kind == "character"
            else None
        )
        operation = Operation(action="create_entity", kind=kind, name=label, summary=summary, profile=profile)
    return AuthoringOutput(
        answer="已生成待审阅的词条草稿。" + _NOTICE, operations=(operation,), citation_ids=citation_ids
    )


def _framework(request: GenerationRequest, seed: int, citation_ids: tuple[str, ...]) -> AuthoringOutput:
    """空白世界的基础框架：世界简介、地点、组织、一条关系与一条核心规则。"""
    place = f"边境档案站 {seed % 10000:04}"
    faction = f"行路人议会 {seed % 10000:04}"
    previous = next((s.excerpt for s in request.sources if s.kind == "world"), "")
    # 关系谓词只从请求给出的可用谓词里挑，不假设世界的谓词表。
    predicate = "owns" if "owns" in request.predicates else next(iter(request.predicates), None)
    relation = (
        Operation(
            action="create_fact",
            statement=f"{faction}共同管理{place}。",
            subject=faction,
            predicate=predicate,
            object=place,
        )
        if predicate
        else Operation(action="create_fact", statement=f"{faction}共同管理{place}。")
    )
    operations = (
        Operation(
            action="update_world",
            description=previous
            + "\n"
            + request.world_name
            + "的居民依靠跨地区传递的档案维持合作。旧记录与新证据发生冲突时，各地必须共同核验。",
        ),
        Operation(
            action="create_entity",
            kind="place",
            name=place,
            summary="设在交通交汇处的公共档案站，保存各地通行记录，也为旅人提供短期庇护。",
        ),
        Operation(
            action="create_entity",
            kind="faction",
            name=faction,
            summary="由各地代表组成，负责核对档案与调解边境通行争议；成员对公开记录的范围存在分歧。",
        ),
        relation,
        Operation(action="create_fact", statement="公共档案的修改必须留下旧版本，并由来自两个不同地区的见证人签署。"),
    )
    return AuthoringOutput(
        answer="已生成世界简介、地点、组织、关系和核心规则，等待审阅。" + _NOTICE,
        operations=operations,
        citation_ids=citation_ids,
    )
