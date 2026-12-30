"""Train and evaluate the matchers on many synthetic trips (split by trip, threshold tuned on a dev split)."""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .matcher import (FEATURES, LearnedScorer, flag_duplicates, pair_features, score_exact, score_fuzzy, vectorise)
from .synth import make_group

ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = ROOT / "reports" / "matcher.joblib"
METRICS_PATH = ROOT / "reports" / "metrics.json"
ROWS_PATH = ROOT / "reports" / "test_rows.csv"
N_GROUPS = 400
TARGET_PRECISION = 0.98


def build_pairs(groups):
    X, y = [], []
    for g in groups:
        for r in g["rows"]:
            if r["is_duplicate"]:
                continue
            for t in g["transfers"]:
                X.append(vectorise(pair_features(r, t, g["members"])))
                y.append(int(r["true_transfer"] == t["id"]))
    return np.array(X), np.array(y)


def train_model(groups):
    X, y = build_pairs(groups)
    model = make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced", C=1.0, max_iter=2000))
    return model.fit(X, y)


def score_rows(groups, scorers):
    """One record per payment row: best transfer and score under each scorer, plus duplicate flags."""
    recs = []
    for g in groups:
        flagged = flag_duplicates(g["rows"])
        for r in g["rows"]:
            rec = {"group": g["seed"], "row_id": r["row_id"], "payer_text": r["payer_text"], "payee_text": r["payee_text"],
                   "amount_paise": r["amount_paise"], "true_transfer": r["true_transfer"], "is_dup": r["is_duplicate"],
                   "dup_type": r["dup_type"], "flagged_dup": r["row_id"] in flagged}
            feats = [(t["id"], pair_features(r, t, g["members"])) for t in g["transfers"]]
            for name, sc in scorers.items():
                if feats:
                    s = sorted(((sc(f), tid) for tid, f in feats), reverse=True)
                    rec[f"{name}_tid"], rec[f"{name}_score"] = s[0][1], s[0][0]
                else:
                    rec[f"{name}_tid"], rec[f"{name}_score"] = None, 0.0
            recs.append(rec)
    return pd.DataFrame(recs)


def match_metrics(df, name, t):
    """End-to-end metrics at threshold t. Rows flagged as duplicates are never auto-matched."""
    live = df[~df.flagged_dup]
    auto = live[live[f"{name}_score"] >= t]
    correct = auto[(auto.true_transfer.notna()) & (auto[f"{name}_tid"] == auto.true_transfer) & (~auto.is_dup)]
    related = df[(df.true_transfer.notna()) & (~df.is_dup)]
    unrelated = df[df.true_transfer.isna()]
    n_auto = len(auto)
    prec = len(correct) / n_auto if n_auto else 1.0
    rec = len(correct) / len(related) if len(related) else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    false_unrel = ((auto.true_transfer.isna()).sum()) / max(len(unrelated), 1)
    return {"threshold": float(t), "precision": float(prec), "recall": float(rec), "f1": float(f1),
            "unrelated_auto_matched": float(false_unrel), "auto_matched": int(n_auto)}


def tune_threshold(dev_df, name, target=TARGET_PRECISION):
    """Lowest threshold whose precision on the dev split meets the target (most recall at that safety level)."""
    best = None
    for t in np.round(np.arange(0.05, 1.0001, 0.01), 2):
        m = match_metrics(dev_df, name, t)
        if m["precision"] >= target and m["auto_matched"] > 0:
            return float(t)
        if best is None or m["precision"] > best[0]:
            best = (m["precision"], float(t))
    return best[1]


def dup_metrics(df):
    tp = int((df.flagged_dup & df.is_dup).sum())
    fp = int((df.flagged_dup & ~df.is_dup).sum())
    fn = int((~df.flagged_dup & df.is_dup).sum())
    return {"precision": tp / max(tp + fp, 1), "recall": tp / max(tp + fn, 1), "false_flags": fp,
            "missed": fn, "total_dups": int(df.is_dup.sum())}


def run(n_groups=N_GROUPS):
    groups = [make_group(s) for s in range(n_groups)]
    n_tr, n_dev = int(n_groups * 0.6), int(n_groups * 0.8)
    train, dev, test = groups[:n_tr], groups[n_tr:n_dev], groups[n_dev:]
    model = train_model(train)
    learned = LearnedScorer(model)
    scorers = {"exact": score_exact, "fuzzy": score_fuzzy, "learned": learned}
    dev_df, test_df = score_rows(dev, scorers), score_rows(test, scorers)

    metrics = {"n_groups": n_groups, "n_train": len(train), "n_dev": len(dev), "n_test": len(test),
               "n_test_rows": int(len(test_df)), "target_precision": TARGET_PRECISION, "matchers": {}, "curves": {}}
    for name in scorers:
        t = 0.99 if name == "exact" else tune_threshold(dev_df, name)
        metrics["matchers"][name] = match_metrics(test_df, name, t)
        grid = np.round(np.arange(0.05, 1.0001, 0.05), 2)
        metrics["curves"][name] = [match_metrics(test_df, name, g) for g in grid]
    metrics["duplicates"] = dup_metrics(test_df)
    lr = model.named_steps["logisticregression"]
    metrics["coefficients"] = dict(zip(FEATURES, [round(float(c), 3) for c in lr.coef_[0]]))

    MODEL_PATH.parent.mkdir(exist_ok=True)
    joblib.dump(model, MODEL_PATH)
    METRICS_PATH.write_text(json.dumps(metrics, indent=2))
    test_df.to_csv(ROWS_PATH, index=False)
    return metrics, test_df


if __name__ == "__main__":
    m, _ = run()
    print(f"test rows: {m['n_test_rows']}")
    for k, v in m["matchers"].items():
        print(k, {a: round(b, 3) for a, b in v.items()})
    print("duplicates", {a: round(b, 3) for a, b in m["duplicates"].items()})
