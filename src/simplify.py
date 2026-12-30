"""Debt simplification: greedily match the biggest creditor with the biggest debtor."""


def simplify(balances: dict):
    """balances: {user: net paise} where + means the group owes the user. Returns [(from_user, to_user, paise)]."""
    if sum(balances.values()) != 0:
        raise ValueError("Balances must sum to zero")
    cred = {u: b for u, b in balances.items() if b > 0}
    debt = {u: -b for u, b in balances.items() if b < 0}
    plan = []
    while cred and debt:
        c = max(cred, key=lambda u: (cred[u], -u))       # biggest creditor, ties -> smaller id
        d = max(debt, key=lambda u: (debt[u], -u))
        amt = min(cred[c], debt[d])
        plan.append((d, c, amt))
        cred[c] -= amt
        debt[d] -= amt
        if cred[c] == 0:
            del cred[c]
        if debt[d] == 0:
            del debt[d]
    return plan
