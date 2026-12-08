"""Golden behavior of the deterministic calculator: accepted code, results, safety limits and error texts.

The expected values were recorded from the implementation before the sandbox moved into the fireside-calc
library (#49). The GM's calculate tool, the table's calculator and the rule sandbox all return these texts.
Messages written by Fireside are compared exactly; messages from CPython's parser and from Pydantic are
compared through their stable parts, so that upgrading either does not read as a calculator change.
"""

import ast
import re

from fireside.play.calculator import run_calculation
from fireside.models.play import CalcResult

LENGTH = "Supply a calculation of at most 16384 characters."
REJECTED = "The calculator accepts deterministic expressions and local variables."
#: The hint shows the final expression that persists changes; a top-level return is not Python (#135).
READ_ONLY = (
    "docs, state and rolls are read-only inputs. To persist a change, end the code with "
    "{'result': value, 'apply': [{'doc': ref, 'key': key, 'value': value}]} as its final expression. "
    "Omit 'doc' for shared game state; a value of None clears the runtime value."
)
#: Unknown names, file access and printing need the host, and a calculation may not call it.
NO_HOST = "RuntimeError: suspension limit 0 exceeded"

DOCS = {"Mara": {"hp": 10, "str": 14}}
STATE = {"seats": {"Mara": {"hp": 10}}, "game": {"day": 1}}
ROLLS = [7, 3]

RESULTS = {
    "1+1": 2,
    "rolls[-1] + int(docs['Mara']['hp'])": 13,
    "x = 2\ny = 3\nx * y": 6,
    "result = 5": 5,
    "result = 1\n2": 2,
    "result = 7\nNone": 7,
    "x = sorted(rolls)\nresult = {'low': x[0], 'high': x[-1]}": {"low": 3, "high": 7},
    "_x = 1\n_x": 1,
    "{'a': 1, 'b': [1, 2]}": {"a": 1, "b": [1, 2]},
    "{'a': None}": {"a": None},
    "[i * i for i in range(4)]": [0, 1, 4, 9],
    "'text'": "text",
    "'Señor'": "Señor",
    "f'{1 + 1}'": "2",
    "3.5": 3.5,
    "float('inf')": float("inf"),
    "True": True,
    "True + 1": 2,
    "2 ** 64": 18446744073709551616,
    "round(7 / 2)": 4,
    "7 // 2": 3,
    "abs(-3)": 3,
    "sorted([3, 1, 2])": [1, 2, 3],
    "def f(n):\n    return n * 2\nf(4)": 8,
    "try:\n    1 / 0\nexcept ZeroDivisionError:\n    result = -1": -1,
    "match rolls[0]:\n    case 7:\n        result = 'seven'": "seven",
    "range(3)": "range(0, 3)",
    "max(rolls) if rolls else 0": 7,
    "sum(rolls)": 10,
    "len(docs)": 1,
    "(docs['Mara']['str'] - 10) // 2": 2,
    "docs['Mara'].get('hp', 10) - 4": 6,
    "15 >= docs['Mara'].get('ac', 12)": True,
    "state['seats']['Mara']['hp'] - rolls[0]": 3,
    "list(rolls).append(1)\nsum(rolls)": 10,
    "dict(docs)['x'] = 1\nlen(docs)": 1,
    "[docs, state, rolls]": [DOCS, STATE, ROLLS],
    "{'result': 3, 'apply': [{'seat': 'Mara', 'key': 'hp', 'value': 7}]}": {
        "result": 3,
        "apply": [{"seat": "Mara", "key": "hp", "value": 7}],
    },
    "{'apply': [{'key': 'day', 'value': state['game']['day'] + 1}]}": {"apply": [{"key": "day", "value": 2}]},
    "1" + " " * 16383: 1,
}

ERRORS = {
    "": LENGTH,
    "   ": LENGTH,
    "x" * 16385: LENGTH,
    " " * 16385: LENGTH,
    "import random\nrandom.random()": REJECTED,
    "import os": REJECTED,
    "from math import floor": REJECTED,
    "__import__('os')": REJECTED,
    "__builtins__": REJECTED,
    "().__class__": REJECTED,
    "x.__dict__": REJECTED,
    "docs = 1": READ_ONLY,
    "del state": READ_ONLY,
    "rolls += [1]": READ_ONLY,
    "for docs in []:\n    pass": READ_ONLY,
    "(docs := 1)": READ_ONLY,
    "docs = __import__('os')": READ_ONLY,
    "__import__('os')\ndocs = 1": READ_ONLY,
    "d = docs\nd['x'] = 1": READ_ONLY,
    "state['game']['hp'] = 1": READ_ONLY,
    "s = state\ns['game']['day'] += 1": READ_ONLY,
    "rolls.append(1)": READ_ONLY,
    "rolls.sort()": READ_ONLY,
    "state.clear()": READ_ONLY,
    "roll(6)": NO_HOST,
    "dice('2d6')": NO_HOST,
    "not_defined": NO_HOST,
    "x = 1": NO_HOST,
    "None": NO_HOST,
    "open('/etc/passwd').read()": NO_HOST,
    "1/0": "ZeroDivisionError: division by zero",
    "docs['missing']": "KeyError: missing",
    "def f(n):\n    return f(n + 1)\nf(0)": "RecursionError: maximum recursion depth exceeded",
    "yield 1": "NotImplementedError: The monty syntax parser does not yet support yield expressions",
    "docs['" + "x" * 600 + "']": ("KeyError: " + "x" * 600)[:500],
}

#: Results that are not JSON values; Pydantic explains why after this common prefix.
NOT_JSON = {
    "(1, 2)": "input was not a valid JSON value [type=invalid-json-value, input_value=(1, 2), input_type=tuple]",
    "{1, 2}": "input was not a valid JSON value [type=invalid-json-value, input_value={1, 2}, input_type=set]",
    "1j": "input was not a valid JSON value [type=invalid-json-value, input_value=1j, input_type=complex]",
    "{1: 'one'}": "Input should be a valid string [type=string_type, input_value=1, input_type=int]",
}


def calc(code: str) -> CalcResult:
    return run_calculation(code, docs=DOCS, state=STATE, rolls=ROLLS, reason="Golden")


def test_accepted_code_golden():
    results = {code: calc(code) for code in RESULTS}
    assert {code: (r.result, r.error) for code, r in results.items()} == {code: (v, "") for code, v in RESULTS.items()}
    assert calc("1+1") == CalcResult(code="1+1", reason="Golden", result=2)


def test_rejected_code_golden():
    assert {code: calc(code).error for code in ERRORS} == ERRORS
    assert calc("1/0") == CalcResult(code="1/0", reason="Golden", error="ZeroDivisionError: division by zero")


def test_syntax_errors_report_the_python_parser_message():
    for code in ("1 +", "x = (", "\t1", "1 if True else"):
        try:
            ast.parse(code)
        except SyntaxError as exc:
            expected = str(exc)
        result = calc(code)
        assert (result.result, result.error) == (None, expected), code


def test_non_json_results_are_errors():
    for code, detail in NOT_JSON.items():
        result = calc(code)
        assert result.result is None, code
        assert result.error.startswith("1 validation error for "), result.error
        assert detail in result.error, result.error


def test_memory_limit_is_32_mib():
    error = calc("x = [0] * (10 ** 8)\nlen(x)").error
    assert re.fullmatch(r"MemoryError: memory limit exceeded: \d+ bytes > 33554432 bytes", error), error


def test_recursion_limit_is_100_frames():
    countdown = "def f(n):\n    return 0 if n == 0 else f(n - 1)\nf({})"
    assert calc(countdown.format(99)).result == 0
    assert calc(countdown.format(100)).error == "RecursionError: maximum recursion depth exceeded"


def test_time_limit_is_three_seconds():
    error = calc("while True:\n    pass").error
    assert re.fullmatch(r"TimeoutError: feed time limit exceeded: [\d.]+s > 3s", error), error


def test_inputs_default_to_empty_and_are_never_modified():
    assert run_calculation("[docs, state, rolls]") == CalcResult(code="[docs, state, rolls]", result=[{}, {}, []])
    docs, state, rolls = {"Mara": {"hp": 10}}, {"game": {"day": 1}}, [1]
    result = run_calculation("x = docs\nx['Mara']['hp'] = 0", docs=docs, state=state, rolls=rolls)
    assert result.error == READ_ONLY
    assert (docs, state, rolls) == ({"Mara": {"hp": 10}}, {"game": {"day": 1}}, [1])
