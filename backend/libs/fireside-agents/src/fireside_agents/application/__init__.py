"""agents 的用例（Service）。import 本包即在 IoC 登记表里登记全部 Service（组合根靠它解析字符串注解）。"""

from fireside_agents.application.profiles import AgentProfileService, RepoProfileSource, RepoTraceSink
from fireside_agents.application.templates import AgentTemplateService, RepoTemplateSource

__all__ = ["AgentProfileService", "AgentTemplateService", "RepoProfileSource", "RepoTemplateSource", "RepoTraceSink"]
