import ast
import re

import pytest
from fireside_calc import MAX_CODE_CHARS, CalculationError, ReadOnlyInputError, evaluate

REJECTED = "The calculator accepts deterministic expressions and local variables."


def _error(code: str, inputs: dict[str, object] | None = None) -> CalculationError:
    with pytest.raises(CalculationError) as caught:
        evaluate(code, inputs)
    return caught.value


def test_value_is_the_final_expression_or_the_result_variable():
    assert evaluate("1 + 1") == 2
    assert evaluate("x = [i * i for i in range(3)]\nx") == [0, 1, 4]
    assert evaluate("def half(n):\n    return n // 2\nresult = {'mod': half(15 - 10)}") == {"mod": 2}
    assert evaluate("result = 1\n2") == 2


def test_inputs_are_globals_named_by_their_keys():
    assert evaluate("price * qty", {"price": 2.5, "qty": 4}) == 10.0
    assert evaluate("[sheet['str'], len(log)]", {"sheet": {"str": 15}, "log": [1, 2]}) == [15, 2]
    for names in ({"__x": 1}, {"not valid": 1}, {"class": 1}):
        with pytest.raises(ValueError, match="Input names must be identifiers"):
            evaluate("1", names)


def test_inputs_are_read_only():
    sheet = {"hp": 3}
    for code in ("sheet = {}", "del sheet", "for sheet in []:\n    pass", "s = sheet\ns['hp'] = 0", "sheet.clear()"):
        error = _error(code, {"sheet": sheet, "log": []})
        assert type(error) is ReadOnlyInputError and str(error) == "The inputs sheet, log are read-only.", code
    assert sheet == {"hp": 3}
    assert evaluate("s = dict(sheet)\ns['hp'] = 0\ns", {"sheet": sheet}) == {"hp": 0}


def test_code_length_and_constructs_are_limited():
    assert evaluate("1" + " " * (MAX_CODE_CHARS - 1)) == 1
    for code in ("", "  ", "1" * (MAX_CODE_CHARS + 1)):
        assert str(_error(code)) == "Supply a calculation of at most 16384 characters."
    for code in ("import os", "from math import pi", "__import__('os')", "().__class__", "__builtins__"):
        assert str(_error(code)) == REJECTED, code


def test_failures_keep_the_sandbox_message_and_cause():
    division = _error("1 / 0")
    assert str(division) == "ZeroDivisionError: division by zero"
    assert type(division.__cause__).__name__ == "MontyRuntimeError"
    assert str(_error("open('/etc/hosts').read()")) == "RuntimeError: suspension limit 0 exceeded"
    assert str(_error("undefined_name")) == "RuntimeError: suspension limit 0 exceeded"
    assert str(_error("def f(n):\n    return f(n + 1)\nf(0)")) == "RecursionError: maximum recursion depth exceeded"
    assert re.fullmatch(r"MemoryError: memory limit exceeded: \d+ bytes > 33554432 bytes", str(_error("[0] * 10**8")))
    with pytest.raises(SyntaxError) as parsed:
        ast.parse("1 +")
    assert str(_error("1 +")) == str(parsed.value)


def test_values_must_be_json():
    assert "input was not a valid JSON value" in str(_error("{1, 2}"))
    assert "Input should be a valid string" in str(_error("{1: 'one'}"))
