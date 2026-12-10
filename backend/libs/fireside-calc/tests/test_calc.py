"""The sandbox as the locked pydantic-monty runtime enforces it.

The isolation tests probe Monty itself, since fireside-calc screens no code before it runs: each case shows that the
host stays out of reach without a ban of our own, while the code can still call the functions its caller passes.
"""

import re

import pytest
from fireside_calc import MAX_CODE_CHARS, CalculationError, evaluate, json_value
from fireside_calc.sandbox import MAX_HOST_CALLS, MAX_PRINTED_BYTES

NO_DEL = "NotImplementedError: The monty syntax parser does not yet support the 'del' statement"


def _error(code: str, inputs: dict[str, object] | None = None, functions: dict[str, object] | None = None):
    with pytest.raises(CalculationError) as caught:
        evaluate(code, inputs, functions)
    return caught.value


def test_value_is_the_final_expression_or_the_result_variable():
    assert evaluate("1 + 1") == 2
    assert evaluate("x = [i * i for i in range(3)]\nx") == [0, 1, 4]
    assert evaluate("def half(n):\n    return n // 2\nresult = {'mod': half(15 - 10)}") == {"mod": 2}
    assert evaluate("result = 1\n2") == 2
    assert evaluate("result = 7\nNone") == 7
    assert evaluate("result = 3\nif True:\n    4") == 3


def test_code_without_a_value_or_a_result_has_none():
    for code in ("x = 1", "None", "def f():\n    return 1", "for i in range(3):\n    i", "if True:\n    5"):
        assert evaluate(code) is None, code
    assert evaluate("sheet['hp'] -= 5", {"sheet": {"hp": 10}}) is None


def test_inputs_are_globals_named_by_their_keys():
    assert evaluate("price * qty", {"price": 2.5, "qty": 4}) == 10.0
    assert evaluate("[sheet['str'], len(log)]", {"sheet": {"str": 15}, "log": [1, 2]}) == [15, 2]
    # An input named result is the variable result.
    assert evaluate("x = 1", {"result": {"kept": True}}) == {"kept": True}
    for names in ({"__x": 1}, {"not valid": 1}, {"class": 1}):
        with pytest.raises(ValueError, match="Input and function names must be identifiers"):
            evaluate("1", names)
        with pytest.raises(ValueError, match="Input and function names must be identifiers"):
            evaluate("1", functions={name: print for name in names})


def test_the_code_works_on_its_own_copy_of_the_inputs():
    sheet, log = {"hp": 3, "tags": ["a"]}, [1]
    code = "sheet['hp'] += 2\nsheet['tags'].append('b')\nlog.sort()\n[sheet, log]"
    assert evaluate(code, {"sheet": sheet, "log": log}) == [{"hp": 5, "tags": ["a", "b"]}, [1]]
    assert (sheet, log) == ({"hp": 3, "tags": ["a"]}, [1])
    # An object that appears at several places in the inputs is one object in the sandbox.
    mara = {"hp": 10}
    docs = {"Mara": mara, "Captain Mara": mara, "Quinn": {"hp": 8}}
    shared = "docs['Captain Mara']['hp'] -= 4\n[docs['Mara']['hp'], docs['Mara'] is docs['Captain Mara']]"
    assert evaluate(shared, {"docs": docs}) == [6, True]
    assert evaluate("docs['Mara'] is docs['Quinn']", {"docs": docs}) is False
    assert mara == {"hp": 10}
    cycle: dict[str, object] = {}
    cycle["self"] = cycle
    assert str(_error("1", {"cycle": cycle})) == "ValueError: Circular reference detected"


def test_functions_run_in_the_host_on_the_arguments_of_each_call():
    calls: list[tuple[object, ...]] = []

    def note(*args: object) -> object:
        calls.append(args)
        return {"seen": len(calls)}

    tags = "tags = ['a']\nnote('Mara', tags)\ntags.append('b')\nalias = note\n[alias(1.5, None), tags]"
    assert evaluate(tags, functions={"note": note}) == [{"seen": 2}, ["a", "b"]]
    # Each call hands over its arguments as they were at the call, converted to Python values.
    assert calls == [("Mara", ["a"]), (1.5, None)]
    # Keyword arguments work, and a wrong call fails the way Python reports it.
    keywords: list[dict[str, object]] = []

    def keep(doc: str, key: str, value: object) -> None:
        keywords.append({"doc": doc, "key": key, "value": value})

    assert evaluate("keep('Mara', value=3, key='hp')", functions={"keep": keep}) is None
    assert keywords == [{"doc": "Mara", "key": "hp", "value": 3}]
    assert str(_error("keep('Mara')", functions={"keep": keep})).startswith("TypeError: ")
    # An input of the same name hides a function.
    assert evaluate("note", {"note": 1}, {"note": note}) == 1


def test_an_exception_in_a_function_fails_its_call_inside_the_sandbox():
    def refuse(doc: str) -> None:
        raise KeyError(f"docs has no document {doc!r}")

    assert str(_error("refuse('Nobody')", functions={"refuse": refuse})) == "KeyError: docs has no document 'Nobody'"
    caught = "try:\n    refuse('Nobody')\nexcept KeyError:\n    result = 'caught'"
    assert evaluate(caught, functions={"refuse": refuse}) == "caught"
    # A failure after a call fails the calculation all the same; what the call did in the host is the caller's.
    calls: list[object] = []
    assert str(_error("note(1)\n1 / 0", functions={"note": calls.append})) == "ZeroDivisionError: division by zero"
    assert calls == [1]


def test_host_calls_are_limited():
    calls: list[int] = []
    loop = "for i in range({}):\n    note(i)\nlen(rows)"
    assert evaluate(loop.format(MAX_HOST_CALLS), {"rows": []}, {"note": calls.append}) == 0
    assert len(calls) == MAX_HOST_CALLS
    # Going over the limit cannot be caught: the whole calculation fails.
    over = "try:\n    for i in range({}):\n        note(i)\nexcept Exception:\n    result = 'caught'"
    error = str(_error(over.format(MAX_HOST_CALLS + 1), functions={"note": calls.append}))
    assert error == f"RuntimeError: suspension limit {MAX_HOST_CALLS} exceeded"


def test_deleting_is_monty_s_own_error():
    sheet = {"hp": 1}
    for code in ("del sheet['hp']", "x = 1\ndel x", "items = [1, 2]\ndel items[0:1]"):
        assert str(_error(code, {"sheet": sheet})) == NO_DEL, code
    assert evaluate("sheet.pop('hp')\nsheet", {"sheet": sheet}) == {}


def test_pure_modules_import_natively():
    assert evaluate("import math\nmath.floor((15 - 10) / 2)") == 2
    assert evaluate("from math import ceil, sqrt\n[ceil(2.1), sqrt(16)]") == [3, 4.0]
    assert evaluate("import json\njson.loads(json.dumps({'a': [1, None]}))") == {"a": [1, None]}
    assert evaluate("import re\nre.findall(r'\\d+', 'a1b22')") == ["1", "22"]
    assert evaluate("import itertools\nlist(itertools.accumulate([1, 2, 3]))") == [1, 3, 6]
    assert evaluate("import collections\ncollections.Counter('aab').most_common(1)[0][1]") == 2
    assert evaluate("import datetime\n(datetime.date(2026, 12, 8) - datetime.date(2026, 12, 1)).days") == 7
    # Neither randomness nor the clock is banned: the table's prompt keeps dice on its dice tools.
    assert evaluate("import random\n0 <= random.random() < 1") is True


def _no_name(name: str) -> str:
    return f"NameError: name '{name}' is not defined"


@pytest.mark.parametrize(
    ("code", "message"),
    [
        # os imports as Monty's own module, but the pool refuses every host operation through it.
        ("import os\nos.listdir('/')", "PermissionError: Permission denied: '/'"),
        ("import os\nos.stat('/')", "PermissionError: Permission denied: '/'"),
        ("import os\nos.environ.get('HOME')", "RuntimeError: 'os.environ' is not supported in this environment"),
        ("import os\nos.getenv('HOME')", "RuntimeError: 'os.getenv' is not supported in this environment"),
        ("import os\nos.system('id')", "AttributeError: module 'os' has no attribute 'system'"),
        (
            "import pathlib\npathlib.Path('/etc/hostname').read_text()",
            "PermissionError: Permission denied: '/etc/hostname'",
        ),
        ("open('/etc/hostname').read()", "PermissionError: Permission denied: '/etc/hostname'"),
        ("import subprocess", "ModuleNotFoundError: No module named 'subprocess'"),
        ("import socket", "ModuleNotFoundError: No module named 'socket'"),
        ("import importlib", "ModuleNotFoundError: No module named 'importlib'"),
        ("import ctypes", "ModuleNotFoundError: No module named 'ctypes'"),
        ("import sys\nsys.modules", "AttributeError: module 'sys' has no attribute 'modules'"),
        ("import time\ntime.sleep(1)", "TimeoutError: sleep limit exceeded: 1s > 0ns"),
        ("__import__('os')", _no_name("__import__")),
        ("__builtins__", _no_name("__builtins__")),
        ("globals()", _no_name("globals")),
        ("input()", _no_name("input")),
        ("breakpoint()", _no_name("breakpoint")),
        ("undefined_name", _no_name("undefined_name")),
        # Reflection has nothing to walk: dunder attributes that lead out of an object do not exist.
        ("().__class__", "AttributeError: 'tuple' object has no attribute '__class__'"),
        ("().__class__.__base__.__subclasses__()", "AttributeError: 'tuple' object has no attribute '__class__'"),
        ("object.__subclasses__()", "AttributeError: type object 'object' has no attribute '__subclasses__'"),
        ("type(1).__subclasses__()", "AttributeError: type object 'int' has no attribute '__subclasses__'"),
        ("(lambda: 0).__globals__", "AttributeError: 'function' object has no attribute '__globals__'"),
        ("def f():\n    pass\nf.__code__", "AttributeError: 'function' object has no attribute '__code__'"),
        ("import math\nmath.__dict__", "AttributeError: module 'math' has no attribute '__dict__'"),
        ("getattr(1, '__class__')", "AttributeError: 'int' object has no attribute '__class__'"),
        # A function the caller passes leads nowhere either.
        ("note.__globals__", "AttributeError: 'function' object has no attribute '__globals__'"),
        ("note.__closure__", "AttributeError: 'function' object has no attribute '__closure__'"),
        ("note.__self__", "AttributeError: 'function' object has no attribute '__self__'"),
    ],
)
def test_monty_keeps_the_host_out_of_reach(code, message):
    calls: list[object] = []
    assert str(_error(code, functions={"note": calls.append})) == message
    assert calls == []


def test_each_calculation_starts_without_the_names_of_earlier_ones():
    assert evaluate("kept = 41\nresult = kept + 1") == 42
    # The pool has two processes; every run, whichever process serves it, starts from fresh globals.
    for _ in range(4):
        assert str(_error("kept")) == _no_name("kept")
        assert evaluate("result") is None


def test_a_calculation_cannot_write_files(tmp_path):
    target = tmp_path / "written.txt"
    denied = f"PermissionError: Permission denied: '{target}'"
    assert str(_error(f"open({str(target)!r}, 'w').write('x')")) == denied
    assert str(_error(f"import pathlib\npathlib.Path({str(target)!r}).write_text('x')")) == denied
    assert not target.exists()


def test_printed_output_never_reaches_the_host(capfd):
    assert evaluate("print('calc-sandbox-marker')\nimport sys\nprint('calc-sandbox-err', file=sys.stderr)\n1") == 1
    captured = capfd.readouterr()
    assert "calc-sandbox" not in captured.out + captured.err
    flood = _error("while True:\n    print('x' * 1000)")
    assert re.fullmatch(rf"MemoryError: memory limit exceeded: \d+ bytes > {MAX_PRINTED_BYTES} bytes", str(flood))


def test_code_length_is_limited():
    assert evaluate("1" + " " * (MAX_CODE_CHARS - 1)) == 1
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
    assert evaluate(countdown.format(99)) == 0
    assert str(_error(countdown.format(100))) == "RecursionError: maximum recursion depth exceeded"
    assert str(_error("def f(n):\n    return f(n + 1)\nf(0)")) == "RecursionError: maximum recursion depth exceeded"


def test_failures_keep_the_sandbox_message_and_cause():
    division = _error("1 / 0")
    assert str(division) == "ZeroDivisionError: division by zero"
    assert type(division.__cause__).__name__ == "MontyRuntimeError"
    assert str(_error("1 +")) == "SyntaxError: Expected an expression (line 1)"
    assert str(_error("x = 1\ny = (\n")) == "SyntaxError: unexpected EOF while parsing (line 3)"
    assert type(_error("1 +").__cause__).__name__ == "MontySyntaxError"


def test_the_value_must_be_json():
    assert str(_error("{1, 2}")).startswith("The value must be JSON. 1 validation error for ")
    assert "Input should be a valid string" in str(_error("{1: 'one'}"))
    too_long = "Exceeds the limit (4300 digits) for integer string conversion"
    assert str(_error("10 ** 5000")).startswith(f"The value must be JSON. {too_long}")
    assert evaluate("[float('inf'), 10 ** 4000 > 0]") == [float("inf"), True]
    # The same check is the caller's for the arguments its functions receive.
    assert json_value([1, {"a": None}], "The argument") == [1, {"a": None}]
    for value, detail in (((1, 2), "input_type=tuple"), (10**5000, too_long)):
        with pytest.raises(CalculationError, match=r"^The argument must be JSON\. ") as caught:
            json_value(value, "The argument")
        assert detail in str(caught.value)
