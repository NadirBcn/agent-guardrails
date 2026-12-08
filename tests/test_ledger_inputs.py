"""SpendLedger input checks: amounts that would hide spend or switch the cap off are refused."""
import threading

import pytest

from guardrails import BudgetExceeded, SpendLedger


@pytest.mark.parametrize("bad", [0, -1.0, float("nan"), float("inf"), float("-inf")])
def test_reserve_refuses_non_positive_or_non_finite_amounts(tmp_path, bad):
    ledger = SpendLedger(tmp_path / "ledger.json", cap=10.0)
    with pytest.raises(ValueError):
        ledger.reserve(bad, "bad amount")
    assert ledger.committed() == 0.0
    with pytest.raises(BudgetExceeded):     # the cap still bites (a stored NaN used to disable it)
        ledger.reserve(10.5, "over the cap")


@pytest.mark.parametrize("bad", [-0.5, float("nan"), float("inf")])
def test_settle_refuses_negative_or_non_finite_costs(tmp_path, bad):
    ledger = SpendLedger(tmp_path / "ledger.json", cap=10.0)
    rid = ledger.reserve(2.0, "call")
    ledger.mark_sent(rid)
    with pytest.raises(ValueError):
        ledger.settle(rid, bad)
    assert ledger.committed() == 2.0        # still held at worst case
    ledger.settle(rid, 0.0)                 # a free call is a valid outcome
    assert ledger.committed() == 0.0


def test_committed_waits_for_the_lock(tmp_path):
    ledger = SpendLedger(tmp_path / "ledger.json", cap=10.0)
    ledger.reserve(2.0, "a")
    seen = []
    with ledger._locked():                  # another writer mid-update
        reader = threading.Thread(target=lambda: seen.append(ledger.committed()))
        reader.start()
        reader.join(0.3)
        assert reader.is_alive() and seen == []
    reader.join(5)
    assert seen == [2.0]
