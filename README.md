# 🧾 SettleLedger Lite

**An immutable group-expense ledger with fuzzy reconciliation of messy UPI logs.** Splits bills in integer paise, keeps a zero-sum append-only ledger, protects against double-taps and races, and matches noisy UPI payments to who-owes-whom using a learned matcher, with measured precision and recall.

**Live demo:** _[Streamlit link]_

> It does **not** move real money or integrate with NPCI/Razorpay. All data is synthetic. This is a "Lite" Python + Streamlit + SQLite version of a larger FastAPI/Postgres/React design.

## The two halves
**Engineering core (tested):** integer-paise money · deterministic remainder splits (equal / exact / percent) · append-only ledger with a zero-sum invariant · reversals instead of deletes · idempotency keys (replay / 409 conflict) · write-lock to stop settlement races · greedy debt simplification.

**Data-science layer:** matching messy UPI rows ("Nisha S", "NEEL RAO", "aarav.bose@oksbi", typos, partial payments) to expected transfers · three matchers compared · duplicate detection · threshold tuned on a dev split.

## App tabs
| Tab | What it does |
|---|---|
| 🏖️ Overview | Balance bars, "who pays whom" with simulated `upi://pay` links, expense list |
| ➕ Add expense | Equal / exact / percent splits with a live paise preview (shows who gets the +₹0.01) |
| 📥 Import UPI | Classifies rows as `auto_matched`, `needs_review` or `duplicate`; review queue previews balance changes before you confirm |
| 💥 Break it | Fires double-tap, key-reuse, re-import and an 8-thread settlement race at the real ledger |
| 📒 Audit ledger | Every entry, filter by person, reverse a bill |
| 🔬 Matcher lab | Precision/recall curves, threshold explorer, error tables, coefficients |
| 📈 Insights | Spend by category, paid vs fair share, import status |

## Matcher results (80 held-out synthetic trips, 517 payments)
| Matcher | Precision | Recall | F1 |
|---|---|---|---|
| Exact baseline | 100% | 12.4% | 0.22 |
| Fuzzy rule (hand-weighted) | 97.2% | 81.6% | 0.887 |
| **Learned (logistic regression)** | **98.3%** | **97.3%** | **0.978** |

Thresholds were tuned on a separate dev split to reach ≥98% precision, then scored on the test split. Duplicate detection: 98.8% precision, 100% recall (1 genuine payment wrongly flagged: two equal partial payments minutes apart).

> **Caveat:** the "messy" logs come from my own generator, so real-world accuracy will be lower. These numbers show the method and the trade-offs, not production performance.

## Run it
```bash
pip install -r requirements.txt
python -m pytest -q tests          # 9 tests, including the concurrency race
python -m src.evaluate             # regenerates reports/metrics.json
streamlit run app/app.py
```

## Structure
```
src/money.py, splits.py, simplify.py   pure domain logic
src/ledger.py                          SQLite ledger, idempotency, locking
src/synth.py                           synthetic trips + messy UPI logs
src/matcher.py, evaluate.py            features, 3 matchers, evaluation
app/app.py                             Streamlit workbench
tests/                                 unit + concurrency tests
```

## Limitations and next steps
- SQLite's `BEGIN IMMEDIATE` stands in for Postgres `SELECT … FOR UPDATE`; the production design would use Postgres.
- Synthetic noise only. Next: real exports, an active-learning loop from the review queue, and a gradient-boosted matcher.

**Author:** Disha Sejpal
