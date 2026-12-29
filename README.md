# pytest-traps

The worst test bug is not a red build. It is a green one that
checked nothing. Somebody wrote `mock.assert_called_once`
without the parentheses, and that line has passed every day
since, whether or not the mock was ever called, because an
attribute access is not an assertion. Somebody else wrote
`assert (total > 0, "total should be positive")`, porting the
unittest habit over, and asserted a two-tuple, which is always
truthy. A test returned `result == 90` instead of asserting
it, and pytest politely ignored the return value. A whole
`Test` class defined an `__init__` to set up its gateway, and
pytest skipped the class at collection, warning once in a log
nobody reads. An `async def test_charge` with no asyncio mark
never had its body awaited. None of these show up as failures.
They show up months later, when the code they were supposed
to protect breaks in production and somebody asks why the
tests did not catch it. The tests were never really there.

The quieter versions are everywhere once you look. A fixture
returns `open("invoices.csv")` instead of yielding it, so
nothing ever closes the file. A session-scoped fixture depends
on `tmp_path`, which is function-scoped, and every test using
it errors at setup with a `ScopeMismatch` that reads like a
pytest internals problem. A `pytest.raises` block wraps the
setup line along with the call under test, so it passes when
the setup raises, and the assertion after the raising line
never runs at all. `parametrize` gets a list as a case value,
and one test mutates it for the next run. An `xfail` without
`strict=True` stays green after the bug is fixed, hiding the
fix. A mark is spelled `skp`, pytest registers it without
complaint, and the test that was supposed to be skipped runs
against a half-migrated database. `pytest.approx(0)` fails a
result of 1e-9 that is zero for every practical purpose.
`capsys.readouterr()` gets called twice, and the second call
checks an empty string. Two tests share a name, and the first
one has not run since the day the second was pasted in.

pytest-traps parses Python source with the standard library
`ast` module and flags the shapes that produce those bugs,
explaining in plain English what pytest actually does with
the code and what to write instead: call the mock assertion,
assert the value rather than a tuple of it, yield the
resource from the fixture so teardown runs, keep the
`raises` block to the one line under test, spell the mark
the way it was registered. Point it at files, a directory,
or stdin. Standard-library Python 3.9+, no dependencies, and
it never imports or executes the code it scans, which
matters here more than usual: importing a test module runs
its module-level code and its fixtures' decorators, which is
sometimes the very setup the test was supposed to isolate.

It is a focused trap-finder, not a type checker, a linter,
or a substitute for reading the pytest documentation. It
does not read `conftest.py` in another directory, resolve
plugins, or know your project's configuration. It knows
names and literal shapes: a decorator called `fixture` or
`parametrize`, a call called `pytest.raises`, a function
named `test_...`, fixtures defined in the same file with the
scopes written on them. The alternative, resolving the whole
environment, would mean importing the code being scanned. A
yielding fixture with cleanup after the yield, a `raises`
block with one statement and a specific exception, an
`xfail(strict=True)`, a custom mark with a name that is not
one letter away from `skip`, and a `parametrize` over tuples
are all left alone, because all of those are fine.

It's not on PyPI. Install it from GitHub:

```bash
pip install git+https://github.com/Doooo4love/pytest-traps
pytest-traps tests/
```

Or clone it and run from the checkout:

```bash
git clone https://github.com/Doooo4love/pytest-traps
cd pytest-traps
python3 -m pytest_traps tests/
```

## What it looks like

```console
$ pytest-traps examples/test_billing.py
examples/test_billing.py:80:4: error PT023 mock-assert-not-called: assert_called_once is accessed but never called -- there are no parentheses, so this line is a no-op that passes whether or not the mock was called. This is the classic green test that checks nothing. Call it: assert_called_once(...)
examples/test_billing.py:85:4: error PT003 assert-tuple: this asserts a tuple, and a non-empty tuple is always truthy, so the assertion passes whatever the first element is. This usually comes from writing assert (value, "message") in the unittest style; pytest wants assert value, "message" without the parentheses making it a tuple
examples/test_billing.py:115:0: warning PT018 async-test-no-mark: test_async_charge is async but has no asyncio or anyio mark; plain pytest does not await test coroutines, so the body never runs (at best you get a warning about a coroutine never awaited, at worst a green test that checked nothing). Add the mark your project uses, or make it a plain def. Ignore this if your config sets asyncio_mode = auto
pytest-traps: 1 file(s), 12 error(s), 26 warning(s), 7 info
```

The example file is deliberately trap-laden and triggers
every rule except the syntax-error one. Real output is one
finding per line, `file:line:col: severity CODE slug:
explanation`, sorted by position, with a summary line at the
end.

## Usage

```bash
pytest-traps tests/                  # a directory, recursively
pytest-traps tests/test_billing.py   # one file
pytest-traps - < test_billing.py     # stdin
pytest-traps --format json tests/    # machine-readable
pytest-traps --min-severity warning tests/
pytest-traps --list-rules
```

Exit code is 0 when there are no findings above info level,
1 when there is at least one warning or error, and 2 for
usage problems or unreadable files, so it drops into CI as
a plain step:

```yaml
- run: pytest-traps tests/
```

There is also a small library surface if you would rather
call it from Python:

```python
from pytest_traps import scan_text, scan_file

for finding in scan_file("tests/test_billing.py"):
    print(finding.code, finding.line, finding.message)
```

## Rules

Severity is a judgment call about how silently the trap
bites. Errors are code that does not run, does not check
what it claims, or fails at collection. Warnings are code
that runs and passes for the wrong reason, or will. Info
findings are the ones with a legitimate use that is worth a
second look; they never affect the exit code.

| Code | Rule | Severity | What it catches |
| --- | --- | --- | --- |
| PT001 | `syntax-error` | error | file does not parse, so pytest collects nothing from it |
| PT002 | `test-returns-value` | warning | test returns a value instead of asserting it |
| PT003 | `assert-tuple` | error | `assert (value, "msg")` asserts an always-truthy tuple |
| PT004 | `assert-equality-bool-none` | info | `== True` / `== False` / `== None` instead of `is` |
| PT005 | `raises-empty-block` | error | empty `pytest.raises` block, nothing can raise |
| PT006 | `raises-multiple-statements` | warning | `pytest.raises` block covers setup or dead assertions |
| PT007 | `raises-match-regex` | warning | `match=` regex pitfalls: literal text, empty pattern, non-string |
| PT008 | `raises-too-broad` | warning | `pytest.raises(Exception)` passes for almost any failure |
| PT009 | `fixture-multiple-yields` | error | fixture yields more than once |
| PT010 | `fixture-yield-no-teardown` | info | fixture yields with no teardown after the yield |
| PT011 | `fixture-returns-resource` | warning | fixture returns a resource (`open()`, `connect()`, ...) nobody closes |
| PT012 | `fixture-scope-mismatch` | error | fixture depends on a narrower-scoped fixture (ScopeMismatch) |
| PT013 | `parametrize-mutable-value` | info | mutable literal as a parametrize case value, shared across runs |
| PT014 | `parametrize-argname-mismatch` | error | parametrize name with no matching test parameter |
| PT015 | `parametrize-duplicate-ids` | warning | duplicate parametrize case or duplicate explicit id |
| PT016 | `test-class-has-init` | warning | `Test` class defines `__init__`, pytest skips the class |
| PT017 | `test-not-collected` | warning | assert-bearing `check_...`/`verify_...` function pytest never collects |
| PT018 | `async-test-no-mark` | warning | async test with no asyncio/anyio mark, body never awaited |
| PT019 | `patch-target-shape` | warning | `patch()` target with no attribute, or no target at all |
| PT020 | `approx-misuse` | warning | approx misuse: `approx(0)` without `abs=`, negative or huge tolerance, no value |
| PT021 | `approx-non-numeric` | warning | approx given a string or None |
| PT022 | `approx-compared-to-approx` | warning | approx on both sides of the comparison |
| PT023 | `mock-assert-not-called` | error | `mock.assert_called_once` accessed but never called |
| PT024 | `xfail-without-strict` | info | `xfail` without `strict=True`, a fixed bug stays green |
| PT025 | `skipif-constant-condition` | warning | `skipif` with a constant True/False condition |
| PT026 | `mark-name-typo` | warning | mark name one typo away from a core pytest mark |
| PT027 | `fixture-shadows-builtin` | warning | fixture shadows a pytest built-in, or duplicates another fixture |
| PT028 | `tmpdir-legacy` | info | legacy `tmpdir` / `tmpdir_factory` instead of `tmp_path` |
| PT029 | `capsys-readouterr-twice` | warning | `capsys.readouterr()` called twice, second call sees drained output |
| PT030 | `monkeypatch-undo-confusion` | warning | `monkeypatch.undo()` mid-test, or `setattr` with a dotless string |
| PT031 | `parametrize-values-not-tuples` | error | parametrize declares several names but values are not tuples |
| PT032 | `parametrize-ids-length-mismatch` | error | `ids=` length does not match the number of cases |
| PT033 | `autouse-fixture-returns-value` | info | autouse fixture returns a value no test can request |
| PT034 | `setup-teardown-name-typo` | warning | `setupmethod`-style near miss of the xunit hook names |
| PT035 | `assert-constant` | warning | `assert True` / `assert False` placeholder |
| PT036 | `empty-test` | warning | empty test body (`pass`, `...`, docstring only) |
| PT037 | `test-no-assert` | warning | test with no assert, raises, warns, or mock assertion |
| PT038 | `parametrize-generator-values` | info | parametrize values are a generator expression |
| PT039 | `fixture-params-mutable` | warning | mutable value in fixture `params=`, shared by every test |
| PT040 | `usefixtures-unknown-name` | error | `usefixtures` names a fixture not defined here or built in |
| PT041 | `indirect-parametrize-unknown` | error | `indirect=` names something that was never parametrized |
| PT042 | `warns-misuse` | error | `pytest.warns(None)`, `warns()` with no class, regex `match=` |
| PT043 | `addfinalizer-after-yield` | error | `request.addfinalizer` called after the yield |
| PT044 | `duplicate-test-name` | warning | two tests with the same name, the first never runs |

## What it deliberately does not flag

- Custom marks. Only names one small typo away from a core
  pytest mark (`skip`, `xfail`, `parametrize`, `usefixtures`,
  `filterwarnings`, `asyncio`, `anyio`) are flagged. A mark
  called `slow` or `nightly_regression` is your business.
- Fixtures named after plugin fixtures. Defining `db` or
  `client` yourself is normal; only shadowing pytest's own
  fixtures (`tmp_path`, `capsys`, `monkeypatch`, and friends)
  is flagged.
- Smoke tests that assert through a helper. A test whose body
  calls something with `assert` in its name counts as
  checking something, because in most suites it does.
- `pytest.raises` around a single statement, however long,
  and `match=` patterns passed as variables or built with
  `re.escape`, since the intent there is already explicit.
- Async tests that take an `anyio_backend` parameter, which
  is how anyio tests are usually wired.
- Anything it would have to import your code to know: fixture
  scopes from a `conftest.py` it was not pointed at, marks
  registered in `pytest.ini`, whether `asyncio_mode = auto`
  is set, or whether a helper named `check_total` is really
  a test in a file that is not a test file.

## Limits, honestly

Detection is name- and shape-based, and that cuts both ways.
A fixture defined in `conftest.py` is invisible unless you
scan that file too, so a scope mismatch against it will not
be caught, and `usefixtures("clean_database")` will be
flagged as unknown even if the fixture lives one directory
up; the message says as much, and scanning the whole
`tests/` tree at once avoids most of it. If your project
sets `asyncio_mode = auto` or `xfail_strict = true` in
config, PT018 and PT024 will nag about code that is already
correct; `--min-severity warning` silences the xfail one.
A `parametrize` value that is a shared list is only a bug if
a test mutates it, which the scanner cannot see, so that one
is info. A test with no assert might be a deliberate smoke
test; the warning is there so the decision is a decision,
not an accident. And none of this replaces running the
suite: pytest-traps finds tests that cannot fail, it does
not tell you whether the ones that can fail are checking
the right thing.

## Development

```bash
python3 -m unittest discover -s tests -v
python3 -m pytest_traps examples/test_billing.py
```

Standard library only, Python 3.9+. The scanner is one file,
`pytest_traps/cli.py`, on purpose: the whole tool is meant
to be readable in one sitting, rules included.

## License

MIT.
