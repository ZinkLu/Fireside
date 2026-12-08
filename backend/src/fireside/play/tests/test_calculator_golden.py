"""Golden behavior of the table's calculator: accepted code, results, edits, safety limits and error texts.

Since #153 the sandbox screens nothing itself: Monty isolates the code, and docs and state change in place. The
expected texts were recorded from pydantic-monty 1.6.0. The GM's calculate tool, the table's calculator and the rule
sandbox all return them. Messages written by Fireside are compared exactly; messages from Pydantic are compared
through their stable parts, so that upgrading it does not read as a calculator change.
"""

import re

from fireside.models.play import CalcEdit, CalcResult
from fireside.play.calculator import run_calculation

LENGTH = "Supply a calculation of at most 16384 characters."
#: Unknown names, dunder lookups, file access and sleeping all need the host, and a calculation may not call it.
NO_HOST = "RuntimeError: suspension limit 0 exceeded"
NO_DEL = "NotImplementedError: The monty syntax parser does not yet support the 'del' statement"
NEW_DOC = (
    "docs has no document 'x': a calculation changes only the attributes of existing module documents. Keep any "
    "other value in state."
)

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
    "import math\nmath.floor((docs['Mara']['str'] - 10) / 2)": 2,
    "from math import floor\nfloor(7.5)": 7,
    "import json\njson.dumps(state['game'])": '{"day": 1}',
    "import random\n0 <= random.random() < 1": True,
    "docs['Mara'].get('hp', 10) - 4": 6,
    "15 >= docs['Mara'].get('ac', 12)": True,
    "state['seats']['Mara']['hp'] - rolls[0]": 3,
    "list(rolls).append(1)\nsum(rolls)": 10,
    "dict(docs)['x'] = 1\nlen(docs)": 1,
    "[docs, state, rolls]": [DOCS, STATE, ROLLS],
    # The retired apply protocol is an ordinary value now; it changes nothing.
    "{'result': 3, 'apply': [{'doc': 'Mara', 'key': 'hp', 'value': 7}]}": {
        "result": 3,
        "apply": [{"doc": "Mara", "key": "hp", "value": 7}],
    },
    # Code that ends with a statement and sets no result has no value, which is not an error.
    "x = 1": None,
    "None": None,
    "import os": None,
    # Monty ends code at a top-level return, with its value.
    "x = 1\nreturn x\ny = 2": 1,
    # Rebinding an input's name and changing rolls stay local to the calculation.
    "docs = 1": None,
    "(docs := 1)": 1,
    "for docs in []:\n    pass": None,
    "rolls += [1]\nrolls.sort()\nrolls": [1, 3, 7],
    "1" + " " * 16383: 1,
}

#: Code that changes docs or state in place, with its value and the edits the table commits.
EDITS = {
    "docs['Mara']['hp'] -= 3": (None, [CalcEdit(doc="Mara", key="hp", value=7)]),
    "sheet = docs['Mara']\nsheet['hp'] = rolls[-1]\nsheet['hp'] * 2": (6, [CalcEdit(doc="Mara", key="hp", value=3)]),
    "docs['Mara']['stance'] = 'alert'": (None, [CalcEdit(doc="Mara", key="stance", value="alert")]),
    "docs['Mara']['hp'] = None": (None, [CalcEdit(doc="Mara", key="hp")]),
    "del docs['Mara']['hp']": (None, [CalcEdit(doc="Mara", key="hp")]),
    "docs['Mara'].pop('str')": (14, [CalcEdit(doc="Mara", key="str")]),
    "docs['Mara'] = {**docs['Mara'], 'hp': 1}": (None, [CalcEdit(doc="Mara", key="hp", value=1)]),
    "docs['Mara']['hp'] = 10.0": (None, [CalcEdit(doc="Mara", key="hp", value=10.0)]),
    "docs['Mara']['hp'] = True": (None, [CalcEdit(doc="Mara", key="hp", value=True)]),
    "docs['Mara']['hp'] = 10": (None, []),
    "state['alarm'] = True": (None, [CalcEdit(key="alarm", value=True)]),
    "state['game']['day'] += 1": (None, [CalcEdit(key="game", value={"day": 2})]),
    "del state['game']": (None, [CalcEdit(key="game")]),
    "state['game'] = None\nstate['alarm'] = 'on'\n'done'": (
        "done",
        [CalcEdit(key="game"), CalcEdit(key="alarm", value="on")],
    ),
    "state.clear()": (None, [CalcEdit(key="seats"), CalcEdit(key="game")]),
}

ERRORS = {
    "": LENGTH,
    "   ": LENGTH,
    "x" * 16385: LENGTH,
    " " * 16385: LENGTH,
    "__import__('os')": NO_HOST,
    "__builtins__": NO_HOST,
    "x.__dict__": NO_HOST,
    "docs = __import__('os')": NO_HOST,
    "__import__('os')\ndocs = 1": NO_HOST,
    "().__class__": "AttributeError: 'tuple' object has no attribute '__class__'",
    "roll(6)": NO_HOST,
    "dice('2d6')": NO_HOST,
    "not_defined": NO_HOST,
    "open('/etc/passwd').read()": NO_HOST,
    "import time\ntime.sleep(1)": NO_HOST,
    "del state": NO_DEL,
    "del docs['Mara']['hp'][0:1]": NO_DEL,
    "d = docs\nd['x'] = 1": NEW_DOC,
    "docs['x'] = {'hp': 1}": NEW_DOC,
    "docs.pop('Mara')": "A calculation cannot remove docs['Mara']. Clear one of its attributes instead, with "
    "del docs['Mara'][key].",
    "docs['Mara'] = 5": "docs['Mara'] must stay a dict of attributes. Change one with docs['Mara'][key] = value.",
    "1/0": "ZeroDivisionError: division by zero",
    "docs['missing']": "KeyError: missing",
    "del docs['Mara']['missing']": "KeyError: missing",
    "def f(n):\n    return f(n + 1)\nf(0)": "RecursionError: maximum recursion depth exceeded",
    "yield 1": "NotImplementedError: The monty syntax parser does not yet support yield expressions",
    "docs['" + "x" * 600 + "']": ("KeyError: " + "x" * 600)[:500],
    "1 +": "SyntaxError: Expected an expression (line 1)",
    "x = (": "SyntaxError: unexpected EOF while parsing (line 1)",
    "\t1": "SyntaxError: Unexpected indentation (line 1)",
    "x = 1\n1 if True else": "SyntaxError: Expected an expression (line 2)",
}

#: Values that are not JSON; Pydantic explains why after this common prefix.
NOT_JSON = {
    "(1, 2)": "input was not a valid JSON value [type=invalid-json-value, input_value=(1, 2), input_type=tuple]",
    "{1, 2}": "input was not a valid JSON value [type=invalid-json-value, input_value={1, 2}, input_type=set]",
    "1j": "input was not a valid JSON value [type=invalid-json-value, input_value=1j, input_type=complex]",
    "{1: 'one'}": "Input should be a valid string [type=string_type, input_value=1, input_type=int]",
}


def calc(code: str) -> CalcResult:
    docs = {ref: dict(attributes) for ref, attributes in DOCS.items()}
    state = {key: dict(value) for key, value in STATE.items()}
    return run_calculation(code, docs=docs, state=state, rolls=ROLLS, reason="Golden")


def test_accepted_code_golden():
    results = {code: calc(code) for code in RESULTS}
    assert {code: (r.result, r.edits, r.error) for code, r in results.items()} == {
        code: (v, (), "") for code, v in RESULTS.items()
    }
    assert calc("1+1") == CalcResult(code="1+1", reason="Golden", result=2)


def test_changes_made_in_place_golden():
    results = {code: calc(code) for code in EDITS}
    assert {code: (r.result, list(r.edits), r.error) for code, r in results.items()} == {
        code: (value, edits, "") for code, (value, edits) in EDITS.items()
    }


def test_rejected_code_golden():
    assert {code: calc(code).error for code in ERRORS} == ERRORS
    assert calc("1/0") == CalcResult(code="1/0", reason="Golden", error="ZeroDivisionError: division by zero")
    assert calc("docs['x'] = {}\nstate['alarm'] = True").edits == ()


def test_non_json_values_are_errors():
    for code, detail in NOT_JSON.items():
        result = calc(code)
        assert result.result is None, code
        assert result.error.startswith("The value must be JSON. 1 validation error for "), result.error
        assert detail in result.error, result.error
    stored = calc("state['pair'] = (1, 2)").error
    assert stored.startswith("state must be JSON. 1 validation error for ") and "input_type=tuple" in stored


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
    result = run_calculation("x = docs\nx['Mara']['hp'] = 0\nrolls.append(2)", docs=docs, state=state, rolls=rolls)
    assert result.edits == (CalcEdit(doc="Mara", key="hp", value=0),)
    assert (docs, state, rolls) == ({"Mara": {"hp": 10}}, {"game": {"day": 1}}, [1])


def test_references_to_one_document_change_it_once():
    mara, quinn = {"hp": 10, "str": 14}, {"hp": 8}
    docs = {"Crew/Mara": mara, "Mara": mara, "Captain": mara, "Quinn": quinn}

    def edits(code: str) -> tuple[CalcEdit, ...] | str:
        result = run_calculation(code, docs=docs)
        return result.error or result.edits

    # However the code reaches the document, the edit names it by its first reference, once.
    for code in (
        "docs['Captain']['hp'] -= 4",
        "docs['Mara']['hp'] = 6",
        "docs['Captain']['hp'] -= 2\ndocs['Mara']['hp'] -= 2",
        "docs['Captain'] = {**docs['Captain'], 'hp': 6}",
        "docs['Captain'] = {**docs['Captain'], 'hp': 6}\ndocs['Mara']['hp'] = 6",
    ):
        assert edits(code) == (CalcEdit(doc="Crew/Mara", key="hp", value=6),), code
    assert edits("docs['Captain']['hp'] -= 1\n[docs['Mara']['hp'], docs['Crew/Mara'] is docs['Captain']]") == (
        CalcEdit(doc="Crew/Mara", key="hp", value=9),
    )
    assert run_calculation("docs['Captain']['hp'] -= 1\ndocs['Mara']['hp']", docs=docs).result == 9
    assert edits("docs['Captain']['hp'] = 1\ndocs['Quinn']['hp'] = 2") == (
        CalcEdit(doc="Crew/Mara", key="hp", value=1),
        CalcEdit(doc="Quinn", key="hp", value=2),
    )
    assert edits("docs['Captain'] = {'hp': 1}\ndocs['Mara']['hp'] = 2") == (
        "docs['Crew/Mara'] and docs['Captain'] are one document but ended with different attributes. Change it "
        "through one reference."
    )
    assert docs == {"Crew/Mara": mara, "Mara": mara, "Captain": mara, "Quinn": quinn} and mara["hp"] == 10
