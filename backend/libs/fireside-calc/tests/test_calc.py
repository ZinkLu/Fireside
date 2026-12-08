"""The sandbox as the locked pydantic-monty runtime enforces it.

The isolation tests probe Monty itself, since fireside-calc no longer screens code before it runs: each case shows
that the host stays out of reach without a ban of our own.
"""

import re

import pytest
from fireside_calc import MAX_CODE_CHARS, CalculationError, Evaluation, evaluate
from fireside_calc.sandbox import MAX_PRINTED_BYTES

#: Every way to reach the host needs a host call, and a calculation may not make one.
NO_HOST = "RuntimeError: suspension limit 0 exceeded"
NO_DEL = "NotImplementedError: The monty syntax parser does not yet support the 'del' statement"


def _error(code: str, inputs: dict[str, object] | None = None) -> CalculationError:
    with pytest.raises(CalculationError) as caught:
        evaluate(code, inputs)
    return caught.value


def _value(code: str, inputs: dict[str, object] | None = None) -> object:
    return evaluate(code, inputs).value


def test_value_is_the_final_expression_or_the_result_variable():
    assert evaluate("1 + 1") == Evaluation(value=2, inputs={})
    assert _value("x = [i * i for i in range(3)]\nx") == [0, 1, 4]
    assert _value("def half(n):\n    return n // 2\nresult = {'mod': half(15 - 10)}") == {"mod": 2}
    assert _value("result = 1\n2") == 2
    assert _value("result = 7\nNone") == 7
    assert _value("result = 3\nif True:\n    4") == 3


def test_code_without_a_value_or_a_result_has_none():
    for code in ("x = 1", "None", "def f():\n    return 1", "for i in range(3):\n    i", "if True:\n    5"):
        assert evaluate(code) == Evaluation(value=None, inputs={}), code
    done = evaluate("sheet['hp'] -= 5", {"sheet": {"hp": 10}})
    assert done == Evaluation(value=None, inputs={"sheet": {"hp": 5}})


def test_inputs_are_globals_named_by_their_keys():
    assert _value("price * qty", {"price": 2.5, "qty": 4}) == 10.0
    assert _value("[sheet['str'], len(log)]", {"sheet": {"str": 15}, "log": [1, 2]}) == [15, 2]
    # An input named result is the variable result.
    assert _value("x = 1", {"result": {"kept": True}}) == {"kept": True}
    for names in ({"__x": 1}, {"not valid": 1}, {"class": 1}):
        with pytest.raises(ValueError, match="Input names must be identifiers"):
            evaluate("1", names)


def test_inputs_come_back_as_the_code_changed_them_in_place():
    sheet, log = {"hp": 3, "tags": ["a"]}, [1]
    done = evaluate(
        "sheet['hp'] += 2\nsheet['tags'].append('b')\nsheet.pop('gone', None)\nlog.sort()",
        {
            "sheet": sheet,
            "log": log,
        },
    )
    assert done == Evaluation(value=None, inputs={"sheet": {"hp": 5, "tags": ["a", "b"]}, "log": [1]})
    # The sandbox works on its own copy: the caller's objects never change.
    assert (sheet, log) == ({"hp": 3, "tags": ["a"]}, [1])
    # Rebinding a name changes only the name; the input is still the object the code was given.
    rebound = evaluate("sheet = {'hp': 0}\nalias = log\nlog = []\nalias.append(2)", {"sheet": sheet, "log": log})
    assert rebound.inputs == {"sheet": {"hp": 3, "tags": ["a"]}, "log": [1, 2]}
    copied = evaluate("s = dict(sheet)\ns['hp'] = 0\ns", {"sheet": sheet})
    assert copied == Evaluation(value={"hp": 0, "tags": ["a"]}, inputs={"sheet": sheet})


def test_an_object_shared_by_inputs_stays_one_object():
    mara = {"hp": 10}
    docs = {"Mara": mara, "Captain Mara": mara, "Quinn": {"hp": 8}}
    done = evaluate(
        "docs['Captain Mara']['hp'] -= 4\n"
        "[docs['Mara']['hp'], docs['Mara'] is docs['Captain Mara'], docs['Mara'] is docs['Quinn'], sheet is docs['Mara']]",
        {"docs": docs, "sheet": mara},
    )
    assert done.value == [6, True, False, True]
    assert done.inputs == {
        "docs": {"Mara": {"hp": 6}, "Captain Mara": {"hp": 6}, "Quinn": {"hp": 8}},
        "sheet": {"hp": 6},
    }
    assert docs == {"Mara": {"hp": 10}, "Captain Mara": {"hp": 10}, "Quinn": {"hp": 8}}
    rows = [1]
    assert evaluate("a['rows'].append(2)\nb", {"a": {"rows": rows}, "b": {"rows": rows}}).value == {"rows": [1, 2]}
    cycle: dict[str, object] = {}
    cycle["self"] = cycle
    assert str(_error("1", {"cycle": cycle})) == "ValueError: Circular reference detected"


def test_deleting_an_item_runs_as_pop():
    sheet = {"hp": 1, "xp": 2, "gold": 3}
    assert evaluate("del sheet['hp']", {"sheet": sheet}) == Evaluation(
        value=None, inputs={"sheet": {"xp": 2, "gold": 3}}
    )
    assert evaluate("del sheet['hp'], sheet['xp']\nlen(sheet)", {"sheet": sheet}).value == 1
    assert evaluate("del [sheet['hp'], sheet['xp']]", {"sheet": sheet}).inputs == {"sheet": {"gold": 3}}
    nested = "def spend(key):\n    del sheet[key]\nif True: spend('gold'); del sheet['xp']\nresult = sorted(sheet)"
    assert evaluate(nested, {"sheet": sheet}) == Evaluation(value=["hp"], inputs={"sheet": {"hp": 1}})
    assert evaluate("items = [1, 2, 3]\ndel items[-1]\nitems").value == [1, 2]
    assert evaluate("note = 'del is a keyword'  # del sheet['hp']\nmodel = 1", {"sheet": sheet}).inputs == {
        "sheet": sheet
    }
    assert str(_error("del sheet['missing']", {"sheet": sheet})) == "KeyError: missing"
    # Monty supports no other deletion yet: of a name, an attribute or a slice.
    for code in ("x = 1\ndel x", "items = [1, 2]\ndel items[0:1]", "del sheet['hp'], x"):
        assert str(_error(code, {"sheet": sheet})) == NO_DEL, code
    assert sheet == {"hp": 1, "xp": 2, "gold": 3}


def test_pure_modules_import_natively():
    assert _value("import math\nmath.floor((15 - 10) / 2)") == 2
    assert _value("from math import ceil, sqrt\n[ceil(2.1), sqrt(16)]") == [3, 4.0]
    assert _value("import json\njson.loads(json.dumps({'a': [1, None]}))") == {"a": [1, None]}
    assert _value("import re\nre.findall(r'\\d+', 'a1b22')") == ["1", "22"]
    assert _value("import itertools\nlist(itertools.accumulate([1, 2, 3]))") == [1, 3, 6]
    assert _value("import collections\ncollections.Counter('aab').most_common(1)[0][1]") == 2
    assert _value("import datetime\n(datetime.date(2026, 12, 8) - datetime.date(2026, 12, 1)).days") == 7
    # Neither randomness nor the clock is banned: the table's prompt keeps dice on its dice tools.
    assert _value("import random\n0 <= random.random() < 1") is True


@pytest.mark.parametrize(
    ("code", "message"),
    [
        # os imports as Monty's own module, but every host operation through it needs the host.
        ("import os\nos.listdir('/')", NO_HOST),
        ("import os\nos.environ.get('HOME')", NO_HOST),
        ("import os\nos.getenv('HOME')", NO_HOST),
        ("import os\nos.system('id')", "AttributeError: module 'os' has no attribute 'system'"),
        ("import pathlib\npathlib.Path('/etc/hostname').read_text()", NO_HOST),
        ("open('/etc/hostname').read()", NO_HOST),
        ("import subprocess", NO_HOST),
        ("import socket", NO_HOST),
        ("import importlib", NO_HOST),
        ("import ctypes", NO_HOST),
        ("import sys\nsys.modules", "AttributeError: module 'sys' has no attribute 'modules'"),
        ("import time\ntime.sleep(1)", NO_HOST),
        ("__import__('os')", NO_HOST),
        ("__builtins__", NO_HOST),
        ("globals()", NO_HOST),
        ("input()", NO_HOST),
        ("breakpoint()", NO_HOST),
        ("undefined_name", NO_HOST),
        # Reflection has nothing to walk: dunder attributes that lead out of an object do not exist.
        ("().__class__", "AttributeError: 'tuple' object has no attribute '__class__'"),
        ("().__class__.__base__.__subclasses__()", "AttributeError: 'tuple' object has no attribute '__class__'"),
        ("object.__subclasses__()", "AttributeError: type object 'object' has no attribute '__subclasses__'"),
        ("type(1).__subclasses__()", "AttributeError: type object 'int' has no attribute '__subclasses__'"),
        ("(lambda: 0).__globals__", "AttributeError: 'function' object has no attribute '__globals__'"),
        ("def f():\n    pass\nf.__code__", "AttributeError: 'function' object has no attribute '__code__'"),
        ("import math\nmath.__dict__", "AttributeError: module 'math' has no attribute '__dict__'"),
        ("getattr(1, '__class__')", "AttributeError: 'int' object has no attribute '__class__'"),
    ],
)
def test_monty_keeps_the_host_out_of_reach(code, message):
    assert str(_error(code)) == message


def test_each_calculation_starts_without_the_names_of_earlier_ones():
    assert _value("kept = 41\nresult = kept + 1") == 42
    # The pool has two processes; every run, whichever process serves it, starts from fresh globals.
    for _ in range(4):
        assert str(_error("kept")) == NO_HOST
        assert _value("result") is None
    assert evaluate("state['seen'] = True", {"state": {}}).inputs == {"state": {"seen": True}}
    assert evaluate("state", {"state": {}}) == Evaluation(value={}, inputs={"state": {}})


def test_a_calculation_cannot_write_files(tmp_path):
    target = tmp_path / "written.txt"
    assert str(_error(f"open({str(target)!r}, 'w').write('x')")) == NO_HOST
    assert str(_error(f"import pathlib\npathlib.Path({str(target)!r}).write_text('x')")) == NO_HOST
    assert not target.exists()


def test_printed_output_never_reaches_the_host(capfd):
    assert _value("print('calc-sandbox-marker')\nimport sys\nprint('calc-sandbox-err', file=sys.stderr)\n1") == 1
    captured = capfd.readouterr()
    assert "calc-sandbox" not in captured.out + captured.err
    flood = _error("while True:\n    print('x' * 1000)")
    assert re.fullmatch(rf"MemoryError: memory limit exceeded: \d+ bytes > {MAX_PRINTED_BYTES} bytes", str(flood))


def test_code_length_is_limited():
    assert _value("1" + " " * (MAX_CODE_CHARS - 1)) == 1
    for code in ("", "  ", "1" * (MAX_CODE_CHARS + 1)):
        assert str(_error(code)) == "Supply a calculation of at most 16384 characters."


def test_time_memory_and_recursion_stay_limited():
    assert re.fullmatch(r"TimeoutError: feed time limit exceeded: [\d.]+s > 3s", str(_error("while True:\n    pass")))
    for code in (
        "[0] * 10**8",
        "'x' * (64 * 1024 * 1024)",
        "2 ** 2 ** 40",
        "rows = []\nwhile True:\n    rows.append(1)",
    ):
        error = str(_error(code))
        assert re.fullmatch(r"MemoryError: memory limit exceeded: \d+ bytes > 33554432 bytes", error), code
    countdown = "def f(n):\n    return 0 if n == 0 else f(n - 1)\nf({})"
    assert _value(countdown.format(99)) == 0
    assert str(_error(countdown.format(100))) == "RecursionError: maximum recursion depth exceeded"
    assert str(_error("def f(n):\n    return f(n + 1)\nf(0)")) == "RecursionError: maximum recursion depth exceeded"


def test_failures_keep_the_sandbox_message_and_cause():
    division = _error("1 / 0")
    assert str(division) == "ZeroDivisionError: division by zero"
    assert type(division.__cause__).__name__ == "MontyRuntimeError"
    assert str(_error("1 +")) == "SyntaxError: Expected an expression (line 1)"
    assert str(_error("x = 1\ny = (\n")) == "SyntaxError: unexpected EOF while parsing (line 3)"
    assert type(_error("1 +").__cause__).__name__ == "MontySyntaxError"


def test_the_value_and_the_inputs_must_stay_json():
    assert str(_error("{1, 2}")).startswith("The value must be JSON. 1 validation error for ")
    assert "Input should be a valid string" in str(_error("{1: 'one'}"))
    stored = str(_error("state['pair'] = (1, 2)", {"state": {}}))
    assert stored.startswith("state must be JSON. 1 validation error for ") and "input_type=tuple" in stored
    too_long = "Exceeds the limit (4300 digits) for integer string conversion"
    assert str(_error("10 ** 5000")).startswith(f"The value must be JSON. {too_long}")
    assert str(_error("state['big'] = 10 ** 5000", {"state": {}})).startswith(f"state must be JSON. {too_long}")
    assert _value("[float('inf'), 10 ** 4000 > 0]") == [float("inf"), True]
