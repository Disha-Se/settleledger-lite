import os
import random
import tempfile
import threading

import pytest

from src import ledger
from src.money import format_paise, parse_rupees_to_paise
from src.simplify import simplify
from src.splits import split_equal, split_exact, split_percent


def fresh():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "t.db")
    ledger.init_db(p)
    gid, ids = ledger.create_group(p, "T", [("A", "a@upi"), ("B", "b@upi"), ("C", "c@upi")])
    return p, gid, ids


def test_money_roundtrip():
    assert parse_rupees_to_paise("1,250.50") == 125050
    assert format_paise(12345678) == "₹1,23,456.78"
    with pytest.raises(ValueError):
        parse_rupees_to_paise("1.234")


def test_equal_split_sums_and_is_deterministic():
    s = split_equal(100000, [3, 1, 2])
    assert s == {1: 33334, 2: 33333, 3: 33333} and sum(s.values()) == 100000


def test_percent_and_exact_validation():
    assert sum(split_percent(10001, {1: 33.33, 2: 33.33, 3: 33.34}).values()) == 10001
    with pytest.raises(ValueError):
        split_exact(1000, {1: 500, 2: 400})
    with pytest.raises(ValueError):
        split_percent(1000, {1: 50, 2: 40})


def test_random_splits_always_sum():
    rng = random.Random(0)
    for _ in range(300):
        amt = rng.randint(1, 10_000_000)
        ids = rng.sample(range(1, 20), rng.randint(1, 8))
        assert sum(split_equal(amt, ids).values()) == amt


def test_simplify_clears_all_debts():
    rng = random.Random(1)
    for _ in range(200):
        vals = [rng.randint(-5000, 5000) for _ in range(5)]
        vals.append(-sum(vals))
        bal = dict(enumerate(vals))
        net = dict(bal)
        for f, t, a in simplify(bal):
            net[f] += a
            net[t] -= a
        assert all(v == 0 for v in net.values())


def test_ledger_always_sums_to_zero():
    p, g, ids = fresh()
    ledger.add_expense(p, g, ids["A"], 100000, "equal", list(ids.values()), idempotency_key="k1")
    ledger.add_expense(p, g, ids["B"], 33333, "percent", {ids["A"]: 50, ids["B"]: 25, ids["C"]: 25}, idempotency_key="k2")
    assert ledger.balances(p, g)["ledger_sum_paise"] == 0


def test_idempotency_replay_and_conflict():
    p, g, ids = fresh()
    r1 = ledger.add_expense(p, g, ids["A"], 30000, "equal", list(ids.values()), idempotency_key="same")
    r2 = ledger.add_expense(p, g, ids["A"], 30000, "equal", list(ids.values()), idempotency_key="same")
    r3 = ledger.add_expense(p, g, ids["A"], 99999, "equal", list(ids.values()), idempotency_key="same")
    assert r1["status"] == 201 and r2["status"] == 201 and r2["replayed"] and r3["status"] == 409
    assert len(ledger.expenses(p, g)) == 1


def test_reversal_appends_not_deletes():
    p, g, ids = fresh()
    r = ledger.add_expense(p, g, ids["A"], 30000, "equal", list(ids.values()), idempotency_key="k")
    before = len(ledger.audit(p, g))
    rev = ledger.reverse_expense(p, g, r["body"]["expense_id"], idempotency_key="rk")
    assert rev.ok and len(ledger.audit(p, g)) == 2 * before
    assert all(v == 0 for v in ledger.balances(p, g)["net"].values())
    assert ledger.reverse_expense(p, g, r["body"]["expense_id"], idempotency_key="rk2")["status"] == 409


def test_concurrent_settlements_only_one_wins():
    p, g, ids = fresh()
    ledger.add_expense(p, g, ids["A"], 30000, "equal", list(ids.values()), idempotency_key="e")
    owed = 10000                                  # B owes A 10000 paise
    results = []

    def go(i):
        results.append(ledger.post_settlement(p, g, ids["B"], ids["A"], owed, idempotency_key=f"s{i}")["status"])

    ts = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert results.count(201) == 1 and results.count(409) == 7
    assert ledger.balances(p, g)["ledger_sum_paise"] == 0
