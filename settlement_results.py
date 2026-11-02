"""Exact-fixture settlement enrichment only. No fetching, models or prediction inputs."""
import math
import numbers


def count(value):
    """Only a genuine non-negative integer count, never a missing-value zero."""
    if isinstance(value, bool) or value is None or not isinstance(value, (numbers.Real, str)):
        return None
    try:
        number = float(value)
        return int(number) if math.isfinite(number) and number >= 0 and number.is_integer() else None
    except (ValueError, TypeError, OverflowError):
        return None


def key(row):
    import pandas as pd
    try:
        identity = tuple(row[k] for k in ('country', 'home', 'away'))
        if any(not isinstance(v, str) or not v.strip() for v in identity):
            return None
        date = pd.Timestamp(row['date'])
        return None if pd.isna(date) else (date.date().isoformat(), *identity)
    except (KeyError, TypeError, ValueError):
        return None


def goals(row):
    values = tuple(count(row.get(k)) for k in ('hg', 'ag'))
    return None if None in values else values


def merge(primary, archived):
    """Fill missing corner counts, never replace an existing goal/statistic result.

    Date, country and both teams must match exactly, with the same final goals.
    Duplicate/ambiguous identities or conflicting corner counts are not combined.
    The result is separate from the model-training frame.
    """
    import pandas as pd
    out = primary.copy() if primary is not None else pd.DataFrame()
    if archived is None or archived.empty:
        return out
    out = out.reset_index(drop=True)
    for name in ('hc', 'ac'):
        if name not in out.columns:
            out[name] = None
    index = {}
    for position, row in out.iterrows():
        identity = key(row)
        if identity is not None:
            index.setdefault(identity, []).append(position)
    grouped = {}
    for _, row in archived.iterrows():
        identity = key(row)
        if identity is not None and goals(row) is not None:
            grouped.setdefault(identity, []).append(row)
    additions = []
    for identity, rows in grouped.items():
        # Even identical duplicates are ambiguous fixture evidence, not a vote.
        if len(rows) != 1:
            continue
        evidence = rows[0]
        positions = index.get(identity, [])
        if not positions:
            additions.append(evidence.to_dict())
            continue
        if len(positions) != 1:
            continue
        position = positions[0]; original = out.loc[position]
        if goals(original) is None or goals(original) != goals(evidence):
            continue
        if any(count(original.get(k)) is not None and count(evidence.get(k)) is not None and
               count(original[k]) != count(evidence[k]) for k in ('hc', 'ac')):
            continue
        for name in ('hc', 'ac'):
            value = count(evidence.get(name))
            if count(original.get(name)) is None and value is not None:
                out.at[position, name] = value
    if additions:
        out = pd.concat([out, pd.DataFrame(additions)], ignore_index=True)
    return out
