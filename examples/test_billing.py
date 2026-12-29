"""Billing tests -- deliberately trap-laden, do not copy.

Almost every test here is green, and almost none of them check
what their name says: a mock assertion that is never called, an
assert on a tuple, an async test pytest never awaits, a whole
class pytest skips because it defines __init__, a fixture that
returns an open file nobody closes. Run pytest-traps on this
file to see each one explained. The scanner reads it without
importing it, which is just as well: importing it would run
the module-level code the tests were supposed to isolate.
"""

import pytest
from unittest.mock import Mock, patch


# ----------------------------------------------------------------
# Fixtures: cleanup that never runs, scopes that cannot compose
# ----------------------------------------------------------------

@pytest.fixture
def invoice_file():
    # Returned, not yielded: nothing ever closes this.
    return open("invoices.csv")


@pytest.fixture
def session_token():
    yield "token-123"
    # No teardown after the yield; a plain return would do.


@pytest.fixture(scope="session")
def shared_workspace(tmp_path):
    # tmp_path is function-scoped, so this is a ScopeMismatch
    # the first time any test asks for shared_workspace.
    yield tmp_path
    print("teardown")


@pytest.fixture(params=[{"rate": 0.2}, {"rate": 0.1}])
def tax_config(request):
    # The same dict object goes to every test using this param.
    return request.param


@pytest.fixture(autouse=True)
def default_currency():
    # Autouse values cannot be requested by name.
    return "USD"


@pytest.fixture
def connection(request):
    conn = connect()
    yield conn
    # Registered at teardown time, too late to be useful.
    request.addfinalizer(conn.close)


@pytest.fixture
def two_yields():
    yield 1
    yield 2


@pytest.fixture
def capsys():
    # Shadows pytest's own capsys for every test in reach.
    return Mock()


# ----------------------------------------------------------------
# Tests that pass without checking anything
# ----------------------------------------------------------------

def test_charge_calls_gateway():
    gateway = Mock()
    charge(gateway, 100)
    gateway.assert_called_once


def test_total_is_positive():
    total = compute_total([10, 20])
    assert (total > 0, "total should be positive")


def test_discount_applies():
    result = apply_discount(100, 0.1)
    return result == 90


def test_invoice_number_format():
    number = next_invoice_number()
    assert number == True


def test_placeholder():
    assert True


def test_not_written_yet():
    pass


def test_smoke():
    run_billing_job()


def check_refund_window():
    # Assertions, but no test_ prefix: never collected.
    assert refund_window_days() == 30


async def test_async_charge():
    # No asyncio/anyio mark: plain pytest never awaits this.
    result = await charge_async(100)
    assert result.ok


class TestRefunds:
    # pytest skips test classes that define __init__.
    def __init__(self):
        self.gateway = Mock()

    def test_refund(self):
        assert refund(self.gateway, 50)


class TestInvoices:
    def setupmethod(self):
        # Not setup_method, so pytest never calls it.
        self.invoice = make_invoice()

    def test_invoice_total(self):
        assert self.invoice.total == 100


def test_duplicate():
    assert compute_total([1]) == 1


def test_duplicate():
    # This definition replaces the one above; it never runs.
    assert compute_total([2]) == 2


# ----------------------------------------------------------------
# raises / warns: blocks that cover too much, or nothing
# ----------------------------------------------------------------

def test_negative_charge_rejected():
    with pytest.raises(ValueError):
        pass


def test_bad_currency_rejected():
    with pytest.raises(Exception):
        invoice = make_invoice(currency="XXX")
        charge_invoice(invoice)


def test_error_message():
    with pytest.raises(ValueError, match="amount (in cents)"):
        charge(Mock(), -5)


def test_deprecation_warning():
    with pytest.warns(None):
        old_charge(Mock(), 100)


# ----------------------------------------------------------------
# parametrize: names, shapes, ids, shared values
# ----------------------------------------------------------------

@pytest.mark.parametrize("amount,expected", [(100, 90), (50, 45)])
def test_discount(amount, expectd):
    assert apply_discount(amount, 0.1) == expectd


@pytest.mark.parametrize("amount,expected", [100, 50])
def test_discount_pairs(amount, expected):
    assert apply_discount(amount, 0.1) == expected


@pytest.mark.parametrize("items", [[1, 2], [3]])
def test_items_total(items):
    assert compute_total(items) > 0


@pytest.mark.parametrize("amount", [100, 100])
def test_same_amount_twice(amount):
    assert charge(Mock(), amount)


@pytest.mark.parametrize("amount", [100, 50], ids=["big"])
def test_ids_do_not_line_up(amount):
    assert charge(Mock(), amount)


@pytest.mark.parametrize("amount", (a for a in [100, 50]))
def test_generated_amounts(amount):
    assert charge(Mock(), amount)


@pytest.mark.parametrize("amount", [100], indirect=["gateway"])
def test_indirect_typo(amount):
    assert charge(Mock(), amount)


@pytest.mark.usefixtures("clean_database")
def test_needs_a_fixture_that_is_not_here():
    assert count_invoices() == 0


# ----------------------------------------------------------------
# Marks, approx, patch, and the built-in fixtures
# ----------------------------------------------------------------

@pytest.mark.xfail
def test_known_bug():
    assert compute_total([1, 2]) == 4


@pytest.mark.skipif(True, reason="later")
def test_always_skipped():
    assert charge(Mock(), 100)


@pytest.mark.skp
def test_typoed_mark():
    assert charge(Mock(), 100)


def test_approx_zero():
    assert balance_after_refund() == pytest.approx(0)


def test_approx_text():
    assert currency_code() == pytest.approx("USD")


def test_approx_both_sides():
    assert pytest.approx(90.0) == pytest.approx(90.1)


def test_approx_negative_tolerance():
    assert compute_total([100]) == pytest.approx(100, rel=-0.1)


def test_patch_without_attribute():
    with patch("billing"):
        assert charge(Mock(), 100)


def test_writes_receipt(tmpdir):
    receipt = tmpdir.join("receipt.txt")
    receipt.write("paid")
    assert receipt.read() == "paid"


def test_prints_receipt(capsys):
    print_receipt()
    first = capsys.readouterr()
    second = capsys.readouterr()
    assert "paid" in first.out + second.out


def test_monkeypatched_rate(monkeypatch):
    monkeypatch.setattr("billing.TAX_RATE", 0.5)
    assert tax_on(100) == 50
    monkeypatch.undo()
    assert tax_on(100) == 20
