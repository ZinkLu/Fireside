"""国内厂商媒体生成提供方插件包。

四个适配器各自一个模块，``plugins`` 暴露 entry point 工厂（group ``fireside.media_providers``）。
"""

from fireside_cn_providers.ark import ArkAdapter
from fireside_cn_providers.dashscope import DashScopeAdapter
from fireside_cn_providers.doubao import DoubaoTTSAdapter
from fireside_cn_providers.minimax import MiniMaxAdapter

__all__ = ["ArkAdapter", "DashScopeAdapter", "DoubaoTTSAdapter", "MiniMaxAdapter"]
