"""fireside-timeline：幕树、平行线、正传（design/10-backend/04-timeline.md）。

依赖：fireside-kernel。守护：INV-6 / INV-7。
"""

from fireside_timeline.domain.model import Act, Branch, Scene, Timeline, TimelineStructure

__all__ = ["Act", "Branch", "Scene", "Timeline", "TimelineStructure"]
