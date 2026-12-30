# LinkedIn plan: SettleLedger Lite (3 posts, link in the last)

Do this AFTER your other two series. Suggested Thursdays: **11 Feb, 18 Feb, 25 Feb**. Tag: **#SettleLedger**.
Repo private until Week 3. State "synthetic data, no real money" in every post.

## Week 1 (11 Feb), Part 1/3: Why ₹0.10 matters
**Visual:** slide: "₹1,000 ÷ 3 = ?" and "33333 + 33333 + 33334 paise".
> Split ₹1,000 among 3 friends. Everyone pays ₹333.33.
>
> Add it up: ₹999.99. 🤔 Where did the last paisa go?
>
> I've been building a group-expense ledger and these tiny details are everything:
> 💰 Store money as integer paise, never floats
> ➕ Give the extra paisa to a deterministic person
> 🔒 Every entry must sum to exactly zero
> 📜 Never delete: fix mistakes by appending a reversal
>
> Part 1/3. Next: what happens when people double-tap "Pay". 👀
>
> What's the weirdest money bug you've seen?
>
> #SettleLedger #Fintech #Python #SoftwareEngineering

## Week 2 (18 Feb), Part 2/3: Eight people press "settle" at once
**Visual:** the "Break it" tab result (codes `[201, 409, 409, ...]`).
> I fired 8 simultaneous "settle up" requests at the same debt. ⚡
>
> Result: exactly **1 succeeded**. The other 7 were rejected, and the ledger still summed to ₹0.00.
>
> Two protections do the work:
> 🔑 **Idempotency keys**: the same request twice replays the saved answer instead of charging twice
> 🔒 **A write lock**: only one settlement checks "is this still owed?" at a time
>
> Without the lock, several would pass the check together and over-settle the debt.
>
> Part 2/3. Next: matching messy UPI logs. "Nisha S", "NEEL RAO", "aarav.bose@oksbi"... all real people. 👀
>
> #SettleLedger #Concurrency #Backend #Python

## Week 3 (25 Feb), Part 3/3: The reveal
**Visual:** 45-60 second screen recording: import the UPI log → statuses appear → confirm a match → Break it → Matcher lab.
> It's live. 🧾
>
> **SettleLedger Lite**: an immutable group-expense ledger that also reconciles messy UPI logs.
>
> The matcher (80 held-out synthetic trips):
> ❌ Exact match: finds 12% of payments
> 🟡 Hand-weighted fuzzy rule: 82% at 97% precision
> ✅ Learned model: **97% at 98% precision**
>
> I tuned the threshold on a separate dev set, and anything uncertain goes to a review queue. Wrongly auto-matching money costs more than asking a human.
>
> Also inside: split previews, a tamper-proof audit trail, and a "Break it" tab where you can attack the ledger yourself.
>
> No real money moves. Synthetic data. App + code in the first comment 👇
>
> #SettleLedger #Fintech #DataScience #OpenToWork
**First comment:** "Live app: [link] | Code: [GitHub]. Try 'Break it' and watch the ledger stay at ₹0.00!"

## Reveal-day checklist
- [ ] Repo public, app tested on your phone
- [ ] Add to Featured + CV
- [ ] CV line: "Built SettleLedger Lite, an append-only paise ledger with idempotency and locking, plus a learned fuzzy matcher for UPI reconciliation (97% recall at 98% precision on held-out synthetic data). [link]"
