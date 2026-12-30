# Study Guide: SettleLedger Lite

```bash
pip install -r requirements.txt && python -m pytest -q tests && streamlit run app/app.py
```
Go to **Break it** and press each button. Then read `src/ledger.py` top to bottom.

## 1. 30-second pitch
> "Group expenses break when people split unevenly, pay partially, or double-tap. I built an append-only ledger in integer
> paise with idempotency and locking, then added a fuzzy matcher that reconciles messy UPI logs to who-owes-whom. I
> compared an exact baseline, a hand-weighted rule and a learned model, tuned the threshold on a dev split, and measured
> precision and recall on held-out trips."

## 2. Engineering concepts
| Concept | Plain answer |
|---|---|
| **Integer paise** | Floats can't represent ₹0.10 exactly; integers can. Format to ₹ only when displaying. |
| **Zero-sum invariant** | Every transaction's deltas sum to 0, so money is never created or lost. The header pill checks it live. |
| **Append-only ledger** | Never edit or delete. A mistake is fixed by adding a reversal. This gives a full audit trail. |
| **Deterministic remainder** | ₹1,000 ÷ 3 can't divide evenly; extra paise go to the first users sorted by id, so results are reproducible. |
| **Largest remainder method** | For percent splits: floor each share, then give leftover paise to those with the biggest fractional parts. |
| **Idempotency key** | A unique ID per request. Same key + same body = replay the saved response. Same key + different body = 409. Stops double-tap duplicates. |
| **Locking** | `BEGIN IMMEDIATE` (SQLite) / `SELECT … FOR UPDATE` (Postgres) lets one writer at a time, so two settlements can't both pass the "is it still owed?" check. |
| **Debt simplification** | Match the biggest creditor with the biggest debtor. Greedy is fast and good for small groups; true minimum transfers is NP-hard. |
| **UNIQUE(group, utr)** | The database itself blocks the same UPI transaction being imported twice. |

## 3. Data-science concepts
| Concept | Plain answer |
|---|---|
| **Record linkage / entity resolution** | Deciding that "Nisha S" and "Nisha Singh" are the same person, and that a payment belongs to a particular debt. |
| **Candidate pairs** | We score every (payment, expected transfer) pair and pick the best. |
| **Features** | Name similarity (first/last/overall/UPI ID), amount difference, partial-payment flag, note keywords. |
| **Exact baseline** | Only matches perfect names and exact amounts. Safe but finds only 12% of payments. |
| **Fuzzy rule** | Hand-picked weights on similarity scores. Finds 82% at 97% precision. |
| **Learned matcher** | Logistic regression learns the weights from labelled pairs. Finds 97% at 98% precision. |
| **Precision vs recall** | Precision: of auto-matches, how many are right? Recall: of real payments, how many did we auto-match? Raising the threshold trades recall for precision. |
| **Why tune on dev?** | Picking the threshold on the test set would flatter the results. |
| **Review queue** | Low-confidence matches go to a human. In money workflows, a wrong auto-match costs more than a missed one. |
| **Duplicate heuristics** | Same UTR, or same payer/payee/amount within 10 minutes. Can wrongly flag two equal partial payments. |

## 4. Numbers to know
- Exact: 100% precision, 12.4% recall. Fuzzy: 97.2% / 81.6%. Learned: **98.3% / 97.3%**.
- Duplicates: 98.8% precision, 100% recall.
- 9 tests including an 8-thread race: exactly one settlement succeeds, seven get 409.
- Synthetic data. Real-world numbers will be lower.

## 5. Interview questions
1. Why store money as integer paise?
2. How does an append-only ledger help you? How do you "undo" something?
3. Explain idempotency keys. What happens when the same key arrives with a different body?
4. Two users settle the same debt at the same time. What prevents a double payment?
5. How did you handle splitting ₹1,000 among 3 people?
6. Why is greedy debt simplification not always optimal?
7. How does your matcher handle "R Sharma" vs "Rahul Sharma"?
8. Why compare against an exact-match baseline?
9. How did you choose the auto-match threshold? Why not use the test set?
10. Where does the matcher fail, and what would you do about it? (partial/ambiguous payments, paying for someone else, same-name teammates)
11. Your data is synthetic. How would you validate on real data? (hand-label a sample, measure precision/recall, monitor review rate)
12. Why logistic regression and not a neural network? (small, explainable, coefficients are inspectable)

## 6. Practice tasks
1. Add a split type or a field and write a test for it.
2. Change `TARGET_PRECISION` in `evaluate.py` to 0.95 and 0.995. Describe the recall change.
3. Add a new name variant in `synth.py` (e.g. nicknames "Rahul → Rahu") and see which matcher breaks first.
4. In the app, import the sample log twice. Explain each counter.
5. Remove the write lock (`BEGIN IMMEDIATE` → `BEGIN`) and rerun the race test. What happens?

## 7. Be honest about how you built it
Say you built it with AI assistance and then studied and extended it. Be ready to explain the ledger and the matcher on a whiteboard.
