"""timeline 的用例（Service）。import 本包即在 IoC 登记表里登记全部 Service（组合根靠它解析字符串注解）。"""

from fireside_timeline.application.service import CANON_NAME, TimelineService

__all__ = ["CANON_NAME", "TimelineService"]
