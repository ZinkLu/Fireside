"""Deterministic, resource-bounded Python calculations over read-only JSON inputs."""

from fireside_calc.sandbox import MAX_CODE_CHARS, CalculationError, ReadOnlyInputError, evaluate

__all__ = ["MAX_CODE_CHARS", "CalculationError", "ReadOnlyInputError", "evaluate"]
