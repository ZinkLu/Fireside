"""中文描述模板与词表（PromptComposer 使用；术语与前端 i18n 共用）。"""

from __future__ import annotations

from collections.abc import Mapping

SEP = "，"
END = "。"

HEAD: Mapping[str, str] = {
    "portrait": "人物画像",
    "scene": "场景图",
    "cover": "封面插画",
    "bgm": "配乐",
    "ambience": "环境音",
    "sfx": "音效",
    "voice": "配音",
}

KIND_WORD: Mapping[str, str] = {
    "character": "人物",
    "place": "地点",
    "item": "物件",
    "faction": "势力",
    "concept": "概念",
}

# 外貌属性键白名单（英文键与中文键都认）→ 中文标签
APPEARANCE_KEYS: Mapping[str, str] = {
    "appearance": "外貌",
    "外貌": "外貌",
    "age": "年龄",
    "年龄": "年龄",
    "gender": "性别",
    "性别": "性别",
    "build": "体型",
    "体型": "体型",
    "clothing": "衣着",
    "衣着": "衣着",
    "hair": "发型",
    "发型": "发型",
    "eyes": "眼睛",
    "眼睛": "眼睛",
    "species": "种族",
    "种族": "种族",
}

# 画像只取这些谓词的公共设定
PORTRAIT_PREDICATES: frozenset[str] = frozenset({"has_trait", "member_of", "status_is"})

SCENE_LABELS: Mapping[str, str] = {
    "place": "地点",
    "time": "时间",
    "setting": "环境",
    "present": "在场",
    "direction": "这一幕",
}

# 情绪词表：关键词 → 情绪词（配乐 / 环境音描述）
MOOD_TABLE: tuple[tuple[tuple[str, ...], str], ...] = (
    (("夜", "深夜", "午夜", "黄昏"), "幽暗、静谧"),
    (("雨", "雷"), "潮湿、阴郁"),
    (("雾",), "朦胧、迷离"),
    (("酒馆", "集市", "宴"), "嘈杂、温暖"),
    (("港", "海", "码头", "船"), "海风、远处的汽笛"),
    (("战", "打斗", "追", "逃"), "紧张、急促"),
    (("葬", "死", "墓"), "哀伤、肃穆"),
    (("清晨", "早", "晨"), "清冷、舒缓"),
    (("森林", "林", "山"), "空旷、自然"),
)
DEFAULT_MOOD = "克制、带一点悬疑"

AUDIO_HINT: Mapping[str, str] = {
    "bgm": "器乐，可循环，无人声",
    "ambience": "环境底噪，可循环，无旋律",
}

POLISH_SYSTEM = (
    "你是一名提示词编辑。把用户给的中文描述改写为面向图像或音乐生成模型的一段描述："
    "保留其中全部要素，不新增任何设定、人物关系或情节，不加入原文没有的秘密信息；"
    "只输出改写后的描述本身。"
)
POLISH_USER = "用途：{purpose}\n原描述：{text}"
