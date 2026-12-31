"""Minimum hitting sets on finite collections of failed probe IDs."""

from functools import cache
from itertools import product


def minimum(failures):
    """Return the lexicographically first smallest suite for detectable failures."""
    rows = sorted({tuple(sorted(set(row))) for row in failures if row})
    masks = {}
    for i, row in enumerate(rows):
        for probe in row:
            masks[probe] = masks.get(probe, 0) | (1 << i)

    # Equal columns are interchangeable. Keep the smaller ID for tie breaking.
    representative = {}
    for probe in sorted(masks):
        representative.setdefault(masks[probe], probe)
    choices = [tuple(p for p in row if representative[masks[p]] == p) for row in rows]

    @cache
    def solve(remaining):
        if not remaining:
            return ()
        target = min((row for i, row in enumerate(choices) if remaining >> i & 1), key=len)
        candidates = (
            tuple(sorted((p,) + solve(remaining & ~masks[p]))) for p in target
        )
        return min(candidates, key=lambda suite: (len(suite), suite))

    return solve((1 << len(rows)) - 1)


def disjoint_rows(failures):
    """Each disjoint failure row requires a separate probe."""
    used = set()
    for row in sorted(failures, key=len):
        if row and used.isdisjoint(row):
            used.update(row)
            yield row


def optima(failures, witnesses):
    """When the lower bound is tight, pick exactly one probe from each witness."""
    for suite in product(*witnesses):
        chosen = set(suite)
        if all(not row or not chosen.isdisjoint(row) for row in failures):
            yield chosen
