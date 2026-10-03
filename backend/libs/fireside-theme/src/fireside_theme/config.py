"""主题配置。"""

import logging

from pydantic import BaseModel

logger = logging.getLogger(__name__)


class ThemeConfig(BaseModel):
    seed_builtin_templates: bool = True
