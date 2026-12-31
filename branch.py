"""Inspect revision history and compare a draft to a temporary deletion."""

import re
from bisect import bisect_left
from collections import Counter
from math import sqrt

from alignment import bigrams, compare, normalize, segment


def _excerpt(text, length, keys=()):
    text = " ".join(str(text).split())
    if len(text) <= length:
        return text
    folded = text.casefold()
    pos = next((folded.find(k) for k in keys if k and k in folded), 0)
    start = min(max(0, pos - length // 3), len(text) - length + 2)
    end = start + length - 2
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def _overlap(a, b):
    common = a & b
    if not common:
        return 0.0, []
    # Cap the penalty for a short quote embedded in a long note.
    score = len(common) / sqrt(min(len(a), 24) * min(len(b), 30))
    return min(1.0, score), sorted(common)


def _level(comparisons, adjacent):
    if not comparisons:
        return 0
    latest = comparisons[0]["stats"]
    if adjacent:
        triad = (latest, adjacent, comparisons[1]["stats"])
        weakest = min(v["ordered"] for v in triad)
        if weakest >= 0.60 or (weakest >= 0.36 and min(v["form"] for v in triad) >= 0.80):
            return 2
        if weakest >= 0.32:
            return 1
    return int(latest["ordered"] >= 0.44 or latest["anywhere"] >= 0.65 or latest["form"] >= 0.76)


def _state(packet):
    history = packet.get("history") or []
    raw = history[-1]["text"] if history else ""
    lines = raw.splitlines()
    current = segment(lines)
    versions = []
    for item in reversed(history[:-1]):
        if item["text"].strip():
            versions.append((item["id"], segment(item["text"].splitlines())))
        if len(versions) == 3:
            break
    comparisons = [compare(previous, current) for _, previous in versions]
    adjacent = compare(versions[1][1], versions[0][1])["stats"] if len(versions) >= 2 else None
    grams = {i: bigrams(key) for i, line in enumerate(lines, 1) if (key := normalize(line))}
    return {
        "packet": packet,
        "raw": raw,
        "lines": lines,
        "grams": grams,
        "freq": Counter(g for group in grams.values() for g in group),
        "versions": versions,
        "comparisons": comparisons,
        "level": _level(comparisons, adjacent),
        "adjacent": adjacent,
    }


def _local(state, lo, hi):
    """Trace an inclusive line range back to matching passages in older drafts."""
    rows = []
    for (name, _), comp in zip(state["versions"], state["comparisons"]):
        def total(key):
            return sum(comp[key].get(n, 0) for n in range(lo, hi + 1))

        mass = total("mass") or 1
        old, new = comp["old_lines"], comp["new_lines"]
        a = bisect_left(new, lo)
        b = bisect_left(new, hi + 1)
        left = old[a - 1] if a else None
        right = old[b] if b < len(old) else None
        rows.append({
            "id": name,
            "ordered": round(total("in_order") / mass, 3),
            "anywhere": round(total("anywhere") / mass, 3),
            "bracket": [left, right] if left and right and left < right else None,
        })
    return rows


def _focus(state, lo, hi):
    if lo is None:
        return set()
    return {g for n in range(lo, hi + 1) for g in state["grams"].get(n, ())}


def _memory(state, lo=None, hi=None):
    """Link each note to overlapping later notes. The editor decides if it still applies."""
    packet = state["packet"]
    task = bigrams(normalize(packet.get("task", "")))
    queries = [
        ("selection", _focus(state, lo, hi), 1.5),
        ("task", task, 1.0),
        ("draft", set(state["freq"]), 0.36),
        ("context", bigrams(normalize(packet.get("context", ""))), 0.12),
    ]
    sources = []
    for ix, note in enumerate(packet.get("feedback", []), 1):
        parts = []
        for part in re.findall(r"[^。！？!?\r\n]+[。！？!?]*", note["text"]):
            grams = bigrams(normalize(part))
            if grams:
                parts.append((part.strip(), grams))
        sources.append((ix, note["id"], parts))

    result = []
    current = (len(sources) + 1, "current task", [(packet.get("task", ""), task)])
    for ix, source, parts in sources:
        row = dict(index=ix, id=source, excerpt="", state="empty", links=[], updates=[], relevance=0.0)
        result.append(row)
        if not parts:
            continue
        options = []
        for part, grams in parts:
            links, score, keys = [], 0.0, []
            for name, query, weight in queries:
                strength, common = _overlap(grams, query)
                if common:
                    keys.extend(common)
                    links.append(dict(source=name, shared=common[:5], strength=round(strength, 3)))
                    score += weight * strength
            options.append((score, part, grams, keys, links))
        score, part, grams, keys, links = max(options, key=lambda x: x[0])

        updates = []
        for newer, name, later in sources[ix:] + [current]:
            for phrase, next_grams in later:
                strength, common = _overlap(grams, next_grams)
                if strength >= 0.20 or len(common) >= 3:
                    updates.append(dict(index=newer, id=name, shared=common[:4],
                                        strength=round(strength, 3),
                                        excerpt=_excerpt(phrase, 54, common)))
        updates.sort(key=lambda u: (u["index"] <= len(sources), u["index"], u["strength"]),
                     reverse=True)
        names = {link["source"] for link in links}
        status = "no overlap"
        if updates:
            status = "check later wording"
        elif names & {"task", "selection"}:
            status = "check scope"
        elif "draft" in names:
            status = "draft match"
        elif "context" in names:
            status = "context only"
        row.update(excerpt=_excerpt(part, 85, keys), state=status, links=links,
                   updates=updates[:3], relevance=round(score, 3))
    return result


def _rank(state):
    packet = state["packet"]
    rows = list(state["grams"])
    queries = [("task", bigrams(normalize(packet.get("task", ""))), 1.0)]
    for i, msg in enumerate(reversed(packet.get("feedback", []))):
        queries.append((msg["id"], bigrams(normalize(msg["text"])), 0.9 / (1 + 0.10 * i)))

    candidates = []
    for k, lo in enumerate(rows):
        group = Counter()
        for width, hi in enumerate(rows[k:k + 3], 1):
            if hi - lo >= 6:
                break
            group.update(state["grams"][hi])
            grams = set(group)
            outside = {g for g in group if group[g] < state["freq"][g]}
            echo = len(outside) / (len(grams) + 2)
            left = state["grams"][rows[k - 1]] if k else set()
            right = state["grams"][rows[k + width]] if k + width < len(rows) else set()
            # Distinct matches on each side can indicate a missing transition after deletion.
            hinge = min(1.0, min(len(grams & (left - right)), len(grams & (right - left))) / 2)
            strength, source = max(
                ((weight * _overlap(grams, query)[0], name) for name, query, weight in queries),
                key=lambda x: x[0],
            )
            local = _local(state, lo, hi)
            repeated = sum(x["ordered"] for x in local[:2]) / 2
            gap = sum(1 - x["anywhere"] for x in local[:2] if x["bracket"]) / 2
            terms = {
                f"overlap with {source}": 0.42 * strength,
                "echo": 0.22 * echo,
                "transition": 0.12 * hinge,
                "recurrence": 0.16 * repeated,
                "changed gap": 0.16 * gap,
            }
            score = sum(terms.values()) / (1 + 0.15 * (width - 1))
            score *= min(1.0, len(grams) / 5)
            reasons = [name for name in sorted(terms, key=terms.get, reverse=True)
                       if terms[name] > 0.02][:2]
            candidates.append(dict(first=lo, last=hi, score=round(score, 4),
                                   reasons=reasons or ["weak overlap"],
                                   echo=round(echo, 3), local=local))

    ranked = []
    for candidate in sorted(candidates, key=lambda c: -c["score"]):
        if any(w["first"] <= candidate["last"] and candidate["first"] <= w["last"]
               for w in ranked):
            continue
        ranked.append(candidate)
        if len(ranked) == 8:
            break
    return ranked


def analyze(packet):
    """Compare the last draft against up to three preceding nonempty versions."""
    state = _state(packet)
    return {
        "line_count": len(state["lines"]),
        "level": state["level"],
        "comparisons": [dict(id=name, **comp["stats"])
                        for (name, _), comp in zip(state["versions"], state["comparisons"])],
        "prior_pair": state["adjacent"],
        "candidates": _rank(state),
        "memory": _memory(state),
    }


def _evidence(memory):
    valid = [r for r in memory if r["excerpt"]]
    if not valid:
        return "No feedback available."
    selected = sorted((r for r in valid if r["relevance"]),
                      key=lambda r: (r["relevance"], r["index"]), reverse=True)[:2]
    if valid[-1] not in selected:
        selected.append(valid[-1])
    parts = []
    for row in selected:
        entry = f'{_excerpt(row["id"], 14)} [{row["state"]}] {_excerpt(row["excerpt"], 40)}'
        if row["updates"] and row["updates"][0]["index"] <= len(memory):
            update = row["updates"][0]
            entry += f' -> {_excerpt(update["id"], 14)} {_excerpt(update["excerpt"], 32)}'
        parts.append(entry)
    return "\n".join(parts)


def _coverage(comparisons):
    if not comparisons:
        return "No earlier draft."
    return "Coverage in order, newest first: " + ", ".join(
        f'{item["ordered"]:.0%}' for item in comparisons
    )


def preview(packet):
    report = analyze(packet)
    if not report["line_count"]:
        return "Empty draft."
    rows = [f'{report["line_count"]} lines. Exploration level {report["level"]}.',
            _coverage(report["comparisons"])]
    for c in report["candidates"][:3]:
        rows.append(f'{c["first"]}-{c["last"]}  ' + _excerpt(", ".join(c["reasons"]), 33))
    rows.append(_evidence(report["memory"])[:265])
    return "\n".join(rows)


def _splice(state, lo, hi):
    # Preserve line endings and blank lines at the cut.
    raw = state["raw"].splitlines(keepends=True)
    text = "".join(raw[:lo - 1] + raw[hi:])
    rows = text.splitlines()
    a, b = max(0, lo - 3), min(len(rows), lo + 1)
    if not any(v.strip() for v in rows[a:lo - 1]):
        while a and not rows[a].strip():
            a -= 1
    if not any(v.strip() for v in rows[lo - 1:b]):
        while b < len(rows) and not rows[b - 1].strip():
            b += 1
    left = "↵".join(rows[a:lo - 1])
    right = "↵".join(rows[lo - 1:b])
    before = ("…" if len(left) > 72 else "") + left[-72:] if lo > 1 else "[start]"
    after = right[:72] + ("…" if len(right) > 72 else "") if hi < len(raw) else "[end]"
    return text, before + " [cut] " + after


def _survivors(state, lo, hi):
    grams = _focus(state, lo, hi)
    keep = [(i, g & grams) for i, g in state["grams"].items()
            if not lo <= i <= hi and g & grams]
    if not keep:
        return "No other line has matching bigrams."
    i, shared = max(keep, key=lambda x: (len(x[1]), -abs(x[0] - lo)))
    return f'Check line {i} for the same function ({", ".join(sorted(shared)[:3])}).'


_ROUTES = (
    "Compare the smallest edit with deleting the passage.",
    "Try shifting who carries the information or when it appears.",
    "Try moving the function elsewhere, then try a different causal sequence.",
)


def deletion(packet, first, last):
    """Temporarily remove a range of lines numbered from one, inclusive."""
    state = _state(packet)
    n = len(state["lines"])
    if type(first) is not int or type(last) is not int or not 1 <= first <= last <= n:
        raise ValueError(f"Expected line numbers 1 <= first <= last <= {n}")
    text, seam = _splice(state, first, last)
    local = _local(state, first, last)
    level = state["level"]
    if len(local) >= 2 and all(row["ordered"] >= 0.70 for row in local[:2]):
        level = max(1, level)
    return {
        "elided": text,
        "seam": seam,
        "comparisons": local,
        "level": level,
        "overlap": _survivors(state, first, last),
        "memory": _memory(state, first, last),
    }


def challenge(packet, first, last):
    report = deletion(packet, first, last)
    return "\n".join([
        f"Lines {first}-{last} removed. {report['seam']}",
        report["overlap"],
        _evidence(report["memory"])[:300],
        _coverage(report["comparisons"]),
        f'Exploration level {report["level"]}. ' + _ROUTES[report["level"]],
        "Compare what survives the cut against the latest request and earlier feedback.",
    ])
