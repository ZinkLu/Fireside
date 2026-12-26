"""Golden behavior of the table's calculator: accepted code, results, edits, safety limits and error texts.

Since #210 the code reads docs and rolls and asks for changes only through set_doc(doc, key, value): changing docs or
rolls keeps nothing, and Monty isolates the code from everything else in the host. The expected texts were recorded
from pydantic-monty 1.6.0. The GM's calculate tool, the table's calculator and the rule sandbox all return them.
Messages written by Fireside are compared exactly; messages from Pydantic are compared through their stable parts, so
that upgrading it does not read as a calculator change.
"""

import re

from fireside_models.play import CalcEdit, CalcResult
from fireside_play.calculator import run_calculation

LENGTH = "Supply a calculation of at most 16384 characters."
NO_DEL = "NotImplementedError: The monty syntax parser does not yet support the 'del' statement"
NO_DOC = "KeyError: docs has no document {!r}: name the document by one of the references in docs."


def no_name(name: str) -> str:
    """Unknown names, dunder lookups included, are plain NameErrors: set_doc is the only name the host resolves."""
    return f"NameError: name '{name}' is not defined"


DOCS = {"Mara": {"hp": 10, "str": 14}}
ROLLS = [7, 3]

RESULTS = {
    "(1, 2)": [1, 2],
    "result = {'nested': [(1, (2, 3))]}": {"nested": [[1, [2, 3]]]},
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
    "import json\njson.dumps(docs['Mara'])": '{"hp": 10, "str": 14}',
    "import random\n0 <= random.random() < 1": True,
    "docs['Mara'].get('hp', 10) - 4": 6,
    "15 >= docs['Mara'].get('ac', 12)": True,
    "list(rolls).append(1)\nsum(rolls)": 10,
    "[docs, rolls]": [DOCS, ROLLS],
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
    # Changing docs or rolls directly, or rebinding their names, stays local to the calculation and keeps nothing.
    "docs['Mara']['hp'] -= 3\ndocs['Mara']['hp']": 7,
    "docs['Mara'] = 5": None,
    "docs['x'] = {'hp': 1}\nlen(docs)": 2,
    "docs.pop('Mara')": {"hp": 10, "str": 14},
    "docs['Mara'].pop('str')": 14,
    "docs = 1": None,
    "(docs := 1)": 1,
    "for docs in []:\n    pass": None,
    "rolls += [1]\nrolls.sort()\nrolls": [1, 3, 7],
    # The retired shared state is an ordinary local name now.
    "state = {'alarm': True}\nstate['alarm']": True,
    "1" + " " * 16383: 1,
}

#: Code that asks for changes with set_doc, with its value and the edits the table commits, in call order.
EDITS = {
    "set_doc('Mara', 'hp', docs['Mara']['hp'] - 3)": (None, [CalcEdit(doc="Mara", key="hp", value=7)]),
    "set_doc('Mara', 'hp', rolls[-1])\nrolls[-1] * 2": (6, [CalcEdit(doc="Mara", key="hp", value=3)]),
    "set_doc('Mara', 'stance', 'alert')": (None, [CalcEdit(doc="Mara", key="stance", value="alert")]),
    "set_doc('Mara', 'hp', None)": (None, [CalcEdit(doc="Mara", key="hp")]),
    "set_doc('Mara', 'hp', 10.0)": (None, [CalcEdit(doc="Mara", key="hp", value=10.0)]),
    "set_doc('Mara', 'hp', True)": (None, [CalcEdit(doc="Mara", key="hp", value=True)]),
    # A call that repeats the live value is still an explicit change.
    "set_doc('Mara', 'hp', 10)": (None, [CalcEdit(doc="Mara", key="hp", value=10)]),
    "set_doc(doc='Mara', value=['bow', 'rope'], key='gear')": (
        None,
        [CalcEdit(doc="Mara", key="gear", value=["bow", "rope"])],
    ),
    # set_doc records the value as it was at the call and makes that snapshot readable through docs.
    "gear = ['bow']\nset_doc('Mara', 'gear', gear)\ngear.append('rope')\n[gear, docs['Mara'].get('gear')]": (
        [["bow", "rope"], ["bow"]],
        [CalcEdit(doc="Mara", key="gear", value=["bow"])],
    ),
    "set_doc('Mara', 'hp', 1)\ndocs['Mara']['hp']": (1, [CalcEdit(doc="Mara", key="hp", value=1)]),
    "for hp in (9, 8):\n    set_doc('Mara', 'hp', hp)\nset_doc('Mara', 'str', None)\n'done'": (
        "done",
        [
            CalcEdit(doc="Mara", key="hp", value=9),
            CalcEdit(doc="Mara", key="hp", value=8),
            CalcEdit(doc="Mara", key="str"),
        ],
    ),
    # A refused call that the code catches records nothing.
    "try:\n    set_doc('Quinn', 'hp', 1)\nexcept KeyError:\n    set_doc('Mara', 'hp', 1)": (
        None,
        [CalcEdit(doc="Mara", key="hp", value=1)],
    ),
}

ERRORS = {
    "": LENGTH,
    "   ": LENGTH,
    "x" * 16385: LENGTH,
    " " * 16385: LENGTH,
    "__import__('os')": no_name("__import__"),
    "__builtins__": no_name("__builtins__"),
    "x.__dict__": no_name("x"),
    "docs = __import__('os')": no_name("__import__"),
    "__import__('os')\ndocs = 1": no_name("__import__"),
    "().__class__": "AttributeError: 'tuple' object has no attribute '__class__'",
    "set_doc.__globals__": "AttributeError: 'function' object has no attribute '__globals__'",
    "roll(6)": no_name("roll"),
    "dice('2d6')": no_name("dice"),
    "not_defined": no_name("not_defined"),
    # The retired shared state is no input.
    "state['alarm'] = True": no_name("state"),
    "open('/etc/passwd').read()": "PermissionError: Permission denied: '/etc/passwd'",
    "import time\ntime.sleep(1)": "TimeoutError: sleep limit exceeded: 1s > 0ns",
    "del docs['Mara']['hp']": NO_DEL,
    "del docs['Mara']['hp'][0:1]": NO_DEL,
    "set_doc('x', 'hp', 1)": NO_DOC.format("x"),
    "set_doc('mara', 'hp', 1)": NO_DOC.format("mara"),
    "set_doc(docs['Mara'], 'hp', 1)": NO_DOC.format({"hp": 10, "str": 14}),
    "set_doc('Mara', 5, 1)": "TypeError: set_doc names the attribute with a string key, not 5.",
    "set_doc('Mara', 'hp')": "TypeError: set_doc() missing 1 required positional argument: 'value'",
    "set_doc('Mara', 'hp', 1, 2)": "TypeError: set_doc() takes 3 positional arguments but 4 were given",
    # A failure after set_doc calls keeps none of them.
    "set_doc('Mara', 'hp', 1)\n1/0": "ZeroDivisionError: division by zero",
    "1/0": "ZeroDivisionError: division by zero",
    "docs['missing']": "KeyError: missing",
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
    "{1, 2}": "input was not a valid JSON value [type=invalid-json-value, input_value={1, 2}, input_type=set]",
    "1j": "input was not a valid JSON value [type=invalid-json-value, input_value=1j, input_type=complex]",
    "{1: 'one'}": "Input should be a valid string [type=string_type, input_value=1, input_type=int]",
}


def calc(code: str) -> CalcResult:
    docs = {ref: dict(attributes) for ref, attributes in DOCS.items()}
    return run_calculation(code, docs=docs, rolls=ROLLS, reason="Golden")


def test_accepted_code_golden():
    results = {code: calc(code) for code in RESULTS}
    assert {code: (r.result, r.edits, r.error) for code, r in results.items()} == {
        code: (v, (), "") for code, v in RESULTS.items()
    }
    assert calc("1+1") == CalcResult(code="1+1", reason="Golden", result=2)


def test_set_doc_edits_golden():
    results = {code: calc(code) for code in EDITS}
    assert {code: (r.result, list(r.edits), r.error) for code, r in results.items()} == {
        code: (value, edits, "") for code, (value, edits) in EDITS.items()
    }


def test_rejected_code_golden():
    assert {code: calc(code).error for code in ERRORS} == ERRORS
    assert calc("1/0") == CalcResult(code="1/0", reason="Golden", error="ZeroDivisionError: division by zero")
    # A calculation that fails reports no edits, whatever set_doc recorded before the failure.
    failed = calc("set_doc('Mara', 'hp', 1)\n1/0")
    assert (failed.result, failed.edits) == (None, ())


def test_non_json_values_are_errors():
    assert "input_type=tuple" in calc("set_doc('Mara', 'hp', (1, 2))").error
    assert "input_type=set" in calc("(1, {2})").error
    for code, detail in NOT_JSON.items():
        result = calc(code)
        assert result.result is None, code
        assert result.error.startswith("The value must be JSON. 1 validation error for "), result.error
        assert detail in result.error, result.error
        stored = calc(f"set_doc('Mara', 'hp', {code})")
        assert stored.edits == (), code
        assert stored.error.startswith("ValueError: The value of set_doc must be JSON. 1 validation error for ")
        assert detail in stored.error, stored.error
    too_long = calc("set_doc('Mara', 'hp', 10 ** 5000)").error
    assert too_long.startswith("ValueError: The value of set_doc must be JSON. Exceeds the limit (4300 digits)")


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
    assert run_calculation("[docs, rolls]") == CalcResult(code="[docs, rolls]", result=[{}, []])
    docs, rolls = {"Mara": {"hp": 10}}, [1]
    result = run_calculation("x = docs\nx['Mara']['hp'] = 0\nrolls.append(2)\nx['Mara']['hp']", docs=docs, rolls=rolls)
    assert (result.result, result.edits) == (0, ())
    assert (docs, rolls) == ({"Mara": {"hp": 10}}, [1])


def test_set_doc_names_a_document_by_any_of_its_references():
    mara, quinn = {"hp": 10, "str": 14}, {"hp": 8}
    docs = {"Crew/Mara": mara, "Mara": mara, "Captain": mara, "Quinn": quinn}

    def edits(code: str) -> tuple[CalcEdit, ...] | str:
        result = run_calculation(code, docs=docs)
        return result.error or result.edits

    # The edit keeps the reference the code used; the table resolves every reference to the document's ID.
    assert edits("set_doc('Captain', 'hp', docs['Mara']['hp'] - 4)") == (CalcEdit(doc="Captain", key="hp", value=6),)
    assert edits("set_doc('Crew/Mara', 'hp', 1)\nset_doc('Quinn', 'hp', 2)") == (
        CalcEdit(doc="Crew/Mara", key="hp", value=1),
        CalcEdit(doc="Quinn", key="hp", value=2),
    )
    # The references to one document are one dict to read, including updates through set_doc.
    shared = run_calculation(
        "set_doc('Captain', 'hp', 1)\n[docs['Mara']['hp'], docs['Crew/Mara'] is docs['Captain']]", docs=docs
    )
    assert shared.result == [1, True]
    assert edits("set_doc('Crew', 'hp', 1)") == NO_DOC.format("Crew")
    assert docs == {"Crew/Mara": mara, "Mara": mara, "Captain": mara, "Quinn": quinn} and mara["hp"] == 10
