"""界面禁用词表、弃用说法与纯文本扫描（06-glossary.md §7 / §7.1；V-8a 共享词表）。

单一事实来源是 ``design/00-foundation/06-glossary.md`` §7；本表与文档的一致性由
``fireside-kernel/tests/test_glossary.py`` 守护，改词表必须两边同步改。
正式例外（模型 / 字符 / GM / 事件 / 上下文 / 素材库模型显示名）登记在 §7 的例外清单，
由各使用方按语境放行（``extra_allowed``），不在词表里删词。
「好 / 差」（作为对作品的判断）是语义级判定，无法机械扫描，由评审把关。

``RETIRED_TERMS`` 是 §7.1「弃用的说法」：改名后的旧说法 → 现用说法（D-063）。会进界面的后端文案
（错误、doctor 提示、CLI 输出）同样不得再用旧说法；与文档的一致性同样由 ``test_glossary.py`` 守护。
"""

from __future__ import annotations

import re

FORBIDDEN_TERMS: tuple[str, ...] = (
    "commit",
    "branch",
    "HEAD",
    "merge",
    "cherry-pick",
    "diff",
    "ref",
    "checkout",
    "channel",
    "sub-channel",
    "子channel",
    "instance",
    "实例",
    "hydrate",
    "hydration",
    "权限矩阵",
    "permission matrix",
    "fact",
    "event",
    "归属层",
    "layer",
    "prompt",
    "token",
    "context",
    "LLM",
    "模型",
    "分数",
    "评分",
    "评级",
    "星级",
    "百分比质量",
    "score",
    "rating",
    "grade",
)


RETIRED_TERMS: dict[str, str] = {
    "方向与工具": "本幕工具",
    "席位与演绎": "人物操作",
    "钥匙": "API 密钥",
    "画与音": "图像与音频",
    "音与画": "图像与音频",
    "文字服务": "文本服务",
    "文字模型": "文本模型",
    "缺省": "默认",
    "平常用": "主模型",
    "轻活": "轻量模型 / 轻量任务",
    "检索用": "嵌入模型",
    "外溢": "另存",
    "写法": "模式",
    "机关": "功能",
    "阵容": "席位与 Agent",
    "收起这部剧本": "归档剧本",
    "我与数据": "通用",
    "偏好与设置": "设置",
    "书房": "首页",
    "剧本工作台": "剧本",
    "创作舞台": "舞台",
    "更多工具": "（按模块直接列出）",
    "导入作品": "导入资料",
    "起草与提案": "AI 起草",
    "Wiki": "世界 / 世界与设定",
    "演出记录": "调用记录（Agent）/ 演出内容（稿纸）",
    "平行线": "故事线",
    "对照": "对比",
    "命门": "关键幕",
    "线头": "伏笔",
    "相抵": "冲突",
    "作数": "有效 / 失效 / 以哪条为准",
    "收进世界": "加入世界设定",
    "捡回": "采纳到正传",
    "新冒出": "新设定",
    "换一条路": "从这一幕重写",
    "回去换路": "从这一幕重写",
    "发他一张链接": "创建邀请链接",
    "换成我来演": "由我扮演",
    "开演先报价": "推演前显示预估花费",
    "死设定": "闲置设定",
    "心里想": "内心独白",
}


def find_retired_text(text: str) -> list[str]:
    """在纯文本里找 §7.1 弃用的说法，返回命中的旧说法（中文按子串，英文按词边界）。"""
    hits: list[str] = []
    for term in RETIRED_TERMS:
        if term.isascii():
            if re.search(r"(?<![A-Za-z])" + re.escape(term) + r"(?![A-Za-z])", text):
                hits.append(term)
        elif term in text:
            hits.append(term)
    return hits


def find_forbidden_text(text: str, *, extra_allowed: tuple[str, ...] = ()) -> list[str]:
    """在纯文本里找禁用词，返回命中的词表项。

    英文词按词边界匹配并覆盖常见复数 / 变形（channels、facts、tokens、layers…）；
    中文词按子串匹配。``extra_allowed`` 按语境放行个别词条（§7 登记的例外）。
    """
    low = text.lower()
    hits: list[str] = []
    for term in FORBIDDEN_TERMS:
        if term in extra_allowed:
            continue
        if term.isascii():
            if re.search(r"(?<![a-z_])" + re.escape(term.lower()) + r"(?:es|s|ed|ing)?(?![a-z])", low):
                hits.append(term)
        elif term in text:
            hits.append(term)
    return hits
