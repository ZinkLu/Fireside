"""后端测试的全局约定。

私有版权样例（《歌剧院之夜》、CPR 规则书）不随仓库分发：本地放在 ``.data/private-samples/``，
这里把它指给样例加载器；干净克隆没有这份资料，依赖它的测试自行跳过。
"""

import os
from pathlib import Path

_PRIVATE = Path(__file__).resolve().parent.parent / ".data" / "private-samples"
if not os.environ.get("FIRESIDE_PRIVATE_SAMPLES") and _PRIVATE.is_dir():
    os.environ["FIRESIDE_PRIVATE_SAMPLES"] = str(_PRIVATE)
