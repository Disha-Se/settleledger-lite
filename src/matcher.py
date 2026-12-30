"""Matching messy UPI payments to expected transfers: features, three scorers, duplicate detection."""
import difflib
import re

import numpy as np

FEATURES = ["payer_overall", "payer_first", "payer_last", "payer_vpa", "payee_overall", "payee_first", "payee_last",
            "payee_vpa", "log_abs_diff", "rel_diff", "ratio", "exact_amount", "within_rupee", "partial_flag", "note_kw"]
NOTE_WORDS = ("goa", "trip", "settle", "split")


def _tok(s):
    return re.findall(r"[a-z]+", str(s).lower())


def _token_sim(a, b):
    if a == b:
        return 1.0
    if (len(a) == 1 and b.startswith(a)) or (len(b) == 1 and a.startswith(b)):
        return 0.8                                       # an initial ("r" for "rahul")
    return difflib.SequenceMatcher(None, a, b).ratio()


def name_scores(text, name, vpa):
    """Similarity of a messy payer/payee string to a member: (overall, first-name, last-name, vpa-match)."""
    t, n = _tok(text), _tok(name)
    vm = 1.0 if vpa and vpa.lower() in str(text).lower() else 0.0
    if not t or not n:
        return 0.0, 0.0, 0.0, vm
    first = max(_token_sim(tt, n[0]) for tt in t)
    last = max(_token_sim(tt, n[-1]) for tt in t) if len(n) > 1 else first
    overall = 1.0 if vm else (first + last) / 2
    return overall, first, last, vm


def _vpa(u):
    return u.get("vpa") or u.get("upi_vpa") or ""


def pair_features(row, transfer, users):
    """Features describing how well one UPI row fits one expected transfer."""
    fu, tu = users[transfer["from_user"]], users[transfer["to_user"]]
    po, pf, pl, pv = name_scores(row["payer_text"], fu["name"], _vpa(fu))
    eo, ef, el, ev = name_scores(row["payee_text"], tu["name"], _vpa(tu))
    exp, amt = transfer["amount_paise"], row["amount_paise"]
    diff = abs(amt - exp)
    note = str(row.get("note", "")).lower()
    return {"payer_overall": po, "payer_first": pf, "payer_last": pl, "payer_vpa": pv,
            "payee_overall": eo, "payee_first": ef, "payee_last": el, "payee_vpa": ev,
            "log_abs_diff": float(np.log1p(diff / 100)), "rel_diff": diff / exp, "ratio": min(amt / exp, 2.0),
            "exact_amount": float(diff == 0), "within_rupee": float(diff <= 100),
            "partial_flag": float(0.2 * exp <= amt < 0.98 * exp), "note_kw": float(any(w in note for w in NOTE_WORDS))}


# ---------- scorers: each maps a feature dict -> score in [0, 1] ----------
def score_exact(f):
    """Baseline: only exact amount AND clean name matches (what a strict rule would do)."""
    clean = lambda o, v: o >= 0.999 or v == 1.0
    return 1.0 if f["exact_amount"] and clean(f["payer_overall"], f["payer_vpa"]) and clean(f["payee_overall"], f["payee_vpa"]) else 0.0


def score_fuzzy(f):
    """Hand-weighted fuzzy rule: names matter most, amount closeness next."""
    if f["exact_amount"]:
        amt = 1.0
    elif f["within_rupee"]:
        amt = 0.9
    else:
        amt = max(0.0, 1 - 5 * f["rel_diff"])
    return 0.35 * f["payer_overall"] + 0.35 * f["payee_overall"] + 0.30 * amt


def vectorise(f):
    return [f[k] for k in FEATURES]


class LearnedScorer:
    """Logistic regression trained on labelled (row, transfer) pairs."""
    def __init__(self, model):
        self.model = model

    def __call__(self, f):
        return float(self.model.predict_proba([vectorise(f)])[0, 1])

    def batch(self, feats):
        return self.model.predict_proba(np.array([vectorise(f) for f in feats]))[:, 1]


# ---------- duplicates ----------
def _norm(s):
    return "".join(_tok(s))


def flag_duplicates(rows, window_seconds=600):
    """Return the set of row_ids that look like duplicates: same UTR seen before, or the same payer/payee/amount
    within a short window (a double-tap or retry)."""
    seen_utr, history, flagged = set(), [], set()
    for r in sorted(rows, key=lambda r: (r["timestamp"], r["row_id"])):
        key = (_norm(r["payer_text"]), _norm(r["payee_text"]), r["amount_paise"])
        dup = r["utr_ref"] in seen_utr or any(
            k == key and abs((r["timestamp"] - t).total_seconds()) <= window_seconds for k, t in history)
        if dup:
            flagged.add(r["row_id"])
        else:
            seen_utr.add(r["utr_ref"])
            history.append((key, r["timestamp"]))
    return flagged


# ---------- classify an import ----------
def classify_rows(rows, transfers, users, scorer, hi=0.9, lo=0.5):
    """Status per row: duplicate / auto_matched / needs_review, with the best-matching transfer and a score."""
    dups = flag_duplicates(rows)
    out = []
    for r in rows:
        if r["row_id"] in dups:
            out.append({**r, "status": "duplicate", "best_transfer": None, "score": 0.0, "runner_up": 0.0})
            continue
        scored = sorted(((scorer(pair_features(r, t, users)), t["id"]) for t in transfers), reverse=True)
        best, tid = scored[0] if scored else (0.0, None)
        second = scored[1][0] if len(scored) > 1 else 0.0
        status = "auto_matched" if best >= hi else "needs_review"
        out.append({**r, "status": status, "best_transfer": tid if best >= lo else None, "score": best, "runner_up": second})
    return out
