"""Synthetic trips and messy UPI logs with ground-truth labels (which expected transfer each payment settles)."""
import random
from datetime import datetime, timedelta

from .simplify import simplify
from .splits import split_equal

FIRST = ["Aarav", "Diya", "Kabir", "Meera", "Rohan", "Ananya", "Vihaan", "Isha", "Arjun", "Saanvi", "Dev", "Nisha",
         "Karan", "Priya", "Rahul", "Sneha", "Aditya", "Pooja", "Tara", "Neel"]
LAST = ["Mehta", "Shah", "Nair", "Iyer", "Desai", "Kulkarni", "Joshi", "Rao", "Gupta", "Singh", "Verma", "Sharma",
        "Patel", "Menon", "Bose", "Reddy"]
HANDLES = ["okaxis", "okhdfcbank", "oksbi", "ybl", "paytm", "okicici"]
MERCHANTS = ["SWIGGY", "ZOMATO", "BLUE TOKAI CAFE", "UBER INDIA", "RELIANCE SMART", "BOOKMYSHOW"]
CATEGORIES = ["stay", "food", "transport", "activities", "groceries"]
EXPENSE_NAMES = {"stay": "Villa booking", "food": "Dinner", "transport": "Cab", "activities": "Water sports",
                 "groceries": "Groceries"}


def make_vpa(name, rng):
    f, l = name.lower().split()
    return f"{f}.{l}@{rng.choice(HANDLES)}" if rng.random() < 0.7 else f"{f}{rng.randint(1,99)}@{rng.choice(HANDLES)}"


def name_variant(name, vpa, rng):
    """How a payer/payee might appear in a messy UPI export."""
    f, l = name.split()
    r = rng.random()
    if r < 0.30:
        return name
    if r < 0.40:
        return name.upper()
    if r < 0.52:
        return f"{f} {l[0]}"
    if r < 0.62:
        return f"{f[0]} {l}"
    if r < 0.70:
        return f
    if r < 0.82:
        return vpa
    if r < 0.92:                                    # typo: drop or swap a character
        s = list(name)
        i = rng.randrange(1, len(s) - 1)
        if rng.random() < 0.5:
            del s[i]
        else:
            s[i], s[i + 1] = s[i + 1], s[i]
        return "".join(s)
    if r < 0.97:
        return f"{l} {f}"
    return f"Mr {name}"


def make_group(seed, n_members=None, n_expenses=None):
    rng = random.Random(seed)
    n = n_members or rng.randint(4, 6)
    names, used = [], set()
    while len(names) < n:
        if names and rng.random() < 0.25:                        # confusable teammates: shared first or last name
            base = rng.choice(names).split()
            nm = f"{base[0]} {rng.choice(LAST)}" if rng.random() < 0.5 else f"{rng.choice(FIRST)} {base[1]}"
        else:
            nm = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        if nm not in used:
            used.add(nm)
            names.append(nm)
    members = {i + 1: {"id": i + 1, "name": nm, "vpa": make_vpa(nm, rng)} for i, nm in enumerate(names)}
    ids = list(members)

    # expenses -> net balances -> expected transfers
    net = {u: 0 for u in ids}
    exps = []
    for _ in range(n_expenses or rng.randint(8, 14)):
        cat = rng.choice(CATEGORIES)
        amt = rng.randint(300, 15000) * 100 + (rng.randint(0, 99) if rng.random() < 0.4 else 0)
        paid_by = rng.choice(ids)
        parts = rng.sample(ids, rng.randint(2, n))
        shares = split_equal(amt, parts)
        net[paid_by] += amt
        for u, s in shares.items():
            net[u] -= s
        exps.append({"paid_by": paid_by, "amount_paise": amt, "participants": parts, "category": cat,
                     "description": EXPENSE_NAMES[cat], "split_type": "equal"})
    transfers = [{"id": i, "from_user": f, "to_user": t, "amount_paise": a} for i, (f, t, a) in enumerate(simplify(net))]

    # messy UPI log
    t0 = datetime(2026, 12, 1, 9, 0) + timedelta(days=rng.randint(0, 20))
    rows, counter = [], [0]

    def new_row(payer_txt, payee_txt, amt, when, note, true_tid, dup=False, dup_type=None, utr=None):
        counter[0] += 1
        return {"row_id": counter[0], "payer_text": payer_txt, "payee_text": payee_txt, "amount_paise": int(amt),
                "utr_ref": utr or f"{rng.randint(10**11, 10**12 - 1)}", "timestamp": when, "note": note,
                "true_transfer": true_tid, "is_duplicate": dup, "dup_type": dup_type}

    outsider = None
    if rng.random() < 0.25:                                       # an outsider with a confusable name
        b = rng.choice(names).split()
        outsider = {"name": f"{b[0]} {rng.choice(LAST)}", "vpa": make_vpa(f"{b[0]} X", rng)}

    for tr in transfers:
        fu, tu = members[tr["from_user"]], members[tr["to_user"]]
        roll = rng.random()
        if roll < 0.15:
            continue                                              # not paid yet
        when = t0 + timedelta(hours=rng.randint(1, 72))
        if roll < 0.28:                                           # paid in two parts
            frac = rng.choice([0.5, 0.6, 0.4])
            p1 = int(tr["amount_paise"] * frac)
            p2 = tr["amount_paise"] - p1
            gap = timedelta(minutes=rng.randint(1, 4)) if rng.random() < 0.25 else timedelta(hours=rng.randint(2, 48))
            parts = [(p1, when), (p2, when + gap)]
        else:
            r = rng.random()
            a = tr["amount_paise"]
            if r < 0.55:
                pass                                              # exact
            elif r < 0.85:
                a = int(round(a / 100)) * 100                     # rounded to a whole rupee
            elif r < 0.95:
                a = a + rng.choice([-1, 1]) * rng.randint(5, 200) * 100   # off by a few rupees
            else:
                a = int(round(a / 1000)) * 1000                   # rounded to the nearest 10 rupees
            parts = [(max(a, 100), when)]
        for amt, w in parts:
            payer = name_variant(fu["name"], fu["vpa"], rng)
            payee = name_variant(tu["name"], tu["vpa"], rng)
            note = rng.choice(["goa trip", "settle up", "trip split", "", "", "dinner", "thanks!", "money"])
            rows.append(new_row(payer, payee, amt, w, note, tr["id"]))

    # unrelated payments (not part of the settlement)
    for _ in range(rng.randint(1, 3)):
        kind = rng.random()
        w = t0 + timedelta(hours=rng.randint(0, 96))
        a = rng.randint(50, 900) * 100
        mem = rng.choice(list(members.values()))
        if kind < 0.4:
            rows.append(new_row(name_variant(mem["name"], mem["vpa"], rng), rng.choice(MERCHANTS), a, w, "", None))
        elif kind < 0.8:
            other = rng.choice([m for m in members.values() if m["id"] != mem["id"]])
            rows.append(new_row(name_variant(mem["name"], mem["vpa"], rng), name_variant(other["name"], other["vpa"], rng),
                                rng.randint(20, 400) * 100, w, rng.choice(["chai", "snacks", "cab share"]), None))
        elif outsider:
            rows.append(new_row(outsider["name"], name_variant(mem["name"], mem["vpa"], rng), a, w, "", None))

    # duplicates: exact re-sends (same UTR) and retries (new UTR, same details seconds later)
    for r in list(rows):
        x = rng.random()
        if x < 0.10:
            rows.append(new_row(r["payer_text"], r["payee_text"], r["amount_paise"], r["timestamp"], r["note"],
                                r["true_transfer"], True, "same_utr", utr=r["utr_ref"]))
        elif x < 0.16:
            rows.append(new_row(r["payer_text"], r["payee_text"], r["amount_paise"],
                                r["timestamp"] + timedelta(seconds=rng.randint(20, 300)), r["note"], r["true_transfer"],
                                True, "retry"))
    rows.sort(key=lambda r: (r["timestamp"], r["row_id"]))
    return {"seed": seed, "members": members, "expenses": exps, "transfers": transfers, "rows": rows}


if __name__ == "__main__":
    g = make_group(1)
    print({k: v["name"] for k, v in g["members"].items()})
    print(g["transfers"])
    for r in g["rows"][:6]:
        print(r["payer_text"], "->", r["payee_text"], r["amount_paise"], r["true_transfer"], r["dup_type"])
