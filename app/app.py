"""SettleLedger Lite: an immutable group-expense ledger + fuzzy UPI reconciliation workbench.
Run: streamlit run app/app.py   (Does not move real money. Synthetic data only.)"""
import json
import sys
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import joblib
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import evaluate as EV  # noqa: E402
from src import ledger as L  # noqa: E402
from src.matcher import LearnedScorer, classify_rows, score_exact, score_fuzzy  # noqa: E402
from src.money import format_paise as fp, parse_rupees_to_paise  # noqa: E402
from src.splits import remainder_receivers, split_equal, split_exact, split_percent  # noqa: E402
from src.synth import CATEGORIES, make_group  # noqa: E402

GREEN, RED, GREY = "#00A884", "#D63031", "#B2BEC3"
DEMO_SEED = 1995
st.set_page_config(page_title="SettleLedger Lite", page_icon="🧾", layout="wide")


# ---------------- cached evaluation / model ----------------
@st.cache_resource(show_spinner="Training matcher (first run only, ~10 seconds)...")
def get_matcher_assets():
    if not (EV.MODEL_PATH.exists() and EV.METRICS_PATH.exists() and EV.ROWS_PATH.exists()):
        EV.run()
    return joblib.load(EV.MODEL_PATH), json.loads(EV.METRICS_PATH.read_text()), pd.read_csv(EV.ROWS_PATH)


model, metrics, test_rows = get_matcher_assets()
SCORERS = {"Learned (logistic regression)": ("learned", LearnedScorer(model)), "Fuzzy rule": ("fuzzy", score_fuzzy),
           "Exact baseline": ("exact", score_exact)}


# ---------------- session / demo setup ----------------
def new_demo():
    path = str(Path(tempfile.mkdtemp()) / "settleledger.db")
    L.init_db(path)
    g = make_group(DEMO_SEED, n_members=5, n_expenses=10)
    gid, ids = L.create_group(path, "Goa Trip", [(m["name"], m["vpa"]) for m in g["members"].values()])
    for i, e in enumerate(g["expenses"]):
        L.add_expense(path, gid, e["paid_by"], e["amount_paise"], "equal", e["participants"], e["description"],
                      e["category"], idempotency_key=f"seed-{i}")
    st.session_state.update(db=path, gid=gid, log_rows=g["rows"], form_key=str(uuid.uuid4()), imported=None,
                            break_log=[])


if "db" not in st.session_state:
    new_demo()
db, gid = st.session_state.db, st.session_state.gid
U = L.users(db, gid)
name = lambda uid: U[uid]["name"] if uid in U else f"user {uid}"
bal = L.balances(db, gid)

# ---------------- header ----------------
top = st.columns([3, 1.3, 1.3])
top[0].title("🧾 SettleLedger Lite")
if top[1].button("🔄 Reset Goa Trip demo"):
    new_demo()
    st.rerun()
ok = bal["ledger_sum_paise"] == 0
top[2].metric("Ledger sum", fp(bal["ledger_sum_paise"]), "invariant OK ✅" if ok else "BROKEN ❌", delta_color="off")
st.caption("An append-only expense ledger in integer paise, with fuzzy reconciliation of messy UPI logs. "
           "**Does not move real money. All data is synthetic.**")

tabs = st.tabs(["🏖️ Overview", "➕ Add expense", "📥 Import UPI", "💥 Break it", "📒 Audit ledger", "🔬 Matcher lab", "📈 Insights"])

# ---------------- Overview ----------------
with tabs[0]:
    c1, c2 = st.columns(2)
    nets = pd.DataFrame([{"person": name(u), "paise": v, "label": fp(v)} for u, v in bal["net"].items()])
    fig = px.bar(nets, x="paise", y="person", orientation="h", text="label",
                 color=nets.paise.apply(lambda v: "is owed" if v > 0 else ("owes" if v < 0 else "settled")),
                 color_discrete_map={"is owed": GREEN, "owes": RED, "settled": GREY})
    fig.update_layout(title="Net balance (+ is owed, − owes)", showlegend=True, height=340, xaxis_title=None,
                      yaxis_title=None, legend_title=None)
    c1.plotly_chart(fig, width="stretch")
    c2.subheader("Who pays whom")
    if not bal["plan"]:
        c2.success("All settled! 🎉")
    for f_, t_, a in bal["plan"]:
        link = f"upi://pay?pa={quote(U[t_]['upi_vpa'])}&pn={quote(name(t_))}&am={a/100:.2f}&cu=INR"
        c2.markdown(f"**{name(f_)}** → **{name(t_)}**: **{fp(a)}**  \n<small>simulated link: `{link}`</small>",
                    unsafe_allow_html=True)
    c2.caption("Greedy simplification: biggest creditor is matched with biggest debtor. Fast and good for small groups, "
               "though the true minimum number of transfers is NP-hard.")
    st.markdown("#### Expenses")
    ex = pd.DataFrame(L.expenses(db, gid))
    if not ex.empty:
        ex["paid_by"] = ex.paid_by.map(name)
        ex["amount"] = ex.amount_paise.map(fp)
        ex["status"] = ex.reversed_by_id.map(lambda x: "reversed" if pd.notna(x) else "active")
        st.dataframe(ex[["id", "description", "category", "paid_by", "amount", "split_type", "status"]], width="stretch",
                     hide_index=True)

# ---------------- Add expense ----------------
with tabs[1]:
    st.subheader("Add an expense")
    a, b = st.columns(2)
    payer = a.selectbox("Paid by", list(U), format_func=name)
    amt_txt = a.text_input("Amount (₹)", "1000.00")
    desc = a.text_input("Description", "Dinner")
    cat = a.selectbox("Category", CATEGORIES)
    split_type = b.radio("Split", ["equal", "exact", "percent"], horizontal=True)
    parts = b.multiselect("Participants", list(U), default=list(U), format_func=name)
    try:
        amount = parse_rupees_to_paise(amt_txt)
        shares, err = None, None
        if not parts:
            err = "Pick at least one participant"
        elif split_type == "equal":
            shares = split_equal(amount, parts)
            payload = parts
        elif split_type == "exact":
            vals = {u: b.text_input(f"{name(u)} pays (₹)", f"{amount/100/len(parts):.2f}", key=f"ex{u}") for u in parts}
            payload = {u: parse_rupees_to_paise(v) for u, v in vals.items()}
            shares = split_exact(amount, payload)
        else:
            pc = {u: b.number_input(f"{name(u)} %", 0.0, 100.0, round(100 / len(parts), 2), 0.01, key=f"pc{u}") for u in parts}
            payload = pc
            shares = split_percent(amount, pc)
    except ValueError as e:
        shares, err = None, str(e)
    if err:
        st.error(err)
    if shares:
        extra = set(remainder_receivers(amount, parts)) if split_type == "equal" else set()
        prev = pd.DataFrame([{"person": name(u), "share": fp(s), "note": "+₹0.01 remainder" if u in extra else ""}
                             for u, s in sorted(shares.items())])
        st.markdown(f"**Live preview** (shares sum to exactly {fp(sum(shares.values()))})")
        st.dataframe(prev, hide_index=True, width="stretch")
        if st.button("Add expense", type="primary"):
            res = L.add_expense(db, gid, payer, amount, split_type, payload, desc, cat, idempotency_key=st.session_state.form_key)
            if res.ok:
                st.success(f"Saved (HTTP {res['status']}{', replayed from idempotency store' if res['replayed'] else ''}).")
                st.session_state.form_key = str(uuid.uuid4())
                st.rerun()
            else:
                st.error(f"{res['status']}: {res['body']}")
    st.caption("The form carries an Idempotency-Key. Double-clicking Submit replays the saved response instead of adding a second bill.")

# ---------------- Import UPI ----------------
with tabs[2]:
    st.subheader("Reconcile a messy UPI log")
    mname = st.selectbox("Matcher", list(SCORERS), help="Compare these in the Matcher lab tab.")
    key, scorer = SCORERS[mname]
    tuned = metrics["matchers"][key]["threshold"]
    c1, c2 = st.columns(2)
    hi = c1.slider("Auto-match threshold", 0.05, 1.0, float(tuned), 0.01,
                   help="Score needed to auto-match. Default is tuned on a dev split for 98% precision.")
    up = c2.file_uploader("…or upload your own CSV (payer, payee, amount, utr, timestamp, note)", type="csv")
    st.caption("Sample log: 12 messy rows (nicknames, typos, UPI IDs, partial payments, duplicates, unrelated payments).")
    if st.button("Import UPI log", type="primary"):
        if up:
            d = pd.read_csv(up)
            rows = [{"row_id": i + 1, "payer_text": r["payer"], "payee_text": r["payee"],
                     "amount_paise": parse_rupees_to_paise(r["amount"]), "utr_ref": str(r["utr"]),
                     "timestamp": pd.to_datetime(r["timestamp"]).to_pydatetime(), "note": str(r.get("note", ""))}
                    for i, r in d.iterrows()]
        else:
            rows = st.session_state.log_rows
        plan = [{"id": i, "from_user": f_, "to_user": t_, "amount_paise": a} for i, (f_, t_, a) in enumerate(bal["plan"])]
        if not plan:
            st.warning("Nothing is outstanding, so there is nothing to match against.")
        else:
            cls = classify_rows(rows, plan, U, scorer, hi=hi)
            to_insert = []
            for r in cls:
                if r["status"] == "duplicate":
                    continue
                t = next((p for p in plan if p["id"] == r["best_transfer"]), None)
                to_insert.append({"payer_text": r["payer_text"], "payee_text": r["payee_text"], "amount_paise": r["amount_paise"],
                                  "utr_ref": r["utr_ref"], "status": r["status"], "score": round(r["score"], 3),
                                  "from_user": t["from_user"] if t else None, "to_user": t["to_user"] if t else None})
            inserted, skipped = L.insert_upi_rows(db, gid, to_insert)
            st.session_state.imported = {"auto": sum(r["status"] == "auto_matched" for r in cls),
                                         "review": sum(r["status"] == "needs_review" for r in cls),
                                         "dup": sum(r["status"] == "duplicate" for r in cls), "skipped": skipped}
    imp = st.session_state.imported
    if imp:
        m = st.columns(4)
        m[0].metric("auto_matched", imp["auto"])
        m[1].metric("needs_review", imp["review"])
        m[2].metric("duplicate (flagged)", imp["dup"])
        m[3].metric("already imported (UTR)", imp["skipped"])

    pay = L.upi_payments(db, gid)
    pending = [p for p in pay if p["status"] in ("auto_matched", "needs_review")]
    if pending:
        st.markdown("#### Review queue")
        if st.button("✅ Confirm all auto-matched"):
            for p in [p for p in pending if p["status"] == "auto_matched" and p["from_user"]]:
                out = min(-L.balances(db, gid)["net"][p["from_user"]], L.balances(db, gid)["net"][p["to_user"]], p["amount_paise"])
                if out > 0:
                    r = L.post_settlement(db, gid, p["from_user"], p["to_user"], out, p["id"], f"upi-{p['id']}")
                    if r.ok:
                        L.update_upi_payment(db, p["id"], status="settled")
            st.rerun()
        for p in pending:
            with st.expander(f"{p['payer_text']} → {p['payee_text']} · {fp(p['amount_paise'])} · {p['status']} "
                             f"(score {p['score']})"):
                ids_ = list(U)
                fi = ids_.index(p["from_user"]) if p["from_user"] in ids_ else 0
                ti = ids_.index(p["to_user"]) if p["to_user"] in ids_ else 1
                f_sel = st.selectbox("Payer", ids_, index=fi, format_func=name, key=f"f{p['id']}")
                t_sel = st.selectbox("Payee", ids_, index=ti, format_func=name, key=f"t{p['id']}")
                net = L.balances(db, gid)["net"]
                out = max(0, min(-net[f_sel], net[t_sel], p["amount_paise"]))
                st.write(f"Preview: {name(f_sel)} {fp(net[f_sel])} → {fp(net[f_sel] + out)}, "
                         f"{name(t_sel)} {fp(net[t_sel])} → {fp(net[t_sel] - out)} (settles {fp(out)}"
                         f"{', capped at what is outstanding' if out < p['amount_paise'] else ''})")
                if st.button("Confirm settlement", key=f"c{p['id']}", disabled=out == 0):
                    r = L.post_settlement(db, gid, f_sel, t_sel, out, p["id"], f"upi-{p['id']}-{f_sel}-{t_sel}")
                    if r.ok:
                        L.update_upi_payment(db, p["id"], status="settled")
                        st.rerun()
                    st.error(r["body"])
    if pay:
        st.markdown("#### All imported payments")
        st.dataframe(pd.DataFrame(pay).assign(amount=lambda d: d.amount_paise.map(fp))[
            ["id", "payer_text", "payee_text", "amount", "utr_ref", "status", "score"]], width="stretch", hide_index=True)

# ---------------- Break it ----------------
with tabs[3]:
    st.subheader("Try to break it")
    st.caption("Each button fires real calls at the ledger. Every protection below is enforced by the code, not the UI.")
    a, b, c, d = st.columns(4)
    base = lambda amt: dict(path=db, group_id=gid, paid_by=list(U)[0], amount_paise=amt, split_type="equal",
                            participants=list(U), description="Break-it test")
    if a.button("1) Double-tap submit"):
        k = str(uuid.uuid4())
        r1, r2 = L.add_expense(idempotency_key=k, **base(25000)), L.add_expense(idempotency_key=k, **base(25000))
        st.session_state.break_log = [("Double-tap: same key, same body", [r1["status"], r2["status"]],
                                       f"second call replayed={r2['replayed']}; only one expense was added")]
    if b.button("2) Reuse key, change amount"):
        k = str(uuid.uuid4())
        r1, r2 = L.add_expense(idempotency_key=k, **base(25000)), L.add_expense(idempotency_key=k, **base(99900))
        st.session_state.break_log = [("Same key, different amount", [r1["status"], r2["status"]], r2["body"]["error"])]
    if c.button("3) Re-import same log"):
        key_, scorer_ = SCORERS["Learned (logistic regression)"]
        plan = [{"id": i, "from_user": f_, "to_user": t_, "amount_paise": a_} for i, (f_, t_, a_) in enumerate(bal["plan"])]
        rows = [r for r in classify_rows(st.session_state.log_rows, plan, U, scorer_) if r["status"] != "duplicate"]
        recs = [{"payer_text": r["payer_text"], "payee_text": r["payee_text"], "amount_paise": r["amount_paise"],
                 "utr_ref": r["utr_ref"], "status": "needs_review", "score": 0} for r in rows]
        _, s1 = L.insert_upi_rows(db, gid, recs)
        _, s2 = L.insert_upi_rows(db, gid, recs)
        st.session_state.break_log = [("Import the same file twice", [f"skipped {s1}", f"skipped {s2}"],
                                       "UNIQUE(group_id, utr_ref) blocks re-imports: the second pass inserted nothing new")]
    if d.button("4) Race: 8 simultaneous settles"):
        plan = bal["plan"]
        if not plan:
            st.warning("Nothing outstanding. Reset the demo.")
        else:
            f_, t_, amt = plan[0]
            res = []
            ts = [threading.Thread(target=lambda i=i: res.append(L.post_settlement(db, gid, f_, t_, amt, 0, f"race-{uuid.uuid4()}")["status"]))
                  for i in range(8)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            st.session_state.break_log = [(f"8 threads settle {name(f_)} → {name(t_)} {fp(amt)} at once",
                                           sorted(res), "Exactly one succeeds (201); the rest are rejected (409) because the "
                                                        "debt is already cleared. The write lock serialises them.")]
    for title, codes, msg in st.session_state.break_log:
        st.markdown(f"**{title}** → `{codes}`")
        st.info(msg)
        st.success(f"Ledger sum after the attack: {fp(L.balances(db, gid)['ledger_sum_paise'])}")

# ---------------- Audit ----------------
with tabs[4]:
    st.subheader("Immutable audit ledger")
    who = st.selectbox("Filter by person", [None] + list(U), format_func=lambda u: "Everyone" if u is None else name(u))
    ent = pd.DataFrame(L.audit(db, gid, who))
    if not ent.empty:
        ent["person"] = ent.user_id.map(name)
        ent["delta"] = ent.delta_paise.map(fp)
        st.dataframe(ent[["id", "entry_type", "ref_id", "person", "delta", "created_at"]], width="stretch", hide_index=True)
    st.markdown("#### Reverse a bill")
    active = [e for e in L.expenses(db, gid) if not e["reversed_by_id"]]
    if active:
        pick = st.selectbox("Expense", active, format_func=lambda e: f"#{e['id']} {e['description']} · {fp(e['amount_paise'])}")
        if st.button("Reverse (append negated entries)"):
            r = L.reverse_expense(db, gid, pick["id"], idempotency_key=f"rev-{pick['id']}")
            st.success("Reversed. Original rows are untouched; offsetting rows were appended.") if r.ok else st.error(r["body"])
            st.rerun()

# ---------------- Matcher lab ----------------
with tabs[5]:
    st.subheader("How good is the UPI matcher?")
    st.caption(f"{metrics['n_groups']} synthetic trips (train {metrics['n_train']} / dev {metrics['n_dev']} / test {metrics['n_test']}); "
               f"{metrics['n_test_rows']} test payments. Thresholds are tuned on dev to reach {metrics['target_precision']:.0%} "
               "precision, then scored on test.")
    tbl = pd.DataFrame(metrics["matchers"]).T.rename(index={"exact": "Exact baseline", "fuzzy": "Fuzzy rule", "learned": "Learned (LogReg)"})
    st.dataframe(tbl[["threshold", "precision", "recall", "f1", "unrelated_auto_matched"]].style.format(
        {"threshold": "{:.2f}", "precision": "{:.1%}", "recall": "{:.1%}", "f1": "{:.3f}", "unrelated_auto_matched": "{:.1%}"}),
        width="stretch")
    fig = go.Figure()
    for k, lab, col in [("exact", "Exact baseline", GREY), ("fuzzy", "Fuzzy rule", "#FDCB6E"), ("learned", "Learned (LogReg)", GREEN)]:
        cv = pd.DataFrame(metrics["curves"][k])
        fig.add_scatter(x=cv.recall, y=cv.precision, mode="lines+markers", name=lab, line_color=col)
    fig.update_layout(title="Precision vs recall of auto-matching (test set)", xaxis_title="Recall (share of real payments auto-matched)",
                      yaxis_title="Precision (auto-matches that are right)", yaxis_tickformat=".0%", xaxis_tickformat=".0%")
    st.plotly_chart(fig, width="stretch")

    st.markdown("#### Explore a threshold")
    mk = st.selectbox("Matcher", ["learned", "fuzzy", "exact"], key="mlab")
    tt = st.slider("Threshold", 0.05, 1.0, float(metrics["matchers"][mk]["threshold"]), 0.01, key="mlab_t")
    mm = EV.match_metrics(test_rows, mk, tt)
    cc = st.columns(4)
    cc[0].metric("Precision", f"{mm['precision']:.1%}")
    cc[1].metric("Recall", f"{mm['recall']:.1%}")
    cc[2].metric("Auto-matched", mm["auto_matched"])
    cc[3].metric("Unrelated wrongly matched", f"{mm['unrelated_auto_matched']:.1%}")
    live = test_rows[~test_rows.flagged_dup]
    auto = live[live[f"{mk}_score"] >= tt]
    wrong = auto[(auto.true_transfer.isna()) | (auto[f"{mk}_tid"] != auto.true_transfer) | auto.is_dup]
    missed = test_rows[(test_rows.true_transfer.notna()) & (~test_rows.is_dup) & ~test_rows.row_id.isin(auto.row_id) |
                       (test_rows.true_transfer.notna() & ~test_rows.is_dup & test_rows.flagged_dup)]
    e1, e2 = st.columns(2)
    e1.markdown(f"**Wrong auto-matches ({len(wrong)})**")
    e1.dataframe(wrong[["payer_text", "payee_text", "amount_paise", "true_transfer", f"{mk}_score"]].head(25), hide_index=True, width="stretch")
    e2.markdown(f"**Real payments not auto-matched ({len(missed)})**")
    e2.dataframe(missed[["payer_text", "payee_text", "amount_paise", f"{mk}_score"]].head(25), hide_index=True, width="stretch")

    dm = metrics["duplicates"]
    st.markdown(f"**Duplicate detection:** precision {dm['precision']:.1%}, recall {dm['recall']:.1%} "
                f"({dm['total_dups']} duplicates; {dm['false_flags']} genuine payments wrongly flagged, e.g. two equal partial payments minutes apart).")
    co = pd.Series(metrics["coefficients"]).sort_values()
    st.plotly_chart(px.bar(co, orientation="h", title="What the learned matcher pays attention to (coefficients)",
                           color_discrete_sequence=[GREEN]).update_layout(showlegend=False, xaxis_title=None, yaxis_title=None),
                    width="stretch")

# ---------------- Insights ----------------
with tabs[6]:
    st.subheader("Group insights")
    ex = pd.DataFrame([e for e in L.expenses(db, gid) if not e["reversed_by_id"]])
    if ex.empty:
        st.info("No active expenses.")
    else:
        a, b = st.columns(2)
        a.plotly_chart(px.pie(ex, names="category", values="amount_paise", hole=0.5, title="Spend by category"), width="stretch")
        paid = ex.groupby("paid_by").amount_paise.sum()
        ent = pd.DataFrame(L.audit(db, gid))
        share = -ent[(ent.entry_type == "expense") & (ent.delta_paise < 0)].groupby("user_id").delta_paise.sum()
        comp = pd.DataFrame({"Paid": paid, "Fair share": share}).fillna(0)
        comp.index = comp.index.map(name)
        comp = comp.reset_index(names="person").melt(id_vars="person", var_name="what", value_name="paise")
        b.plotly_chart(px.bar(comp, x="person", y="paise", color="what", barmode="group", title="Paid vs fair share (paise)",
                              color_discrete_sequence=[GREEN, GREY]), width="stretch")
    pay = pd.DataFrame(L.upi_payments(db, gid))
    if not pay.empty:
        st.plotly_chart(px.bar(pay.status.value_counts().reset_index(), x="status", y="count", title="Imported payments by status",
                               color_discrete_sequence=[GREEN]), width="stretch")

st.divider()
st.caption("Built with Python, SQLite, scikit-learn, Plotly and Streamlit. Synthetic data only; no real money moves.")
