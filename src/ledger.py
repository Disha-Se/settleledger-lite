"""Immutable ledger on SQLite.

Rules (same as a production design):
- integer paise only; positive delta = the group owes the user, negative = the user owes the group
- every expense / settlement writes ledger_entries whose deltas SUM TO ZERO
- nothing is deleted: mistakes are fixed by appending reversal entries
- POSTs are idempotent via an Idempotency-Key (same key + same body replays; same key + different body -> 409)
- writers are serialised with BEGIN IMMEDIATE, so simultaneous settlements cannot race
"""
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .simplify import simplify
from .splits import split_equal, split_exact, split_percent

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, upi_vpa TEXT);
CREATE TABLE IF NOT EXISTS groups(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS group_members(group_id INTEGER, user_id INTEGER, PRIMARY KEY(group_id, user_id));
CREATE TABLE IF NOT EXISTS expenses(
    id INTEGER PRIMARY KEY, group_id INTEGER, paid_by INTEGER, amount_paise INTEGER CHECK(amount_paise > 0),
    split_type TEXT, description TEXT, category TEXT, created_at TEXT, reversed_by_id INTEGER);
CREATE TABLE IF NOT EXISTS ledger_entries(
    id INTEGER PRIMARY KEY, group_id INTEGER, ref_id INTEGER, user_id INTEGER, delta_paise INTEGER,
    entry_type TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS upi_payments(
    id INTEGER PRIMARY KEY, group_id INTEGER, payer_text TEXT, payee_text TEXT, from_user INTEGER, to_user INTEGER,
    amount_paise INTEGER, utr_ref TEXT, status TEXT, score REAL, created_at TEXT,
    UNIQUE(group_id, utr_ref));
CREATE TABLE IF NOT EXISTS idempotency_keys(key TEXT PRIMARY KEY, request_hash TEXT, status_code INTEGER, response_json TEXT);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path):
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)   # we manage transactions ourselves
    conn.row_factory = sqlite3.Row
    return conn


def init_db(path):
    conn = connect(path)
    conn.executescript(SCHEMA)
    conn.close()


@contextmanager
def write_tx(path):
    """One writer at a time. BEGIN IMMEDIATE takes the write lock up front (like SELECT ... FOR UPDATE)."""
    conn = connect(path)
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


class Result(dict):
    """status: HTTP-like code; body: dict; replayed: True if served from the idempotency store."""
    @property
    def ok(self):
        return 200 <= self["status"] < 300


def _hash(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def _idempotent(path, key, body, fn):
    if not key:
        return Result(status=400, body={"error": "Idempotency-Key is required"}, replayed=False)
    h = _hash(body)
    with write_tx(path) as conn:
        row = conn.execute("SELECT * FROM idempotency_keys WHERE key=?", (key,)).fetchone()
        if row:
            if row["request_hash"] == h:
                return Result(status=row["status_code"], body=json.loads(row["response_json"]), replayed=True)
            return Result(status=409, body={"error": "Idempotency-Key reused with a different request body"}, replayed=False)
        status, resp = fn(conn)
        if status < 500:
            conn.execute("INSERT INTO idempotency_keys VALUES(?,?,?,?)", (key, h, status, json.dumps(resp, default=str)))
        return Result(status=status, body=resp, replayed=False)


# ------------------------- reads -------------------------
def balances(path, group_id):
    conn = connect(path)
    try:
        rows = conn.execute("SELECT user_id, SUM(delta_paise) b FROM ledger_entries WHERE group_id=? GROUP BY user_id",
                            (group_id,)).fetchall()
        members = [r["user_id"] for r in conn.execute("SELECT user_id FROM group_members WHERE group_id=?", (group_id,))]
        total = conn.execute("SELECT COALESCE(SUM(delta_paise),0) s FROM ledger_entries WHERE group_id=?", (group_id,)).fetchone()["s"]
    finally:
        conn.close()
    net = {u: 0 for u in members}
    net.update({r["user_id"]: r["b"] for r in rows})
    return {"net": net, "plan": simplify(net), "ledger_sum_paise": total}


def users(path, group_id):
    conn = connect(path)
    try:
        return {r["id"]: dict(r) for r in conn.execute(
            "SELECT u.* FROM users u JOIN group_members m ON m.user_id=u.id WHERE m.group_id=? ORDER BY u.id", (group_id,))}
    finally:
        conn.close()


def audit(path, group_id, user_id=None):
    conn = connect(path)
    try:
        q = "SELECT * FROM ledger_entries WHERE group_id=?" + (" AND user_id=?" if user_id else "") + " ORDER BY id"
        args = (group_id, user_id) if user_id else (group_id,)
        return [dict(r) for r in conn.execute(q, args)]
    finally:
        conn.close()


def expenses(path, group_id):
    conn = connect(path)
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM expenses WHERE group_id=? ORDER BY id", (group_id,))]
    finally:
        conn.close()


# ------------------------- writes -------------------------
def create_group(path, name, members):
    """members: list of (name, upi_vpa). Returns (group_id, {name: user_id})."""
    with write_tx(path) as conn:
        gid = conn.execute("INSERT INTO groups(name) VALUES(?)", (name,)).lastrowid
        ids = {}
        for n, vpa in members:
            uid = conn.execute("INSERT INTO users(name, upi_vpa) VALUES(?,?)", (n, vpa)).lastrowid
            conn.execute("INSERT INTO group_members VALUES(?,?)", (gid, uid))
            ids[n] = uid
    return gid, ids


def _compute_shares(amount, split_type, participants):
    if split_type == "equal":
        return split_equal(amount, participants)
    if split_type == "exact":
        return split_exact(amount, participants)
    if split_type == "percent":
        return split_percent(amount, participants)
    raise ValueError(f"Unknown split type {split_type}")


def add_expense(path, group_id, paid_by, amount_paise, split_type, participants, description="", category="other",
                idempotency_key=None):
    """participants: list of user ids (equal) or {user_id: exact paise | percent}."""
    body = {"group_id": group_id, "paid_by": paid_by, "amount_paise": amount_paise, "split_type": split_type,
            "participants": participants if isinstance(participants, list) else {str(k): v for k, v in participants.items()},
            "description": description, "category": category}

    def run(conn):
        try:
            shares = _compute_shares(amount_paise, split_type, participants)
        except ValueError as e:
            return 422, {"error": str(e)}
        eid = conn.execute("INSERT INTO expenses(group_id,paid_by,amount_paise,split_type,description,category,created_at) "
                           "VALUES(?,?,?,?,?,?,?)", (group_id, paid_by, amount_paise, split_type, description, category, now())).lastrowid
        entries = [(paid_by, amount_paise)] + [(u, -s) for u, s in shares.items()]
        assert sum(d for _, d in entries) == 0            # zero-sum invariant
        for u, d in entries:
            conn.execute("INSERT INTO ledger_entries(group_id,ref_id,user_id,delta_paise,entry_type,created_at) "
                         "VALUES(?,?,?,?,?,?)", (group_id, eid, u, d, "expense", now()))
        return 201, {"expense_id": eid, "shares": {str(k): v for k, v in shares.items()}}

    return _idempotent(path, idempotency_key, body, run)


def reverse_expense(path, group_id, expense_id, idempotency_key=None):
    body = {"group_id": group_id, "expense_id": expense_id}

    def run(conn):
        e = conn.execute("SELECT * FROM expenses WHERE id=? AND group_id=?", (expense_id, group_id)).fetchone()
        if not e:
            return 404, {"error": "Expense not found"}
        if e["reversed_by_id"]:
            return 409, {"error": "Expense already reversed"}
        rows = conn.execute("SELECT * FROM ledger_entries WHERE ref_id=? AND entry_type='expense' AND group_id=?",
                            (expense_id, group_id)).fetchall()
        for r in rows:       # append negated entries; never edit or delete the originals
            conn.execute("INSERT INTO ledger_entries(group_id,ref_id,user_id,delta_paise,entry_type,created_at) "
                         "VALUES(?,?,?,?,?,?)", (group_id, expense_id, r["user_id"], -r["delta_paise"], "expense_reversal", now()))
        conn.execute("UPDATE expenses SET reversed_by_id=? WHERE id=?", (expense_id, expense_id))
        return 200, {"reversed": expense_id}

    return _idempotent(path, idempotency_key, body, run)


def post_settlement(path, group_id, from_user, to_user, amount_paise, ref_id=0, idempotency_key=None):
    """from_user (who owes) pays to_user (who is owed). Rejects overpayment, checked under the write lock."""
    body = {"group_id": group_id, "from_user": from_user, "to_user": to_user, "amount_paise": amount_paise, "ref_id": ref_id}

    def run(conn):
        def bal(u):
            return conn.execute("SELECT COALESCE(SUM(delta_paise),0) s FROM ledger_entries WHERE group_id=? AND user_id=?",
                                (group_id, u)).fetchone()["s"]
        if amount_paise <= 0:
            return 422, {"error": "Amount must be positive"}
        owed_by_payer, owed_to_payee = -bal(from_user), bal(to_user)
        outstanding = min(owed_by_payer, owed_to_payee)
        if amount_paise > outstanding:
            return 409, {"error": f"Settlement exceeds what is outstanding ({max(outstanding,0)} paise)"}
        conn.execute("INSERT INTO ledger_entries(group_id,ref_id,user_id,delta_paise,entry_type,created_at) VALUES(?,?,?,?,?,?)",
                     (group_id, ref_id, from_user, amount_paise, "settlement", now()))
        conn.execute("INSERT INTO ledger_entries(group_id,ref_id,user_id,delta_paise,entry_type,created_at) VALUES(?,?,?,?,?,?)",
                     (group_id, ref_id, to_user, -amount_paise, "settlement", now()))
        return 201, {"settled_paise": amount_paise}

    return _idempotent(path, idempotency_key, body, run)


def insert_upi_rows(path, group_id, rows):
    """rows: list of dicts(payer_text, payee_text, from_user, to_user, amount_paise, utr_ref, status, score).
    UNIQUE(group_id, utr_ref) makes re-importing the same file harmless: duplicates are skipped and counted."""
    inserted, skipped = [], 0
    with write_tx(path) as conn:
        for r in rows:
            try:
                pid = conn.execute(
                    "INSERT INTO upi_payments(group_id,payer_text,payee_text,from_user,to_user,amount_paise,utr_ref,status,score,created_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (group_id, r["payer_text"], r["payee_text"], r.get("from_user"), r.get("to_user"), r["amount_paise"],
                     r["utr_ref"], r["status"], r.get("score"), now())).lastrowid
                inserted.append(pid)
            except sqlite3.IntegrityError:
                skipped += 1
    return inserted, skipped


def upi_payments(path, group_id):
    conn = connect(path)
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM upi_payments WHERE group_id=? ORDER BY id", (group_id,))]
    finally:
        conn.close()


def update_upi_payment(path, payment_id, **fields):
    allowed = {"status", "from_user", "to_user"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    with write_tx(path) as conn:
        conn.execute(f"UPDATE upi_payments SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), payment_id))
