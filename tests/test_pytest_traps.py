import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pytest_traps import RULES, main, scan_file, scan_text  # noqa: E402


def codes(source, filename="test_sample.py"):
    return [f.code for f in scan_text(source, filename=filename)]


def run_cli(argv, stdin_text=None):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        if stdin_text is None:
            rc = main(argv)
        else:
            with mock.patch.object(sys, "stdin",
                                   io.StringIO(stdin_text)):
                rc = main(argv)
    return rc, out.getvalue(), err.getvalue()




class SyntaxErrorRule(unittest.TestCase):
    def test_unparseable(self):
        src = 'def broken(:\n'
        found = codes(src)
        self.assertIn('PT001', found)

    def test_parseable_clean(self):
        src = 'x = 1\n'
        found = codes(src)
        self.assertNotIn('PT001', found)

    def test_empty_file(self):
        src = ''
        found = codes(src)
        self.assertNotIn('PT001', found)



class TestReturnsValue(unittest.TestCase):
    def test_return_comparison(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    return f() == 1\n'
        found = codes(src)
        self.assertIn('PT002', found)

    def test_return_value(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    return f()\n'
        found = codes(src)
        self.assertIn('PT002', found)

    def test_bare_return_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f()\n    return\n'
        found = codes(src)
        self.assertNotIn('PT002', found)

    def test_return_none_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f()\n    return None\n'
        found = codes(src)
        self.assertNotIn('PT002', found)

    def test_helper_return_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef helper():\n    return f()\n'
        found = codes(src)
        self.assertNotIn('PT002', found)

    def test_method_return(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\nclass TestA:\n    def test_a(self):\n        return f()\n'
        found = codes(src)
        self.assertIn('PT002', found)



class AssertTuple(unittest.TestCase):
    def test_tuple_with_message(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert (f(), 'msg')\n"
        found = codes(src)
        self.assertIn('PT003', found)

    def test_one_tuple(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert (f(),)\n'
        found = codes(src)
        self.assertIn('PT003', found)

    def test_parenthesized_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert (f() == 1)\n'
        found = codes(src)
        self.assertNotIn('PT003', found)

    def test_assert_with_message_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f(), 'msg'\n"
        found = codes(src)
        self.assertNotIn('PT003', found)

    def test_tuple_equality_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == (1, 2)\n'
        found = codes(src)
        self.assertNotIn('PT003', found)



class AssertEqualityBoolNone(unittest.TestCase):
    def test_eq_true(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == True\n'
        found = codes(src)
        self.assertIn('PT004', found)

    def test_eq_false(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == False\n'
        found = codes(src)
        self.assertIn('PT004', found)

    def test_eq_none(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == None\n'
        found = codes(src)
        self.assertIn('PT004', found)

    def test_neq_none(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() != None\n'
        found = codes(src)
        self.assertIn('PT004', found)

    def test_is_none_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() is None\n'
        found = codes(src)
        self.assertNotIn('PT004', found)

    def test_eq_number_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == 1\n'
        found = codes(src)
        self.assertNotIn('PT004', found)



class RaisesEmptyBlock(unittest.TestCase):
    def test_pass_only(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises(ValueError):\n        pass\n'
        found = codes(src)
        self.assertIn('PT005', found)

    def test_real_call_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises(ValueError):\n        f()\n'
        found = codes(src)
        self.assertNotIn('PT005', found)

    def test_docstring_only(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises(ValueError):\n        'todo'\n"
        found = codes(src)
        self.assertIn('PT005', found)



class RaisesMultipleStatements(unittest.TestCase):
    def test_two_statements(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises(ValueError):\n        setup()\n        f()\n'
        found = codes(src)
        self.assertIn('PT006', found)

    def test_one_statement_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    setup()\n    with pytest.raises(ValueError):\n        f()\n'
        found = codes(src)
        self.assertNotIn('PT006', found)

    def test_assert_after_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises(ValueError) as e:\n        f()\n    assert 'x' in str(e.value)\n"
        found = codes(src)
        self.assertNotIn('PT006', found)



class RaisesMatchRegex(unittest.TestCase):
    def test_parens_in_match(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises(ValueError, match='amount (cents)'):\n        f()\n"
        found = codes(src)
        self.assertIn('PT007', found)

    def test_dot_in_match(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises(ValueError, match='bad value.'):\n        f()\n"
        found = codes(src)
        self.assertIn('PT007', found)

    def test_empty_match(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises(ValueError, match=''):\n        f()\n"
        found = codes(src)
        self.assertIn('PT007', found)

    def test_plain_match_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises(ValueError, match='bad amount'):\n        f()\n"
        found = codes(src)
        self.assertNotIn('PT007', found)

    def test_escaped_match_variable_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\nimport re\ndef test_a():\n    with pytest.raises(ValueError, match=re.escape('a.b')):\n        f()\n"
        found = codes(src)
        self.assertNotIn('PT007', found)

    def test_non_string_match(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises(ValueError, match=42):\n        f()\n'
        found = codes(src)
        self.assertIn('PT007', found)



class RaisesTooBroad(unittest.TestCase):
    def test_exception(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises(Exception):\n        f()\n'
        found = codes(src)
        self.assertIn('PT008', found)

    def test_base_exception(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises(BaseException):\n        f()\n'
        found = codes(src)
        self.assertIn('PT008', found)

    def test_specific_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises(ValueError):\n        f()\n'
        found = codes(src)
        self.assertNotIn('PT008', found)

    def test_tuple_of_specific_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises((ValueError, TypeError)):\n        f()\n'
        found = codes(src)
        self.assertNotIn('PT008', found)



class FixtureMultipleYields(unittest.TestCase):
    def test_two_yields(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef a():\n    yield 1\n    yield 2\n'
        found = codes(src)
        self.assertIn('PT009', found)

    def test_one_yield_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef a():\n    yield 1\n    cleanup()\n'
        found = codes(src)
        self.assertNotIn('PT009', found)

    def test_return_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef a():\n    return 1\n'
        found = codes(src)
        self.assertNotIn('PT009', found)



class FixtureYieldNoTeardown(unittest.TestCase):
    def test_yield_last(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef a():\n    yield 1\n'
        found = codes(src)
        self.assertIn('PT010', found)

    def test_yield_then_cleanup_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef a():\n    yield 1\n    cleanup()\n'
        found = codes(src)
        self.assertNotIn('PT010', found)

    def test_plain_return_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef a():\n    return 1\n'
        found = codes(src)
        self.assertNotIn('PT010', found)



class FixtureReturnsResource(unittest.TestCase):
    def test_returns_open(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef a():\n    return open('x')\n"
        found = codes(src)
        self.assertIn('PT011', found)

    def test_returns_connect(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef a():\n    return connect()\n'
        found = codes(src)
        self.assertIn('PT011', found)

    def test_yields_open_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef a():\n    fh = open('x')\n    yield fh\n    fh.close()\n"
        found = codes(src)
        self.assertNotIn('PT011', found)

    def test_returns_plain_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef a():\n    return make_widget()\n'
        found = codes(src)
        self.assertNotIn('PT011', found)



class FixtureScopeMismatch(unittest.TestCase):
    def test_session_uses_function_fixture(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef inner():\n    return 1\n@pytest.fixture(scope='session')\ndef outer(inner):\n    return inner\n"
        found = codes(src)
        self.assertIn('PT012', found)

    def test_session_uses_tmp_path(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture(scope='session')\ndef outer(tmp_path):\n    yield tmp_path\n    cleanup()\n"
        found = codes(src)
        self.assertIn('PT012', found)

    def test_function_uses_session_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture(scope='session')\ndef inner():\n    return 1\n@pytest.fixture\ndef outer(inner):\n    return inner\n"
        found = codes(src)
        self.assertNotIn('PT012', found)

    def test_same_scope_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture(scope='module')\ndef inner():\n    return 1\n@pytest.fixture(scope='module')\ndef outer(inner):\n    return inner\n"
        found = codes(src)
        self.assertNotIn('PT012', found)

    def test_session_uses_factory_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture(scope='session')\ndef outer(tmp_path_factory):\n    return tmp_path_factory.mktemp('x')\n"
        found = codes(src)
        self.assertNotIn('PT012', found)

    def test_defined_later_still_caught(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture(scope='session')\ndef outer(inner):\n    return inner\n@pytest.fixture\ndef inner():\n    return 1\n"
        found = codes(src)
        self.assertIn('PT012', found)



class ParametrizeMutableValue(unittest.TestCase):
    def test_list_value(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('items', [[1], [2]])\ndef test_a(items):\n    assert items\n"
        found = codes(src)
        self.assertIn('PT013', found)

    def test_dict_in_tuple(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a,b', [({'x': 1}, 2)])\ndef test_a(a, b):\n    assert a\n"
        found = codes(src)
        self.assertIn('PT013', found)

    def test_tuple_value_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('items', [(1,), (2,)])\ndef test_a(items):\n    assert items\n"
        found = codes(src)
        self.assertNotIn('PT013', found)

    def test_scalar_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a', [1, 2])\ndef test_a(a):\n    assert a\n"
        found = codes(src)
        self.assertNotIn('PT013', found)



class ParametrizeArgnameMismatch(unittest.TestCase):
    def test_typo_name(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('amount,expected', [(1, 2)])\ndef test_a(amount, expectd):\n    assert amount\n"
        found = codes(src)
        self.assertIn('PT014', found)

    def test_matching_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('amount,expected', [(1, 2)])\ndef test_a(amount, expected):\n    assert amount == expected\n"
        found = codes(src)
        self.assertNotIn('PT014', found)

    def test_list_of_names_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize(['a', 'b'], [(1, 2)])\ndef test_a(a, b):\n    assert a\n"
        found = codes(src)
        self.assertNotIn('PT014', found)

    def test_kwargs_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a', [1])\ndef test_a(**kw):\n    assert kw\n"
        found = codes(src)
        self.assertNotIn('PT014', found)



class ParametrizeDuplicateIds(unittest.TestCase):
    def test_duplicate_case(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a', [1, 1])\ndef test_a(a):\n    assert a\n"
        found = codes(src)
        self.assertIn('PT015', found)

    def test_duplicate_id(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a', [1, 2], ids=['x', 'x'])\ndef test_a(a):\n    assert a\n"
        found = codes(src)
        self.assertIn('PT015', found)

    def test_distinct_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a', [1, 2], ids=['x', 'y'])\ndef test_a(a):\n    assert a\n"
        found = codes(src)
        self.assertNotIn('PT015', found)



class TestClassHasInit(unittest.TestCase):
    def test_init_in_test_class(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\nclass TestA:\n    def __init__(self):\n        self.x = 1\n    def test_a(self):\n        assert self.x\n'
        found = codes(src)
        self.assertIn('PT016', found)

    def test_no_init_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\nclass TestA:\n    def test_a(self):\n        assert f()\n'
        found = codes(src)
        self.assertNotIn('PT016', found)

    def test_init_in_plain_class_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\nclass Helper:\n    def __init__(self):\n        self.x = 1\n'
        found = codes(src)
        self.assertNotIn('PT016', found)



class TestNotCollected(unittest.TestCase):
    def test_check_prefix(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef check_total():\n    assert f() == 1\n'
        found = codes(src)
        self.assertIn('PT017', found)

    def test_verify_prefix(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef verify_total():\n    assert f() == 1\n'
        found = codes(src)
        self.assertIn('PT017', found)

    def test_helper_without_assert_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef check_total():\n    return f()\n'
        found = codes(src)
        self.assertNotIn('PT017', found)

    def test_private_helper_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef _check_total():\n    assert f() == 1\n'
        found = codes(src)
        self.assertNotIn('PT017', found)

    def test_non_test_file_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef check_total():\n    assert f() == 1\n'
        found = codes(src, filename='helpers.py')
        self.assertNotIn('PT017', found)

    def test_real_test_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_total():\n    assert f() == 1\n'
        found = codes(src)
        self.assertNotIn('PT017', found)



class AsyncTestNoMark(unittest.TestCase):
    def test_async_no_mark(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\nasync def test_a():\n    assert await f()\n'
        found = codes(src)
        self.assertIn('PT018', found)

    def test_asyncio_mark_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.asyncio\nasync def test_a():\n    assert await f()\n'
        found = codes(src)
        self.assertNotIn('PT018', found)

    def test_anyio_mark_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.anyio\nasync def test_a():\n    assert await f()\n'
        found = codes(src)
        self.assertNotIn('PT018', found)

    def test_anyio_backend_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\nasync def test_a(anyio_backend):\n    assert await f()\n'
        found = codes(src)
        self.assertNotIn('PT018', found)

    def test_sync_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f()\n'
        found = codes(src)
        self.assertNotIn('PT018', found)



class PatchTargetShape(unittest.TestCase):
    def test_module_only(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with patch('billing'):\n        assert f()\n"
        found = codes(src)
        self.assertIn('PT019', found)

    def test_dotted_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with patch('billing.charge'):\n        assert f()\n"
        found = codes(src)
        self.assertNotIn('PT019', found)

    def test_no_target(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with patch():\n        assert f()\n'
        found = codes(src)
        self.assertIn('PT019', found)

    def test_patch_object_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with patch.object(mod, 'charge'):\n        assert f()\n"
        found = codes(src)
        self.assertNotIn('PT019', found)



class ApproxMisuse(unittest.TestCase):
    def test_approx_zero(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == pytest.approx(0)\n'
        found = codes(src)
        self.assertIn('PT020', found)

    def test_approx_zero_with_abs_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == pytest.approx(0, abs=1e-9)\n'
        found = codes(src)
        self.assertNotIn('PT020', found)

    def test_negative_rel(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == pytest.approx(1, rel=-0.1)\n'
        found = codes(src)
        self.assertIn('PT020', found)

    def test_negative_abs(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == pytest.approx(1, abs=-1)\n'
        found = codes(src)
        self.assertIn('PT020', found)

    def test_huge_rel(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == pytest.approx(1, rel=2)\n'
        found = codes(src)
        self.assertIn('PT020', found)

    def test_no_args(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == pytest.approx()\n'
        found = codes(src)
        self.assertIn('PT020', found)

    def test_normal_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == pytest.approx(1.5, rel=1e-6)\n'
        found = codes(src)
        self.assertNotIn('PT020', found)



class ApproxNonNumeric(unittest.TestCase):
    def test_approx_string(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == pytest.approx('USD')\n"
        found = codes(src)
        self.assertIn('PT021', found)

    def test_approx_none(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == pytest.approx(None)\n'
        found = codes(src)
        self.assertIn('PT021', found)

    def test_approx_number_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == pytest.approx(1.5)\n'
        found = codes(src)
        self.assertNotIn('PT021', found)

    def test_approx_variable_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == pytest.approx(expected)\n'
        found = codes(src)
        self.assertNotIn('PT021', found)



class ApproxComparedToApprox(unittest.TestCase):
    def test_both_sides(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert pytest.approx(1.0) == pytest.approx(1.1)\n'
        found = codes(src)
        self.assertIn('PT022', found)

    def test_one_side_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == pytest.approx(1.0)\n'
        found = codes(src)
        self.assertNotIn('PT022', found)



class MockAssertNotCalled(unittest.TestCase):
    def test_assert_called_once_bare(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    m = Mock()\n    f(m)\n    m.assert_called_once\n'
        found = codes(src)
        self.assertIn('PT023', found)

    def test_assert_called_bare(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    m.assert_called\n'
        found = codes(src)
        self.assertIn('PT023', found)

    def test_assert_not_called_bare(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    m.assert_not_called\n'
        found = codes(src)
        self.assertIn('PT023', found)

    def test_called_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    m = Mock()\n    f(m)\n    m.assert_called_once()\n'
        found = codes(src)
        self.assertNotIn('PT023', found)

    def test_called_with_args_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    m.assert_called_with(1)\n'
        found = codes(src)
        self.assertNotIn('PT023', found)



class XfailWithoutStrict(unittest.TestCase):
    def test_bare_xfail(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.xfail\ndef test_a():\n    assert f()\n'
        found = codes(src)
        self.assertIn('PT024', found)

    def test_xfail_reason_only(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.xfail(reason='bug')\ndef test_a():\n    assert f()\n"
        found = codes(src)
        self.assertIn('PT024', found)

    def test_strict_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.xfail(strict=True)\ndef test_a():\n    assert f()\n'
        found = codes(src)
        self.assertNotIn('PT024', found)

    def test_skip_not_xfail_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.skip(reason='later')\ndef test_a():\n    assert f()\n"
        found = codes(src)
        self.assertNotIn('PT024', found)



class SkipifConstantCondition(unittest.TestCase):
    def test_skipif_true(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.skipif(True, reason='x')\ndef test_a():\n    assert f()\n"
        found = codes(src)
        self.assertIn('PT025', found)

    def test_skipif_false(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.skipif(False, reason='x')\ndef test_a():\n    assert f()\n"
        found = codes(src)
        self.assertIn('PT025', found)

    def test_skipif_real_condition_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\nimport sys\n@pytest.mark.skipif(sys.platform == 'win32', reason='x')\ndef test_a():\n    assert f()\n"
        found = codes(src)
        self.assertNotIn('PT025', found)



class MarkNameTypo(unittest.TestCase):
    def test_skp(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.skp\ndef test_a():\n    assert f()\n'
        found = codes(src)
        self.assertIn('PT026', found)

    def test_xfial(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.xfial\ndef test_a():\n    assert f()\n'
        found = codes(src)
        self.assertIn('PT026', found)

    def test_parametrise(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrise('a', [1])\ndef test_a(a):\n    assert a\n"
        found = codes(src)
        self.assertIn('PT026', found)

    def test_custom_mark_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.slow\ndef test_a():\n    assert f()\n'
        found = codes(src)
        self.assertNotIn('PT026', found)

    def test_far_off_custom_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.nightly_regression\ndef test_a():\n    assert f()\n'
        found = codes(src)
        self.assertNotIn('PT026', found)

    def test_real_skip_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.skip\ndef test_a():\n    assert f()\n'
        found = codes(src)
        self.assertNotIn('PT026', found)



class FixtureShadowsBuiltin(unittest.TestCase):
    def test_capsys_fixture(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef capsys():\n    return Mock()\n'
        found = codes(src)
        self.assertIn('PT027', found)

    def test_tmp_path_fixture(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef tmp_path():\n    return '/tmp/x'\n"
        found = codes(src)
        self.assertIn('PT027', found)

    def test_duplicate_fixture(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef db():\n    return 1\n@pytest.fixture\ndef db():\n    return 2\n'
        found = codes(src)
        self.assertIn('PT027', found)

    def test_normal_fixture_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef db():\n    return 1\n'
        found = codes(src)
        self.assertNotIn('PT027', found)

    def test_client_fixture_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef client():\n    return make_client()\n'
        found = codes(src)
        self.assertNotIn('PT027', found)



class TmpdirLegacy(unittest.TestCase):
    def test_tmpdir_param(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a(tmpdir):\n    assert tmpdir\n'
        found = codes(src)
        self.assertIn('PT028', found)

    def test_tmpdir_factory_param(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a(tmpdir_factory):\n    assert tmpdir_factory\n'
        found = codes(src)
        self.assertIn('PT028', found)

    def test_tmp_path_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a(tmp_path):\n    assert tmp_path\n'
        found = codes(src)
        self.assertNotIn('PT028', found)



class CapsysReadouterrTwice(unittest.TestCase):
    def test_twice(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a(capsys):\n    print('x')\n    a = capsys.readouterr()\n    b = capsys.readouterr()\n    assert a.out\n"
        found = codes(src)
        self.assertIn('PT029', found)

    def test_once_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a(capsys):\n    print('x')\n    a = capsys.readouterr()\n    assert a.out\n"
        found = codes(src)
        self.assertNotIn('PT029', found)



class MonkeypatchUndoConfusion(unittest.TestCase):
    def test_undo_in_test(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a(monkeypatch):\n    monkeypatch.setattr('mod.X', 1)\n    assert f()\n    monkeypatch.undo()\n"
        found = codes(src)
        self.assertIn('PT030', found)

    def test_bare_string_setattr(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a(monkeypatch):\n    monkeypatch.setattr('X', 1)\n    assert f()\n"
        found = codes(src)
        self.assertIn('PT030', found)

    def test_dotted_setattr_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a(monkeypatch):\n    monkeypatch.setattr('mod.X', 1)\n    assert f()\n"
        found = codes(src)
        self.assertNotIn('PT030', found)

    def test_object_setattr_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a(monkeypatch):\n    monkeypatch.setattr(mod, 'X', 1)\n    assert f()\n"
        found = codes(src)
        self.assertNotIn('PT030', found)



class ParametrizeValuesNotTuples(unittest.TestCase):
    def test_scalars_for_two_names(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a,b', [1, 2])\ndef test_a(a, b):\n    assert a\n"
        found = codes(src)
        self.assertIn('PT031', found)

    def test_tuples_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a,b', [(1, 2), (3, 4)])\ndef test_a(a, b):\n    assert a\n"
        found = codes(src)
        self.assertNotIn('PT031', found)

    def test_pytest_param_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a,b', [pytest.param(1, 2)])\ndef test_a(a, b):\n    assert a\n"
        found = codes(src)
        self.assertNotIn('PT031', found)

    def test_single_name_scalars_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a', [1, 2])\ndef test_a(a):\n    assert a\n"
        found = codes(src)
        self.assertNotIn('PT031', found)



class ParametrizeIdsLengthMismatch(unittest.TestCase):
    def test_too_few_ids(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a', [1, 2], ids=['x'])\ndef test_a(a):\n    assert a\n"
        found = codes(src)
        self.assertIn('PT032', found)

    def test_too_many_ids(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a', [1], ids=['x', 'y'])\ndef test_a(a):\n    assert a\n"
        found = codes(src)
        self.assertIn('PT032', found)

    def test_matching_ids_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a', [1, 2], ids=['x', 'y'])\ndef test_a(a):\n    assert a\n"
        found = codes(src)
        self.assertNotIn('PT032', found)

    def test_callable_ids_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a', [1, 2], ids=lambda v: str(v))\ndef test_a(a):\n    assert a\n"
        found = codes(src)
        self.assertNotIn('PT032', found)



class AutouseFixtureReturnsValue(unittest.TestCase):
    def test_autouse_return(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture(autouse=True)\ndef a():\n    return 'USD'\n"
        found = codes(src)
        self.assertIn('PT033', found)

    def test_autouse_side_effect_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture(autouse=True)\ndef a():\n    setup()\n    yield\n    teardown()\n'
        found = codes(src)
        self.assertNotIn('PT033', found)

    def test_normal_return_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef a():\n    return 'USD'\n"
        found = codes(src)
        self.assertNotIn('PT033', found)



class SetupTeardownNameTypo(unittest.TestCase):
    def test_setupmethod(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\nclass TestA:\n    def setupmethod(self):\n        self.x = 1\n    def test_a(self):\n        assert f()\n'
        found = codes(src)
        self.assertIn('PT034', found)

    def test_teardown_methods(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\nclass TestA:\n    def teardown_methods(self):\n        cleanup()\n    def test_a(self):\n        assert f()\n'
        found = codes(src)
        self.assertIn('PT034', found)

    def test_setup_method_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\nclass TestA:\n    def setup_method(self):\n        self.x = 1\n    def test_a(self):\n        assert self.x\n'
        found = codes(src)
        self.assertNotIn('PT034', found)

    def test_unittest_setup_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\nclass TestA:\n    def setUp(self):\n        self.x = 1\n    def test_a(self):\n        assert self.x\n'
        found = codes(src)
        self.assertNotIn('PT034', found)



class AssertConstant(unittest.TestCase):
    def test_assert_true(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert True\n'
        found = codes(src)
        self.assertIn('PT035', found)

    def test_assert_false(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert False, 'todo'\n"
        found = codes(src)
        self.assertIn('PT035', found)

    def test_assert_one(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert 1\n'
        found = codes(src)
        self.assertIn('PT035', found)

    def test_assert_real_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f() == 1\n'
        found = codes(src)
        self.assertNotIn('PT035', found)



class EmptyTest(unittest.TestCase):
    def test_pass_only(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    pass\n'
        found = codes(src)
        self.assertIn('PT036', found)

    def test_ellipsis_only(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    ...\n'
        found = codes(src)
        self.assertIn('PT036', found)

    def test_docstring_only(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    'later'\n"
        found = codes(src)
        self.assertIn('PT036', found)

    def test_real_body_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f()\n'
        found = codes(src)
        self.assertNotIn('PT036', found)



class TestNoAssert(unittest.TestCase):
    def test_call_only(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    f()\n'
        found = codes(src)
        self.assertIn('PT037', found)

    def test_assign_only(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    x = f()\n    print(x)\n'
        found = codes(src)
        self.assertIn('PT037', found)

    def test_assert_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f()\n'
        found = codes(src)
        self.assertNotIn('PT037', found)

    def test_raises_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.raises(ValueError):\n        f()\n'
        found = codes(src)
        self.assertNotIn('PT037', found)

    def test_mock_assert_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    m = Mock()\n    f(m)\n    m.assert_called_once()\n'
        found = codes(src)
        self.assertNotIn('PT037', found)

    def test_helper_not_flagged(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef helper():\n    f()\n'
        found = codes(src)
        self.assertNotIn('PT037', found)



class ParametrizeGeneratorValues(unittest.TestCase):
    def test_genexp(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a', (x for x in [1, 2]))\ndef test_a(a):\n    assert a\n"
        found = codes(src)
        self.assertIn('PT038', found)

    def test_list_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a', [1, 2])\ndef test_a(a):\n    assert a\n"
        found = codes(src)
        self.assertNotIn('PT038', found)

    def test_variable_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\nCASES = [1, 2]\n@pytest.mark.parametrize('a', CASES)\ndef test_a(a):\n    assert a\n"
        found = codes(src)
        self.assertNotIn('PT038', found)



class FixtureParamsMutable(unittest.TestCase):
    def test_dict_param(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture(params=[{'x': 1}])\ndef a(request):\n    return request.param\n"
        found = codes(src)
        self.assertIn('PT039', found)

    def test_list_param(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture(params=[[1, 2]])\ndef a(request):\n    return request.param\n'
        found = codes(src)
        self.assertIn('PT039', found)

    def test_scalar_params_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture(params=[1, 2])\ndef a(request):\n    return request.param\n'
        found = codes(src)
        self.assertNotIn('PT039', found)

    def test_tuple_params_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture(params=[(1, 2)])\ndef a(request):\n    return request.param\n'
        found = codes(src)
        self.assertNotIn('PT039', found)



class UsefixturesUnknownName(unittest.TestCase):
    def test_unknown(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.usefixtures('clean_db')\ndef test_a():\n    assert f()\n"
        found = codes(src)
        self.assertIn('PT040', found)

    def test_defined_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef clean_db():\n    return 1\n@pytest.mark.usefixtures('clean_db')\ndef test_a():\n    assert f()\n"
        found = codes(src)
        self.assertNotIn('PT040', found)

    def test_builtin_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.usefixtures('tmp_path')\ndef test_a():\n    assert f()\n"
        found = codes(src)
        self.assertNotIn('PT040', found)



class IndirectParametrizeUnknown(unittest.TestCase):
    def test_unknown_indirect(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('a', [1], indirect=['db'])\ndef test_a(a):\n    assert a\n"
        found = codes(src)
        self.assertIn('PT041', found)

    def test_known_indirect_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('db', [1], indirect=['db'])\ndef test_a(db):\n    assert db\n"
        found = codes(src)
        self.assertNotIn('PT041', found)

    def test_indirect_true_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\n@pytest.mark.parametrize('db', [1], indirect=True)\ndef test_a(db):\n    assert db\n"
        found = codes(src)
        self.assertNotIn('PT041', found)



class WarnsMisuse(unittest.TestCase):
    def test_warns_none(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.warns(None):\n        f()\n'
        found = codes(src)
        self.assertIn('PT042', found)

    def test_warns_no_args(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.warns():\n        f()\n'
        found = codes(src)
        self.assertIn('PT042', found)

    def test_warns_match_regex(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.warns(UserWarning, match='old (v1)'):\n        f()\n"
        found = codes(src)
        self.assertIn('PT042', found)

    def test_warns_ok(self):
        src = "import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    with pytest.warns(UserWarning, match='deprecated'):\n        f()\n"
        found = codes(src)
        self.assertNotIn('PT042', found)



class AddfinalizerAfterYield(unittest.TestCase):
    def test_after_yield(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef a(request):\n    conn = connect()\n    yield conn\n    request.addfinalizer(conn.close)\n'
        found = codes(src)
        self.assertIn('PT043', found)

    def test_before_yield_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef a(request):\n    conn = connect()\n    request.addfinalizer(conn.close)\n    yield conn\n    cleanup()\n'
        found = codes(src)
        self.assertNotIn('PT043', found)

    def test_no_yield_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\n@pytest.fixture\ndef a(request):\n    conn = connect()\n    request.addfinalizer(conn.close)\n    return conn\n'
        found = codes(src)
        self.assertNotIn('PT043', found)



class DuplicateTestName(unittest.TestCase):
    def test_duplicate_module(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f()\ndef test_a():\n    assert g()\n'
        found = codes(src)
        self.assertIn('PT044', found)

    def test_duplicate_in_class(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\nclass TestA:\n    def test_a(self):\n        assert f()\n    def test_a(self):\n        assert g()\n'
        found = codes(src)
        self.assertIn('PT044', found)

    def test_distinct_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\ndef test_a():\n    assert f()\ndef test_b():\n    assert g()\n'
        found = codes(src)
        self.assertNotIn('PT044', found)

    def test_same_name_different_class_ok(self):
        src = 'import pytest\nfrom unittest.mock import Mock, patch\nclass TestA:\n    def test_a(self):\n        assert f()\nclass TestB:\n    def test_a(self):\n        assert g()\n'
        found = codes(src)
        self.assertNotIn('PT044', found)



class CleanFile(unittest.TestCase):
    def test_reasonable_suite_is_clean(self):
        src = (
            "import pytest\n"
            "from unittest.mock import Mock\n"
            "@pytest.fixture\n"
            "def db(tmp_path):\n"
            "    conn = connect(tmp_path)\n"
            "    yield conn\n"
            "    conn.close()\n"
            "@pytest.mark.parametrize('a,b', [(1, 2), (3, 4)])\n"
            "def test_add(a, b):\n"
            "    assert add(a, b) == a + b\n"
            "def test_raises():\n"
            "    with pytest.raises(ValueError, match='bad'):\n"
            "        f()\n"
            "def test_mock():\n"
            "    m = Mock()\n"
            "    f(m)\n"
            "    m.assert_called_once()\n"
        )
        self.assertEqual([], codes(src))

    def test_every_rule_has_a_severity(self):
        from pytest_traps.cli import SEVERITIES
        self.assertEqual(set(RULES), set(SEVERITIES))

    def test_findings_are_sorted(self):
        src = "def test_a():\n    assert True\n    m.assert_called\n"
        found = scan_text(src, filename="test_sample.py")
        lines = [f.line for f in found]
        self.assertEqual(lines, sorted(lines))


class Cli(unittest.TestCase):
    def _write(self, directory, name, text):
        path = os.path.join(directory, name)
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def test_clean_file_exit_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "test_ok.py",
                               "def test_a():\n    assert f()\n")
            rc, out, _ = run_cli([path])
        self.assertEqual(0, rc)
        self.assertIn("0 error(s)", out)

    def test_warning_file_exit_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "test_bad.py",
                               "def test_a():\n    assert True\n")
            rc, out, _ = run_cli([path])
        self.assertEqual(1, rc)
        self.assertIn("PT035", out)

    def test_info_only_exit_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(
                tmp, "test_info.py",
                "@pytest.mark.xfail\ndef test_a():\n"
                "    assert f()\n")
            rc, out, _ = run_cli([path])
        self.assertEqual(0, rc)
        self.assertIn("PT024", out)

    def test_missing_path_exit_two(self):
        rc, _, err = run_cli(["/no/such/file.py"])
        self.assertEqual(2, rc)
        self.assertIn("no such file", err)

    def test_directory_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "test_a.py",
                        "def test_a():\n    assert True\n")
            self._write(tmp, "notes.txt", "assert True\n")
            rc, out, _ = run_cli([tmp])
        self.assertEqual(1, rc)
        self.assertIn("1 file(s)", out)

    def test_empty_directory_exit_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, _, err = run_cli([tmp])
        self.assertEqual(2, rc)
        self.assertIn("no *.py files", err)

    def test_stdin(self):
        rc, out, _ = run_cli(
            ["-"], stdin_text="def test_a():\n    pass\n")
        self.assertEqual(1, rc)
        self.assertIn("PT036", out)

    def test_json_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "test_bad.py",
                               "def test_a():\n    pass\n")
            rc, out, _ = run_cli(["--format", "json", path])
        self.assertEqual(1, rc)
        payload = json.loads(out)
        self.assertEqual(1, payload["files"])
        self.assertEqual("PT036",
                         payload["findings"][0]["code"])
        self.assertEqual(1, payload["summary"]["warning"])

    def test_json_flag(self):
        rc, out, _ = run_cli(
            ["--json", "-"],
            stdin_text="def test_a():\n    assert f()\n")
        self.assertEqual(0, rc)
        self.assertEqual([], json.loads(out)["findings"])

    def test_min_severity_filters(self):
        src = ("@pytest.mark.xfail\ndef test_a():\n"
               "    assert True\n")
        rc, out, _ = run_cli(
            ["--min-severity", "error", "-"], stdin_text=src)
        self.assertEqual(0, rc)
        self.assertNotIn("PT024", out)
        self.assertNotIn("PT035", out)

    def test_list_rules(self):
        rc, out, _ = run_cli(["--list-rules"])
        self.assertEqual(0, rc)
        for code in RULES:
            self.assertIn(code, out)

    def test_scan_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "test_bad.py",
                               "def test_a():\n    pass\n")
            found = scan_file(path)
        self.assertEqual(["PT036"], [f.code for f in found])

    def test_syntax_error_via_cli(self):
        rc, out, _ = run_cli(["-"], stdin_text="def broken(:\n")
        self.assertEqual(1, rc)
        self.assertIn("PT001", out)


if __name__ == "__main__":
    unittest.main()
