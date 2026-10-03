"""adjudication 的用例（Service）。import 本包即在 IoC 登记表里登记全部 Service。"""

from fireside_adjudication.application.adjudicate import AdjudicationService

__all__ = ["AdjudicationService"]
