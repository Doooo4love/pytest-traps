"""Scan Python tests for pytest mistakes that pass silently.

The worst test bug is not a red build. It is a green one that
checked nothing. ``mock.assert_called_once`` without the
parentheses is an attribute access, not an assertion, and it
passes forever. ``assert (result, "should work")`` asserts a
two-tuple, which is always truthy. A test that returns a value
instead of asserting it used to pass with only a warning. A
``Test`` class with an ``__init__`` is skipped at collection.
An ``async def test_...`` with no asyncio or anyio mark never
runs its body at all in a plain pytest setup. A fixture that
returns an open file instead of yielding it never gets its
cleanup. ``pytest.raises`` wrapped around three statements
passes if any of them raises, including the setup line you
were not testing. ``parametrize`` with a misspelled argument
name fails at collection, but ``parametrize`` with a shared
list value passes until one case mutates it for the next.

pytest-traps parses Python source with the standard library
``ast`` module and flags the shapes that produce those bugs,
explaining in plain English what pytest actually does with
the code and what to write instead: call the mock assertion,
assert the value rather than a tuple of it, yield the
resource from the fixture so teardown runs, keep the
``raises`` block to the one line under test, spell the mark
the way the plugin registered it. It never imports or
executes the code it scans, which matters here more than
usual: importing a test module runs its module-level code,
its fixtures' decorators, and sometimes the very setup the
test was supposed to isolate. Standard library only,
Python 3.9+.

Detection is name- and shape-based. It knows that a decorator
called ``fixture`` or ``parametrize`` and a call called
``pytest.raises`` are almost certainly pytest's, that a
function named ``test_...`` in a test file is meant to be
collected, and that fixtures defined in the same file have
the scopes written on them. It does not read ``conftest.py``
in another directory, resolve plugins, or know whether your
project sets ``asyncio_mode = auto`` or registers a custom
mark with a name one letter away from ``skip``. That trade
is deliberate and documented in the README: the alternative,
resolving the whole environment, would mean importing the
code being scanned.
"""

import argparse
import ast
import difflib
import json
import os
import sys
from typing import NamedTuple

__version__ = "0.1.0"

SEVERITY_RANK = {"error": 0, "warning": 1, "info": 2}

# Stable rule codes. The slug is the human-readable name; the code
# never changes once shipped, so CI baselines can key on it.
RULES = {
    "PT001": "syntax-error",
    "PT002": "test-returns-value",
    "PT003": "assert-tuple",
    "PT004": "assert-equality-bool-none",
    "PT005": "raises-empty-block",
    "PT006": "raises-multiple-statements",
    "PT007": "raises-match-regex",
    "PT008": "raises-too-broad",
    "PT009": "fixture-multiple-yields",
    "PT010": "fixture-yield-no-teardown",
    "PT011": "fixture-returns-resource",
    "PT012": "fixture-scope-mismatch",
    "PT013": "parametrize-mutable-value",
    "PT014": "parametrize-argname-mismatch",
    "PT015": "parametrize-duplicate-ids",
    "PT016": "test-class-has-init",
    "PT017": "test-not-collected",
    "PT018": "async-test-no-mark",
    "PT019": "patch-target-shape",
    "PT020": "approx-misuse",
    "PT021": "approx-non-numeric",
    "PT022": "approx-compared-to-approx",
    "PT023": "mock-assert-not-called",
    "PT024": "xfail-without-strict",
    "PT025": "skipif-constant-condition",
    "PT026": "mark-name-typo",
    "PT027": "fixture-shadows-builtin",
    "PT028": "tmpdir-legacy",
    "PT029": "capsys-readouterr-twice",
    "PT030": "monkeypatch-undo-confusion",
    "PT031": "parametrize-values-not-tuples",
    "PT032": "parametrize-ids-length-mismatch",
    "PT033": "autouse-fixture-returns-value",
    "PT034": "setup-teardown-name-typo",
    "PT035": "assert-constant",
    "PT036": "empty-test",
    "PT037": "test-no-assert",
    "PT038": "parametrize-generator-values",
    "PT039": "fixture-params-mutable",
    "PT040": "usefixtures-unknown-name",
    "PT041": "indirect-parametrize-unknown",
    "PT042": "warns-misuse",
    "PT043": "addfinalizer-after-yield",
    "PT044": "duplicate-test-name",
}

SEVERITIES = {
    "PT001": "error", "PT002": "warning", "PT003": "error",
    "PT004": "info", "PT005": "error", "PT006": "warning",
    "PT007": "warning", "PT008": "warning", "PT009": "error",
    "PT010": "info", "PT011": "warning", "PT012": "error",
    "PT013": "info", "PT014": "error", "PT015": "warning",
    "PT016": "warning", "PT017": "warning", "PT018": "warning",
    "PT019": "warning", "PT020": "warning", "PT021": "warning",
    "PT022": "warning", "PT023": "error", "PT024": "info",
    "PT025": "warning", "PT026": "warning", "PT027": "warning",
    "PT028": "info", "PT029": "warning", "PT030": "warning",
    "PT031": "error", "PT032": "error", "PT033": "info",
    "PT034": "warning", "PT035": "warning", "PT036": "warning",
    "PT037": "warning", "PT038": "info", "PT039": "warning",
    "PT040": "error", "PT041": "error", "PT042": "error",
    "PT043": "error", "PT044": "warning",
}


class Finding(NamedTuple):
    file: str
    line: int
    col: int
    severity: str  # "error", "warning" or "info"
    code: str       # stable code, e.g. "PT023"
    rule: str       # slug, e.g. "mock-assert-not-called"
    message: str

    def __str__(self):
        return "%s:%d:%d: %s %s %s: %s" % (
            self.file, self.line, self.col, self.severity,
            self.code, self.rule, self.message)

    def as_dict(self):
        return {"file": self.file, "line": self.line,
                "col": self.col, "severity": self.severity,
                "code": self.code, "rule": self.rule,
                "message": self.message}


# ------------------------------------------------------------------
# Name classification. Detection is name- and shape-based only:
# the tool has no types, reads no conftest.py, and follows no
# imports into other files, so it leans on the names pytest code
# conventionally uses.
# ------------------------------------------------------------------

KNOWN_MARKS = {
    "skip", "skipif", "xfail", "parametrize", "usefixtures",
    "filterwarnings", "asyncio", "anyio", "timeout", "slow",
    "integration", "unit", "smoke", "regression", "flaky",
    "django_db", "transaction", "serial", "tryfirst",
    "trylast", "hookwrapper", "firstresult",
}
# Marks pytest itself ships; a near miss of one of these is
# almost certainly a typo, while a far-off name is a custom
# mark and none of our business.
CORE_MARKS = {"skip", "skipif", "xfail", "parametrize",
              "usefixtures", "filterwarnings", "asyncio",
              "anyio"}
BUILTIN_FIXTURES = {
    "tmp_path", "tmp_path_factory", "tmpdir", "tmpdir_factory",
    "capsys", "capfd", "capsysbinary", "capfdbinary", "caplog",
    "monkeypatch", "request", "pytestconfig", "cache",
    "recwarn", "doctest_namespace", "record_property",
    "record_testsuite_property", "record_xml_attribute",
    "anyio_backend", "event_loop", "mocker", "mock",
    "benchmark", "live_server", "client", "db",
    "django_db_blocker", "settings", "rf", "admin_user",
    "admin_client", "capman", "testrun_uid", "worker_id",
    "shared_datadir", "datadir", "snapshot", "freezer",
    "httpx_mock", "respx_mock", "responses", "requests_mock",
    "aioresponses", "faker", "hypothesis", "subtests",
}
# Mock assertion attributes. As a bare expression statement
# every one of these is a no-op that looks like a check.
# Only pytest's own fixtures count as shadowed; plugin
# fixtures like db or client are routinely defined by hand.
CORE_BUILTIN_FIXTURES = {
    "tmp_path", "tmp_path_factory", "tmpdir", "tmpdir_factory",
    "capsys", "capfd", "capsysbinary", "capfdbinary", "caplog",
    "monkeypatch", "request", "pytestconfig", "cache",
    "recwarn", "doctest_namespace", "record_property",
    "record_testsuite_property", "record_xml_attribute",
    "capman", "testrun_uid", "worker_id",
}
BUILTIN_SCOPES = {
    "tmp_path": "function", "tmpdir": "function",
    "capsys": "function", "capfd": "function",
    "capsysbinary": "function", "capfdbinary": "function",
    "caplog": "function", "monkeypatch": "function",
    "recwarn": "function", "tmp_path_factory": "session",
    "tmpdir_factory": "session", "pytestconfig": "session",
    "cache": "session", "testrun_uid": "session",
    "worker_id": "session",
}
MOCK_ASSERT_ATTRS = {
    "assert_called", "assert_called_once", "assert_called_with",
    "assert_called_once_with", "assert_any_call",
    "assert_has_calls", "assert_not_called",
    "assert_not_awaited", "assert_awaited",
    "assert_awaited_once", "assert_awaited_with",
    "assert_awaited_once_with", "assert_any_await",
    "assert_has_awaits",
}
# Calls whose result holds something that wants closing. A
# fixture that returns one of these never runs cleanup; a
# fixture that yields one does.
RESOURCE_CALLS = {
    "open", "connect", "create_connection", "socket",
    "NamedTemporaryFile", "TemporaryFile", "TemporaryDirectory",
    "mkstemp", "mkdtemp", "Popen", "Session", "Client",
    "create_engine", "engine", "pool", "lock", "Lock",
    "acquire",
}
SCOPE_RANK = {"function": 0, "class": 1, "module": 2,
              "package": 3, "session": 4}
SETUP_TEARDOWN = {
    "setup_method", "teardown_method", "setup_class",
    "teardown_class", "setup_module", "teardown_module",
    "setup_function", "teardown_function",
}
SKIP_DIRS = {".git", "__pycache__", "venv", ".venv", ".tox",
             "node_modules", ".mypy_cache", ".pytest_cache",
             ".eggs", "dist", "build"}


def _dotted(node):
    """Dotted path of a Name/Attribute chain, else None."""
    parts = []
    cur = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        return ".".join(reversed(parts))
    return None


def _short_name(node):
    """Last component of a call/attribute/name, else None."""
    target = node.func if isinstance(node, ast.Call) else node
    dotted = _dotted(target)
    if dotted:
        return dotted.rsplit(".", 1)[-1]
    return None


def _kwargs(call):
    return {kw.arg: kw.value for kw in call.keywords
            if kw.arg is not None}


def _literal(node):
    """(True, value) for a plain literal, else (False, None)."""
    if isinstance(node, ast.Constant):
        return True, node.value
    if isinstance(node, ast.UnaryOp) and \
            isinstance(node.op, (ast.USub, ast.UAdd)) and \
            isinstance(node.operand, ast.Constant) and \
            isinstance(node.operand.value, (int, float)):
        sign = -1 if isinstance(node.op, ast.USub) else 1
        return True, sign * node.operand.value
    return False, None


def _is_none(node):
    return isinstance(node, ast.Constant) and node.value is None


def _params(func):
    args = func.args
    names = [a.arg for a in
             list(getattr(args, "posonlyargs", [])) + list(args.args)]
    names += [a.arg for a in args.kwonlyargs]
    if args.vararg:
        names.append(args.vararg.arg)
    if args.kwarg:
        names.append(args.kwarg.arg)
    return names


def _decorators(func):
    """[(dotted_name, call_or_None, node)] for each decorator."""
    out = []
    for dec in func.decorator_list:
        if isinstance(dec, ast.Call):
            out.append((_dotted(dec.func) or "", dec, dec))
        else:
            out.append((_dotted(dec) or "", None, dec))
    return out


def _mark_name(dotted):
    """'pytest.mark.skipif' -> 'skipif', else None."""
    parts = dotted.split(".")
    if len(parts) >= 2 and parts[-2] == "mark":
        return parts[-1]
    return None


def _is_fixture_decorator(dotted):
    return dotted == "fixture" or dotted.endswith(".fixture")


def _body_without_docstring(func):
    body = list(func.body)
    if body and isinstance(body[0], ast.Expr) and \
            isinstance(body[0].value, ast.Constant) and \
            isinstance(body[0].value.value, str):
        body = body[1:]
    return body


def _walk_own(func):
    """Nodes in *func* without descending into nested functions."""
    stack = list(func.body)
    while stack:
        node = stack.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef,
                                  ast.AsyncFunctionDef,
                                  ast.Lambda)):
                continue
            stack.append(child)


def _is_mutable_literal(node):
    return isinstance(node, (ast.List, ast.Dict, ast.Set)) or \
        (isinstance(node, ast.Call) and
         _short_name(node) in ("list", "dict", "set",
                               "bytearray", "OrderedDict",
                               "Counter", "defaultdict"))


class _Fixture(object):
    def __init__(self, func, call):
        self.func = func
        self.name = func.name
        self.scope = "function"
        self.autouse = False
        self.params_node = None
        if call is not None:
            kw = _kwargs(call)
            ok, val = _literal(kw["scope"]) if "scope" in kw \
                else (False, None)
            if ok and isinstance(val, str) and val in SCOPE_RANK:
                self.scope = val
            ok, val = _literal(kw["autouse"]) if "autouse" in kw \
                else (False, None)
            self.autouse = bool(ok and val)
            self.params_node = kw.get("params")
            # @pytest.fixture(name="db") renames the fixture.
            ok, val = _literal(kw["name"]) if "name" in kw \
                else (False, None)
            if ok and isinstance(val, str):
                self.name = val


class _Scanner(object):
    def __init__(self, text, filename):
        self.text = text
        self.filename = filename
        self.findings = []
        self.fixtures = {}       # fixture name -> _Fixture
        self.fixture_funcs = set()  # id(func) that are fixtures
        base = os.path.basename(filename or "")
        self.is_test_file = base.startswith("test_") or \
            base.endswith("_test.py") or base == "conftest.py"

    def add(self, node, code, message):
        self.findings.append(Finding(
            file=self.filename,
            line=getattr(node, "lineno", 1),
            col=getattr(node, "col_offset", 0),
            severity=SEVERITIES[code], code=code,
            rule=RULES[code], message=message))

    def run(self):
        try:
            tree = ast.parse(self.text)
        except SyntaxError as exc:
            self.findings.append(Finding(
                file=self.filename, line=exc.lineno or 1,
                col=(exc.offset or 1) - 1,
                severity=SEVERITIES["PT001"], code="PT001",
                rule=RULES["PT001"],
                message="this file does not parse (%s), so "
                        "pytest collects nothing from it and "
                        "every test in it silently does not "
                        "run" % (exc.msg or "syntax error")))
            return self._sorted()
        self._collect_fixtures(tree)
        self._check_duplicates(tree)
        self._check_classes(tree)
        for node, in_test_class in self._functions(tree):
            self._check_function(node, in_test_class)
        self._check_expressions(tree)
        return self._sorted()

    def _sorted(self):
        return sorted(self.findings,
                      key=lambda f: (f.line, f.col, f.code))

    # ----------------------------------------------------------
    # Collection
    # ----------------------------------------------------------
    def _functions(self, tree):
        """(func, in_test_class) for every function in the file."""
        out = []

        def visit(node, in_test_class):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.ClassDef):
                    visit(child, child.name.startswith("Test"))
                elif isinstance(child, (ast.FunctionDef,
                                        ast.AsyncFunctionDef)):
                    out.append((child, in_test_class))
                    visit(child, in_test_class)
                else:
                    visit(child, in_test_class)
        visit(tree, False)
        return out

    def _collect_fixtures(self, tree):
        for func, _ in self._functions(tree):
            for dotted, call, _node in _decorators(func):
                if _is_fixture_decorator(dotted):
                    fixture = _Fixture(func, call)
                    self.fixture_funcs.add(id(func))
                    if fixture.name in CORE_BUILTIN_FIXTURES:
                        self.add(
                            func, "PT027",
                            "this fixture is named %s, which "
                            "shadows pytest's built-in %s "
                            "fixture for every test that can "
                            "see it: tests asking for %s now "
                            "get this instead, including ones "
                            "in other files that never heard "
                            "of it. Rename it, or keep the "
                            "override only if replacing the "
                            "built-in everywhere is really "
                            "the intent"
                            % (fixture.name, fixture.name,
                               fixture.name))
                    elif fixture.name in self.fixtures:
                        self.add(
                            func, "PT027",
                            "a fixture named %s is already "
                            "defined in this file; pytest "
                            "uses the later definition and "
                            "the earlier one is dead code "
                            "that still looks live in "
                            "review. Rename one of them"
                            % fixture.name)
                    self.fixtures[fixture.name] = fixture
                    break
        for fixture in list(self.fixtures.values()):
            self._check_fixture(fixture)

    def _check_duplicates(self, tree):
        def scan(body, where):
            seen = {}
            for node in body:
                if isinstance(node, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)) and \
                        node.name.startswith("test_"):
                    if node.name in seen:
                        self.add(
                            node, "PT044",
                            "%s is defined twice %s (first "
                            "at line %d); Python keeps the "
                            "second definition, so pytest "
                            "collects one test and the "
                            "first body never runs, however "
                            "green the suite looks. Rename "
                            "one of them"
                            % (node.name, where, seen[node.name]))
                    seen[node.name] = node.lineno
        scan(tree.body, "at module level")
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                scan(node.body, "in class %s" % node.name)

    def _check_classes(self, tree):
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            if node.name.startswith("Test"):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef,
                                         ast.AsyncFunctionDef)) \
                            and item.name == "__init__":
                        self.add(
                            item, "PT016",
                            "%s defines __init__, and pytest "
                            "refuses to collect test classes "
                            "with an __init__ (it warns and "
                            "skips the whole class), so none "
                            "of its tests run. Move the "
                            "setup into a fixture or "
                            "setup_method" % node.name)
            # setup/teardown near misses, in any class.
            for item in node.body:
                if not isinstance(item, (ast.FunctionDef,
                                         ast.AsyncFunctionDef)):
                    continue
                name = item.name
                if name in SETUP_TEARDOWN or \
                        name.startswith("test_") or \
                        name in ("__init__", "setUp", "tearDown",
                                  "setUpClass", "tearDownClass"):
                    continue
                close = difflib.get_close_matches(
                    name, sorted(SETUP_TEARDOWN), n=1, cutoff=0.75)
                if close and ("setup" in name or
                              "teardown" in name or
                              "set_up" in name or
                              "tear_down" in name):
                    self.add(
                        item, "PT034",
                        "%s is not a name pytest calls; the "
                        "xunit hook is %s. As written this "
                        "method is dead code and the setup "
                        "or teardown in it never runs, "
                        "which usually surfaces as tests "
                        "that pass alone and fail together"
                        % (name, close[0]))

    # ----------------------------------------------------------
    # Fixtures
    # ----------------------------------------------------------
    def _check_fixture(self, fixture):
        func = fixture.func
        yields = [n for n in _walk_own(func)
                  if isinstance(n, (ast.Yield, ast.YieldFrom))]
        returns = [n for n in _walk_own(func)
                   if isinstance(n, ast.Return)
                   and n.value is not None and not _is_none(n.value)]
        if len(yields) > 1:
            self.add(
                yields[1], "PT009",
                "fixture %s yields more than once; pytest "
                "takes the first yielded value as the fixture "
                "and treats the rest of the function as "
                "teardown, so a second yield raises "
                "'fixture function has more than one yield' "
                "at teardown time, after the test already "
                "passed. Yield once, and put cleanup after "
                "that single yield" % fixture.name)
        if len(yields) == 1:
            body = _body_without_docstring(func)
            last = body[-1] if body else None
            yield_stmt = None
            for stmt in body:
                if any(n is yields[0] for n in ast.walk(stmt)):
                    yield_stmt = stmt
            if yield_stmt is not None and yield_stmt is last and \
                    isinstance(yield_stmt, ast.Expr):
                self.add(
                    yields[0], "PT010",
                    "fixture %s yields as its last statement, "
                    "so there is no teardown code after the "
                    "yield and the yield buys nothing over a "
                    "plain return. Either return the value, "
                    "or add the cleanup after the yield that "
                    "the yield was presumably for"
                    % fixture.name)
            # addfinalizer registered after the yield.
            for node in _walk_own(func):
                if isinstance(node, ast.Call) and \
                        _short_name(node) == "addfinalizer" and \
                        node.lineno > yields[0].lineno:
                    self.add(
                        node, "PT043",
                        "request.addfinalizer is called after "
                        "the yield in fixture %s, which is "
                        "teardown time: pytest has already "
                        "taken the fixture value and will "
                        "not run a finalizer registered "
                        "this late the way you expect (it "
                        "can raise or be dropped). Register "
                        "the finalizer before the yield, or "
                        "just put the cleanup after the "
                        "yield directly" % fixture.name)
        if not yields:
            for ret in returns:
                value = ret.value
                if isinstance(value, ast.Call) and \
                        _short_name(value) in RESOURCE_CALLS:
                    self.add(
                        ret, "PT011",
                        "fixture %s returns the result of "
                        "%s() instead of yielding it, so "
                        "nothing ever closes it: pytest "
                        "only runs teardown code after a "
                        "yield (or a registered finalizer). "
                        "Yield the value and close it after "
                        "the yield"
                        % (fixture.name, _short_name(value)))
                if fixture.autouse:
                    self.add(
                        ret, "PT033",
                        "fixture %s is autouse and returns "
                        "a value, but no test can receive "
                        "an autouse fixture's value by "
                        "naming it the way a normal fixture "
                        "is requested -- autouse is for "
                        "side effects. If tests need the "
                        "value, drop autouse and request it "
                        "by name; if they do not, drop the "
                        "return" % fixture.name)
        if fixture.params_node is not None and \
                isinstance(fixture.params_node,
                           (ast.List, ast.Tuple)):
            for elt in fixture.params_node.elts:
                if _is_mutable_literal(elt):
                    self.add(
                        elt, "PT039",
                        "fixture %s has a mutable value in "
                        "params=; the same object is handed "
                        "to every test that uses this "
                        "param, so one test mutating it "
                        "changes what the next test sees "
                        "and the failure depends on test "
                        "order. Pass an immutable param "
                        "(a tuple, a frozenset, a string "
                        "key) and build the mutable value "
                        "inside the fixture" % fixture.name)
                    break
        # Scope mismatch against fixtures defined in this file.
        for param in _params(func):
            if param in ("self", "cls", "request"):
                continue
            dep = self.fixtures.get(param)
            dep_scope = dep.scope if dep is not None else \
                BUILTIN_SCOPES.get(param)
            if dep_scope is not None and \
                    SCOPE_RANK[dep_scope] < SCOPE_RANK[fixture.scope]:
                self.add(
                    func, "PT012",
                    "fixture %s has scope=%r but depends on "
                    "%s, which is %s-scoped; pytest raises "
                    "ScopeMismatch at setup and every test "
                    "using %s errors before its body runs. "
                    "Widen %s's scope or narrow %s's"
                    % (fixture.name, fixture.scope, param,
                       dep_scope, fixture.name, param,
                       fixture.name))

    # ----------------------------------------------------------
    # Test functions
    # ----------------------------------------------------------
    def _is_test(self, func, in_test_class):
        return func.name.startswith("test_") or \
            (in_test_class and func.name.startswith("test"))

    def _check_function(self, func, in_test_class):
        is_fixture = id(func) in self.fixture_funcs
        is_test = self._is_test(func, in_test_class) and \
            not is_fixture
        params = _params(func)
        marks = []
        for dotted, call, node in _decorators(func):
            mark = _mark_name(dotted)
            if mark:
                marks.append(mark)
                self._check_mark(mark, call, node, func)
            if dotted.endswith("parametrize"):
                self._check_parametrize(call, node, func)
            if dotted.endswith("usefixtures"):
                self._check_usefixtures(call, node)
        if "tmpdir" in params or "tmpdir_factory" in params:
            legacy = "tmpdir" if "tmpdir" in params \
                else "tmpdir_factory"
            self.add(
                func, "PT028",
                "%s uses the legacy %s fixture, which "
                "returns a py.path.local instead of a "
                "pathlib.Path; it still works, but it is "
                "the deprecated spelling and mixes badly "
                "with Path-expecting helpers. Use %s "
                "instead"
                % (func.name, legacy,
                   "tmp_path" if legacy == "tmpdir"
                   else "tmp_path_factory"))
        if not is_test:
            if self.is_test_file and not is_fixture and \
                    in_test_class is False and \
                    not func.name.startswith("_") and \
                    func.name not in SETUP_TEARDOWN and \
                    not func.name.startswith("test"):
                # Assert-bearing helper that looks like a test
                # pytest will never collect.
                if any(isinstance(n, ast.Assert)
                       for n in _walk_own(func)) and \
                        func.name.split("_")[0] in (
                            "check", "verify", "ensure",
                            "validate", "should", "assert"):
                    self.add(
                        func, "PT017",
                        "%s contains assertions but its name "
                        "does not start with test_, so "
                        "pytest never collects it and it "
                        "has never run. Rename it to "
                        "test_%s if it is a test, or prefix "
                        "it with an underscore if it is a "
                        "helper"
                        % (func.name,
                           func.name.split("_", 1)[-1]
                           if "_" in func.name else func.name))
            return
        body = _body_without_docstring(func)
        empty = not body or all(
            isinstance(stmt, (ast.Pass,)) or
            (isinstance(stmt, ast.Expr) and
             isinstance(stmt.value, ast.Constant) and
             stmt.value.value is Ellipsis)
            for stmt in body)
        if empty:
            self.add(
                func, "PT036",
                "%s has an empty body, so it passes by "
                "doing nothing and will keep passing "
                "whatever breaks. Write the test, or mark "
                "it xfail/skip with a reason so the gap is "
                "visible in the report" % func.name)
            return
        for node in _walk_own(func):
            if isinstance(node, ast.Return) and \
                    node.value is not None and \
                    not _is_none(node.value):
                self.add(
                    node, "PT002",
                    "%s returns a value instead of asserting "
                    "it; pytest ignores test return values "
                    "(newer versions warn, older ones passed "
                    "silently), so this test checks nothing "
                    "about the returned value. Assert on it"
                    % func.name)
        if isinstance(func, ast.AsyncFunctionDef) and \
                not ({"asyncio", "anyio"} & set(marks)) and \
                "anyio_backend" not in params:
            self.add(
                func, "PT018",
                "%s is async but has no asyncio or anyio "
                "mark; plain pytest does not await test "
                "coroutines, so the body never runs (at "
                "best you get a warning about a coroutine "
                "never awaited, at worst a green test that "
                "checked nothing). Add the mark your "
                "project uses, or make it a plain def. "
                "Ignore this if your config sets "
                "asyncio_mode = auto" % func.name)
        if not self._has_check(func):
            self.add(
                func, "PT037",
                "%s contains no assert, pytest.raises, "
                "pytest.warns, mock assertion or pytest."
                "fail, so it passes as long as nothing "
                "raises -- including when the code under "
                "test returns the wrong answer. Assert on "
                "the result, or rename it if it is really "
                "a smoke test that only checks for "
                "exceptions" % func.name)
        self._check_capsys_monkeypatch(func)

    def _has_check(self, func):
        for node in _walk_own(func):
            if isinstance(node, ast.Assert):
                return True
            if isinstance(node, ast.Attribute) and \
                    node.attr in MOCK_ASSERT_ATTRS:
                return True
            if isinstance(node, ast.Call):
                short = _short_name(node)
                dotted = _dotted(node.func) or ""
                if short in MOCK_ASSERT_ATTRS or short in (
                        "raises", "warns", "fail", "deprecated_call"):
                    return True
                if dotted.endswith(".assert_called") or \
                        "assert" in (short or ""):
                    return True
        return False

    def _check_capsys_monkeypatch(self, func):
        readouterr = []
        for node in _walk_own(func):
            if not isinstance(node, ast.Call):
                continue
            short = _short_name(node)
            if short == "readouterr":
                readouterr.append(node)
            if short == "undo" and \
                    (_dotted(node.func) or "").startswith(
                        "monkeypatch"):
                self.add(
                    node, "PT030",
                    "monkeypatch.undo() is called inside "
                    "the test; pytest already undoes every "
                    "monkeypatch change at teardown, and "
                    "undoing mid-test also undoes changes "
                    "made by fixtures, so later lines run "
                    "against a half-restored environment "
                    "that is hard to reason about. Scope "
                    "the change with monkeypatch.context() "
                    "instead, or let teardown handle it")
            if short == "setattr" and \
                    (_dotted(node.func) or "").startswith(
                        "monkeypatch"):
                if len(node.args) == 2 and \
                        isinstance(node.args[0], ast.Constant) \
                        and isinstance(node.args[0].value, str) \
                        and "." not in node.args[0].value:
                    self.add(
                        node, "PT030",
                        "monkeypatch.setattr is called with "
                        "a bare string and a value; the "
                        "two-argument form expects a dotted "
                        "path like \"module.attribute\" "
                        "plus the value, so a string with "
                        "no dot in it cannot be resolved to "
                        "an attribute and raises at setup. "
                        "Use monkeypatch.setattr(obj, "
                        "\"attr\", value) or the full "
                        "dotted path")
        if len(readouterr) > 1:
            self.add(
                readouterr[1], "PT029",
                "capsys.readouterr() is called more than "
                "once in %s; each call drains the captured "
                "output, so the second call only sees what "
                "was printed after the first and an "
                "assertion on the full output silently "
                "checks an empty or partial string. Call "
                "it once and keep the result" % func.name)

    # ----------------------------------------------------------
    # Marks and parametrize
    # ----------------------------------------------------------
    def _check_mark(self, mark, call, node, func):
        if mark not in KNOWN_MARKS:
            close = difflib.get_close_matches(
                mark, sorted(CORE_MARKS), n=1, cutoff=0.7)
            if close:
                self.add(
                    node, "PT026",
                    "pytest.mark.%s looks like a typo for "
                    "pytest.mark.%s; pytest happily registers "
                    "an unknown mark and does nothing with "
                    "it, so the skip/xfail/parametrize you "
                    "meant never happens and the test runs "
                    "(or not) for the wrong reason. Fix the "
                    "spelling, or register the mark in your "
                    "config if it is really custom"
                    % (mark, close[0]))
            return
        kw = _kwargs(call) if call is not None else {}
        if mark == "xfail":
            ok, val = _literal(kw["strict"]) if "strict" in kw \
                else (False, None)
            if not (ok and val is True):
                self.add(
                    node, "PT024",
                    "this xfail has no strict=True, so if "
                    "the bug gets fixed and the test starts "
                    "passing, pytest reports XPASS and the "
                    "suite stays green -- the marker then "
                    "hides a fixed bug forever. Add "
                    "strict=True (or set xfail_strict in "
                    "config) so an unexpected pass fails "
                    "the build and someone removes the "
                    "marker")
        if mark == "skipif" and call is not None and call.args:
            ok, val = _literal(call.args[0])
            if ok and isinstance(val, (bool, int)):
                if val:
                    msg = ("this skipif condition is the "
                           "constant %r, so the test is "
                           "always skipped; if that is "
                           "intended, plain skip says it "
                           "more honestly, and if it is not, "
                           "the real condition never got "
                           "written" % (val,))
                else:
                    msg = ("this skipif condition is the "
                           "constant %r, so it never skips "
                           "anything; the guard you meant "
                           "to write is not there" % (val,))
                self.add(node, "PT025", msg)

    def _check_usefixtures(self, call, node):
        if call is None:
            return
        for arg in call.args:
            ok, val = _literal(arg)
            if ok and isinstance(val, str) and \
                    val not in self.fixtures and \
                    val not in BUILTIN_FIXTURES:
                self.add(
                    arg, "PT040",
                    "usefixtures(%r) names a fixture that "
                    "is not defined in this file and is not "
                    "a pytest built-in; if it does not live "
                    "in a conftest.py above this file, "
                    "pytest errors at setup with 'fixture "
                    "%s not found' and the test never runs. "
                    "Check the spelling"
                    % (val, val))

    def _check_parametrize(self, call, node, func):
        if call is None or len(call.args) < 2:
            return
        names = []
        ok, val = _literal(call.args[0])
        if ok and isinstance(val, str):
            names = [n.strip() for n in val.split(",")
                     if n.strip()]
        elif isinstance(call.args[0], (ast.List, ast.Tuple)):
            for elt in call.args[0].elts:
                ok, val = _literal(elt)
                if ok and isinstance(val, str):
                    names.append(val)
        if not names:
            return
        params = _params(func)
        has_kwargs = func.args.kwarg is not None
        for name in names:
            if name not in params and not has_kwargs:
                self.add(
                    call.args[0], "PT014",
                    "parametrize supplies %r but %s has no "
                    "parameter with that name (it takes %s); "
                    "pytest fails at collection with an "
                    "error about the test function "
                    "arguments, so none of the cases run. "
                    "Fix the spelling on one side"
                    % (name, func.name,
                       ", ".join(params) or "no parameters"))
        values = call.args[1]
        kw = _kwargs(call)
        if isinstance(values, ast.GeneratorExp):
            self.add(
                values, "PT038",
                "the parametrize values for %s are a "
                "generator expression; pytest consumes it "
                "once at collection, which works, but the "
                "cases cannot be inspected, counted or "
                "reused, ids cannot be derived from a "
                "second pass, and a generator that raises "
                "halfway fails collection for the whole "
                "file. Materialize it into a list"
                % func.name)
            return
        if not isinstance(values, (ast.List, ast.Tuple)):
            return
        elts = list(values.elts)
        for elt in elts:
            # Unwrap pytest.param(...)
            inner = elt.args[0] if isinstance(elt, ast.Call) \
                and _short_name(elt) == "param" and elt.args \
                else elt
            if len(names) > 1 and not isinstance(
                    elt, (ast.Tuple, ast.List)) and not (
                    isinstance(elt, ast.Call) and
                    _short_name(elt) == "param"):
                self.add(
                    elt, "PT031",
                    "parametrize declares %d names (%s) but "
                    "this value is not a tuple, so pytest "
                    "cannot unpack it into %s and "
                    "collection fails. Wrap each case in "
                    "a tuple: (%s)"
                    % (len(names), ", ".join(names),
                       ", ".join(names),
                       ", ".join(names)))
                break
            if len(names) > 1 and isinstance(
                    inner, (ast.Tuple, ast.List)):
                pieces = inner.elts
            elif isinstance(elt, ast.Call) and \
                    _short_name(elt) == "param":
                pieces = list(elt.args)
            else:
                pieces = [inner]
            if any(_is_mutable_literal(p) for p in pieces):
                self.add(
                    elt, "PT013",
                    "a parametrize value for %s is a "
                    "mutable literal; the same list/dict/"
                    "set object is shared by every run of "
                    "this case (including reruns and "
                    "repeat plugins), so a test that "
                    "mutates its input changes what the "
                    "next run sees. Pass an immutable "
                    "value (tuple, frozenset) and build "
                    "the mutable one inside the test, or "
                    "copy it there" % func.name)
                break
        # Duplicate literal cases / ids.
        seen = {}
        for elt in elts:
            try:
                key = ast.dump(elt)
            except Exception:
                continue
            if key in seen and isinstance(
                    elt, (ast.Tuple, ast.List, ast.Constant)):
                self.add(
                    elt, "PT015",
                    "this parametrize case duplicates the "
                    "one at line %d, so the same test runs "
                    "twice under ids pytest has to "
                    "disambiguate with a suffix; one of "
                    "them was probably meant to be a "
                    "different case. Change or remove the "
                    "duplicate" % seen[key])
                break
            seen[key] = elt.lineno
        ids_node = kw.get("ids")
        if ids_node is not None and isinstance(
                ids_node, (ast.List, ast.Tuple)):
            if len(ids_node.elts) != len(elts):
                self.add(
                    ids_node, "PT032",
                    "ids= has %d entries but there are %d "
                    "parametrize cases; pytest raises at "
                    "collection when the lengths differ, "
                    "so none of the cases run. Make ids "
                    "the same length as the values, or use "
                    "a callable that builds an id from "
                    "each value"
                    % (len(ids_node.elts), len(elts)))
            else:
                seen_ids = {}
                for elt in ids_node.elts:
                    ok, val = _literal(elt)
                    if ok and isinstance(val, str):
                        if val in seen_ids:
                            self.add(
                                elt, "PT015",
                                "the parametrize id %r is "
                                "used twice; pytest appends "
                                "a suffix to keep node ids "
                                "unique, so selecting this "
                                "case by the id you wrote "
                                "runs only the first one. "
                                "Give each case its own id"
                                % val)
                            break
                        seen_ids[val] = elt.lineno
        indirect = kw.get("indirect")
        if indirect is not None:
            indirect_names = []
            ok, val = _literal(indirect)
            if ok and isinstance(val, str):
                indirect_names = [val]
            elif isinstance(indirect, (ast.List, ast.Tuple)):
                for elt in indirect.elts:
                    ok, val = _literal(elt)
                    if ok and isinstance(val, str):
                        indirect_names.append(val)
            for name in indirect_names:
                if name not in names:
                    self.add(
                        indirect, "PT041",
                        "indirect=%r names %r, which is not "
                        "one of the parametrize names (%s); "
                        "pytest treats an indirect name "
                        "that was never parametrized as an "
                        "error at collection. Add %r to the "
                        "parametrize names or drop it from "
                        "indirect"
                        % (name, name, ", ".join(names), name))

    # ----------------------------------------------------------
    # Expression-level checks, anywhere in the file
    # ----------------------------------------------------------
    def _check_expressions(self, tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.Assert):
                self._check_assert(node)
            elif isinstance(node, ast.Expr) and \
                    isinstance(node.value, ast.Attribute) and \
                    node.value.attr in MOCK_ASSERT_ATTRS:
                self.add(
                    node, "PT023",
                    "%s is accessed but never called -- "
                    "there are no parentheses, so this line "
                    "is a no-op that passes whether or not "
                    "the mock was called. This is the "
                    "classic green test that checks "
                    "nothing. Call it: %s(...)"
                    % (node.value.attr, node.value.attr))
            elif isinstance(node, ast.With):
                for item in node.items:
                    if isinstance(item.context_expr, ast.Call):
                        short = _short_name(item.context_expr)
                        if short == "raises":
                            self._check_raises(
                                item.context_expr, node)
                        elif short == "warns":
                            self._check_warns(
                                item.context_expr, node)
            elif isinstance(node, ast.Call):
                short = _short_name(node)
                dotted = _dotted(node.func) or ""
                if short == "approx":
                    self._check_approx(node)
                elif short == "patch" or \
                        dotted.endswith("mock.patch") or \
                        dotted.endswith("patch.object") or \
                        dotted.endswith("patch.dict"):
                    self._check_patch(node, dotted)
            elif isinstance(node, ast.Compare):
                self._check_compare(node)

    def _check_assert(self, node):
        test = node.test
        if isinstance(test, ast.Tuple) and test.elts:
            self.add(
                node, "PT003",
                "this asserts a tuple, and a non-empty "
                "tuple is always truthy, so the assertion "
                "passes whatever the first element is. "
                "This usually comes from writing assert "
                "(value, \"message\") in the unittest "
                "style; pytest wants assert value, "
                "\"message\" without the parentheses "
                "making it a tuple")
            return
        ok, val = _literal(test)
        if ok and isinstance(val, (bool, int, float, str)):
            if val:
                self.add(
                    node, "PT035",
                    "assert %r always passes; it reads as "
                    "a placeholder that was never filled "
                    "in, and it will keep passing when the "
                    "code breaks. Assert on the actual "
                    "result" % (val,))
            else:
                self.add(
                    node, "PT035",
                    "assert %r always fails; if this is a "
                    "placeholder for a test that is not "
                    "written yet, mark it xfail or skip "
                    "with a reason instead, so the suite "
                    "reports the gap rather than a "
                    "failure nobody reads" % (val,))

    def _check_compare(self, node):
        operands = [node.left] + list(node.comparators)
        for op, left, right in zip(node.ops, operands,
                                   operands[1:]):
            if isinstance(op, (ast.Eq, ast.NotEq)):
                for side, other in ((left, right),
                                    (right, left)):
                    ok, val = _literal(side)
                    if ok and (val is True or val is False
                               or val is None):
                        self.add(
                            node, "PT004",
                            "comparing with == %r instead of "
                            "using 'is %r' (or asserting the "
                            "value directly) also matches "
                            "values that merely equal it -- "
                            "1 == True and 0 == False pass "
                            "here -- so the test can pass "
                            "for the wrong type. Use 'is' "
                            "for True/False/None"
                            % (val, val))
                        break
                if isinstance(left, ast.Call) and \
                        isinstance(right, ast.Call) and \
                        _short_name(left) == "approx" and \
                        _short_name(right) == "approx":
                    self.add(
                        node, "PT022",
                        "both sides are pytest.approx, so "
                        "neither side is the expected value "
                        "and the comparison checks the two "
                        "approximations against each other "
                        "with compounded tolerance. Put "
                        "approx on the expected side only: "
                        "assert actual == approx(expected)")

    def _check_raises(self, call, with_node):
        if call.args:
            exc = call.args[0]
            name = _short_name(exc)
            if name in ("Exception", "BaseException"):
                self.add(
                    call, "PT008",
                    "pytest.raises(%s) passes for almost "
                    "any failure, including a typo, a "
                    "TypeError from a wrong argument, or "
                    "an unrelated bug in setup -- the test "
                    "stays green while the specific error "
                    "you meant to pin down changes or "
                    "disappears. Raise-check the specific "
                    "exception type" % name)
        kw = _kwargs(call)
        match = kw.get("match")
        if match is not None:
            ok, val = _literal(match)
            if ok and isinstance(val, str):
                if val == "":
                    self.add(
                        match, "PT007",
                        "match=\"\" matches every message, "
                        "so it checks nothing; drop it or "
                        "write the text you actually expect")
                elif any(ch in val for ch in "().[]*+?{}|\\^$"):
                    self.add(
                        match, "PT007",
                        "match=%r is a regular expression "
                        "searched in the exception message, "
                        "not a literal string: characters "
                        "like . ( ) [ ] * + ? are regex "
                        "syntax, so this can match messages "
                        "you did not mean or fail to match "
                        "the literal text. Escape it with "
                        "re.escape(...) if the message text "
                        "is literal" % val)
            elif not ok:
                pass
            else:
                self.add(
                    match, "PT007",
                    "match= should be a string pattern; "
                    "pytest passes it to re.search, so a "
                    "non-string here raises TypeError "
                    "inside the raises block and masks the "
                    "real failure")
        if with_node is None:
            return
        body = [stmt for stmt in with_node.body
                if not (isinstance(stmt, ast.Expr) and
                        isinstance(stmt.value, ast.Constant)
                        and isinstance(stmt.value.value, str))]
        if not body or all(isinstance(stmt, ast.Pass)
                           for stmt in body):
            self.add(
                with_node, "PT005",
                "the pytest.raises block is empty, so "
                "nothing raises and the test fails with "
                "DID NOT RAISE -- or, if someone later "
                "marks it xfail to make it pass, it "
                "checks nothing forever. Put the call "
                "that should raise inside the block")
        elif len(body) > 1:
            self.add(
                with_node, "PT006",
                "the pytest.raises block has %d "
                "statements; the block passes if any of "
                "them raises the expected exception, "
                "including a setup line, and statements "
                "after the raising line never run, so "
                "assertions placed after it are dead. "
                "Keep only the one call under test in "
                "the block and move setup before it and "
                "assertions after it" % len(body))

    def _check_warns(self, call, with_node):
        if not call.args:
            self.add(
                call, "PT042",
                "pytest.warns() with no warning class "
                "raises TypeError instead of checking "
                "anything. Pass the warning category: "
                "pytest.warns(UserWarning)")
            return
        if _is_none(call.args[0]):
            self.add(
                call, "PT042",
                "pytest.warns(None) was the old way to "
                "assert that no warning is emitted; it "
                "is deprecated and removed in current "
                "pytest, where it raises instead of "
                "checking. Use warnings.catch_warnings "
                "with simplefilter(\"error\"), or the "
                "recwarn fixture and assert it is empty")
        kw = _kwargs(call)
        match = kw.get("match")
        if match is not None:
            ok, val = _literal(match)
            if ok and isinstance(val, str) and \
                    any(ch in val for ch in "().[]*+?{}|\\^$"):
                self.add(
                    match, "PT042",
                    "match=%r in pytest.warns is a regular "
                    "expression searched in the warning "
                    "message, not literal text; escape it "
                    "with re.escape(...) if the message "
                    "is literal" % val)

    def _check_approx(self, call):
        if not call.args:
            self.add(
                call, "PT020",
                "pytest.approx() with no expected value "
                "raises TypeError; approx needs the "
                "number you expect: assert actual == "
                "approx(expected)")
            return
        expected = call.args[0]
        ok, val = _literal(expected)
        if ok and isinstance(val, (str, bytes)) or _is_none(expected):
            self.add(
                call, "PT021",
                "pytest.approx is given a non-numeric "
                "expected value; approx only does "
                "tolerance comparison for numbers (and "
                "sequences/mappings of numbers), so this "
                "either raises or compares in a way "
                "nobody intended. Assert equality "
                "directly for strings and None")
        if ok and isinstance(val, (int, float)) and val == 0:
            kw = _kwargs(call)
            if "abs" not in kw:
                self.add(
                    call, "PT020",
                    "pytest.approx(0) with the default "
                    "relative tolerance is a trap: rel "
                    "tolerance around zero is effectively "
                    "no tolerance beyond the tiny default "
                    "abs=1e-12, so a result of 1e-9 fails "
                    "even though it is 'approximately "
                    "zero' in every practical sense. Pass "
                    "an explicit abs= that matches your "
                    "scale")
        kw = _kwargs(call)
        for key in ("rel", "abs"):
            if key in kw:
                ok, val = _literal(kw[key])
                if ok and isinstance(val, (int, float)) \
                        and val < 0:
                    self.add(
                        kw[key], "PT020",
                        "approx %s=%r is negative; pytest "
                        "raises ValueError for a negative "
                        "tolerance, so this test errors "
                        "instead of checking anything"
                        % (key, val))
                if key == "rel" and ok and \
                        isinstance(val, (int, float)) \
                        and val >= 1:
                    self.add(
                        kw[key], "PT020",
                        "approx rel=%r means a tolerance "
                        "of %d%% or more, so almost any "
                        "positive result passes; if that "
                        "is really the tolerance you want, "
                        "the assertion is close to "
                        "meaningless and a range check "
                        "would say so more honestly"
                        % (val, int(val * 100)))

    def _check_patch(self, call, dotted):
        if dotted.endswith("patch.object") or \
                dotted.endswith("patch.dict"):
            return
        if not call.args:
            self.add(
                call, "PT019",
                "patch() with no target raises TypeError; "
                "patch needs the dotted path of the "
                "attribute to replace, as a string: "
                "patch(\"module.attribute\")")
            return
        target = call.args[0]
        ok, val = _literal(target)
        if ok and isinstance(val, str):
            if "." not in val:
                self.add(
                    target, "PT019",
                    "patch(%r) names a module but no "
                    "attribute on it; patch replaces an "
                    "attribute, so the target has to be "
                    "a dotted path like \"module.name\", "
                    "and it has to be where the name is "
                    "looked up (the module under test), "
                    "not where it was defined. As "
                    "written this raises or patches "
                    "nothing useful" % val)
        elif not ok and not isinstance(
                target, (ast.Name, ast.Attribute)):
            self.add(
                target, "PT019",
                "the patch target is not a string; "
                "unittest.mock.patch takes a dotted "
                "path string for patch() and an object "
                "plus attribute name for patch.object(). "
                "Passing a computed value here usually "
                "means patch.object was the one meant")


def scan_text(text, filename="<stdin>"):
    """Scan Python source *text* and return a list of Finding.

    A file that does not parse yields one ``PT001`` finding
    rather than an exception or a silent skip.
    """
    return _Scanner(text, filename).run()


def scan_file(path):
    """Read and scan one file. Raises OSError if unreadable."""
    with open(path, "rb") as fh:
        raw = fh.read()
    return scan_text(raw.decode("utf-8", errors="replace"),
                     filename=path)


def _collect_paths(paths):
    """Expand directories to their *.py files, recursively."""
    files = []
    errors = []
    for path in paths:
        if path == "-":
            files.append(path)
        elif os.path.isdir(path):
            found = []
            for root, dirs, names in os.walk(path):
                dirs[:] = sorted(d for d in dirs
                                 if d not in SKIP_DIRS)
                for name in sorted(names):
                    if name.endswith(".py"):
                        found.append(os.path.join(root, name))
            if not found:
                errors.append("pytest-traps: no *.py files "
                              "under %s" % path)
            files.extend(found)
        elif os.path.isfile(path):
            files.append(path)
        else:
            errors.append(
                "pytest-traps: %s: no such file or directory"
                % path)
    return files, errors


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="pytest-traps",
        description="Scan Python tests for pytest mistakes "
                    "that pass silently: mock assertions "
                    "accessed but never called, assert on a "
                    "tuple, tests that return instead of "
                    "asserting, test classes pytest skips, "
                    "async tests with no mark, fixtures "
                    "that return resources instead of "
                    "yielding them, raises blocks that "
                    "cover the setup too, parametrize "
                    "names that do not match the function, "
                    "and more. Exit code: 0 clean (info "
                    "findings don't count), 1 warning or "
                    "error findings, 2 usage problems or "
                    "unreadable files.")
    parser.add_argument("paths", nargs="*", metavar="PATH",
                        help="Python files to scan; a directory "
                             "is scanned recursively for *.py, "
                             "and - reads standard input")
    parser.add_argument("--json", action="store_true",
                        help="machine-readable JSON output")
    parser.add_argument("--format", choices=("text", "json"),
                        default=None, help="output format")
    parser.add_argument("--min-severity",
                        choices=("error", "warning", "info"),
                        default="info",
                        help="only report findings at or "
                             "above this severity")
    parser.add_argument("--list-rules", action="store_true",
                        help="list the rule codes and exit")
    parser.add_argument("--version", action="version",
                        version="pytest-traps " + __version__)
    args = parser.parse_args(argv)
    if args.list_rules:
        for code in sorted(RULES):
            print("%s %-36s %s" % (code, RULES[code],
                                   SEVERITIES[code]))
        return 0
    if not args.paths:
        parser.error("give at least one Python file, directory, "
                     "or - for stdin")
    as_json = args.json or args.format == "json"

    files, errors = _collect_paths(args.paths)
    for message in errors:
        print(message, file=sys.stderr)
    unreadable = bool(errors)

    all_findings = []
    scanned = 0
    for path in files:
        try:
            if path == "-":
                found = scan_text(sys.stdin.read(),
                                  filename="<stdin>")
            else:
                found = scan_file(path)
        except OSError as exc:
            print("pytest-traps: %s: %s"
                  % (path, exc.strerror or exc), file=sys.stderr)
            unreadable = True
            continue
        scanned += 1
        all_findings.extend(found)

    threshold = SEVERITY_RANK[args.min_severity]
    all_findings = [f for f in all_findings
                    if SEVERITY_RANK[f.severity] <= threshold]

    counts = {"error": 0, "warning": 0, "info": 0}
    for finding in all_findings:
        counts[finding.severity] += 1

    if as_json:
        print(json.dumps({
            "files": scanned,
            "findings": [f.as_dict() for f in all_findings],
            "summary": counts,
        }, indent=2, ensure_ascii=True))
    else:
        for finding in all_findings:
            print(finding)
        print("pytest-traps: %d file(s), %d error(s), %d "
              "warning(s), %d info"
              % (scanned, counts["error"], counts["warning"],
                 counts["info"]))

    if unreadable:
        return 2
    if counts["error"] or counts["warning"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
