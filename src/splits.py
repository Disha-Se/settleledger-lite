"""Pure split math. Deterministic: the same inputs always give the same paise, and shares always sum exactly."""


def split_equal(amount_paise: int, user_ids):
    ids = sorted(user_ids)
    if not ids:
        raise ValueError("Need at least one participant")
    base, rem = divmod(amount_paise, len(ids))
    # the first `rem` users (sorted by id) get +1 paise
    return {u: base + (1 if i < rem else 0) for i, u in enumerate(ids)}


def split_exact(amount_paise: int, shares: dict):
    if sum(shares.values()) != amount_paise:
        raise ValueError(f"Exact shares add up to {sum(shares.values())} paise, expected {amount_paise}")
    if any(v < 0 for v in shares.values()):
        raise ValueError("Shares cannot be negative")
    return dict(shares)


def split_percent(amount_paise: int, percents: dict):
    """percents: {user: percent as a number, e.g. 33.33}. Must total 100. Uses the largest-remainder method."""
    bp = {u: round(float(p) * 100) for u, p in percents.items()}          # basis points (1% = 100)
    if sum(bp.values()) != 10000:
        raise ValueError(f"Percentages add up to {sum(bp.values())/100:.2f}%, expected 100%")
    exact = {u: amount_paise * b for u, b in bp.items()}                    # scaled by 10000
    floor = {u: v // 10000 for u, v in exact.items()}
    leftover = amount_paise - sum(floor.values())
    # largest fractional remainder first; ties broken by user id for determinism
    order = sorted(exact, key=lambda u: (-(exact[u] % 10000), u))
    for u in order[:leftover]:
        floor[u] += 1
    return floor


def remainder_receivers(amount_paise: int, user_ids):
    """For an equal split: the users who receive the extra paise (shown in the live preview)."""
    shares = split_equal(amount_paise, user_ids)
    base = amount_paise // len(shares)
    return [u for u, v in sorted(shares.items()) if v > base]
