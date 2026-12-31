"""Pair passages by lexical overlap, with and without preserving order."""

import re
import unicodedata
from bisect import bisect_left
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from math import sqrt
from typing import NamedTuple


def normalize(text):
    folded = unicodedata.normalize("NFKC", text).casefold()
    return "".join(c for c in folded if c.isalnum())


def bigrams(text):
    if len(text) < 2:
        return {text} if text else set()
    return {text[i:i + 2] for i in range(len(text) - 1)}


class Passage(NamedTuple):
    line: int
    text: str
    grams: set[str]
    weight: float


def segment(lines):
    """Keep line numbers stable when splitting long passages in a Chinese script."""
    passages, shape, speakers = [], [], {}
    for line_no, raw in enumerate(lines, 1):
        line = unicodedata.normalize("NFKC", raw.strip())
        tag = re.match(r"^([^:。!?,，]{1,12}):", line)
        role = ""
        if tag:
            role = str(speakers.setdefault(tag[1], len(speakers) + 1))
        elif re.match(r"^(?:[-*#•]|[（(]?[0-9]+[.)、])", line):
            role = "*"

        for j, match in enumerate(re.finditer(r"[^。!?;…]+[。!?;…]*", line)):
            part = match[0].strip()
            text = normalize(part)
            if not text:
                continue
            for start in range(0, len(text), 96):
                chunk = text[start:start + 96]
                weight = sqrt(min(len(chunk), 64))
                passages.append(Passage(line_no, chunk, bigrams(chunk), weight))
            ending = part[-1] if part[-1] in "!?…;" else "."
            shape.append((role if j == 0 else "", ending, min(len(text) // 12, 3)))
    return passages, shape


def _candidates(old, new):
    postings = defaultdict(list)
    for i, passage in enumerate(old):
        for gram in passage.grams:
            postings[gram].append(i)

    for j, current in enumerate(new):
        counts = Counter()
        for gram in current.grams:
            rows = postings.get(gram, ())
            if len(rows) > 128:
                # Approximate very frequent matches near the same relative position.
                k = bisect_left(rows, j * len(old) / len(new))
                rows = rows[max(0, k - 48):k + 48]
            counts.update(rows)

        # Descending i keeps the current j from extending a chain it just created.
        for i in sorted(counts, reverse=True):
            previous = old[i]
            if current.text == previous.text:
                yield i, j, 1.0
            elif min(len(current.text), len(previous.text)) > 3:
                dice = 2 * counts[i] / (len(current.grams) + len(previous.grams))
                if dice >= 0.40:
                    yield i, j, dice


def compare(earlier, later):
    """Find a maximum-weight increasing chain among candidate matches."""
    old, old_shape = earlier
    new, new_shape = later
    best_old = [0.0] * len(old)
    best_new = [0.0] * len(new)

    # Fenwick entries store the best score and a pointer into the traceback.
    tree = [(0.0, -1)] * (len(old) + 1)
    trace = []

    def prefix(end):
        best = (0.0, -1)
        while end:
            best = max(best, tree[end])
            end -= end & -end
        return best

    for i, j, similarity in _candidates(old, new):
        best_old[i] = max(best_old[i], similarity)
        best_new[j] = max(best_new[j], similarity)
        score, parent = prefix(i)
        score += similarity * min(old[i].weight, new[j].weight)
        k = i + 1
        if score <= tree[k][0]:
            continue
        node = (score, len(trace))
        trace.append((i, j, similarity, parent))
        while k <= len(old):
            tree[k] = max(tree[k], node)
            k += k & -k

    best, index = prefix(len(old))
    pairs = []
    while index >= 0:
        i, j, similarity, index = trace[index]
        pairs.append((i, j, similarity))
    pairs.reverse()

    mass, in_order, anywhere = Counter(), Counter(), Counter()
    for p, similarity in zip(new, best_new):
        mass[p.line] += p.weight
        anywhere[p.line] += p.weight * similarity
    for _, j, similarity in pairs:
        in_order[new[j].line] += new[j].weight * similarity

    # A list of identical short cues gives little evidence about pacing.
    form = 0.0
    if all(len(s) >= 5 and len(set(s)) >= 3 for s in (old_shape, new_shape)):
        form = SequenceMatcher(None, old_shape, new_shape).ratio()

    total = sum(p.weight for p in old) + sum(p.weight for p in new)
    lexical = sum(p.weight * v for p, v in zip(old, best_old))
    lexical += sum(p.weight * v for p, v in zip(new, best_new))
    return {
        "stats": {
            "ordered": round(2 * best / (total or 1), 3),
            "anywhere": round(lexical / (total or 1), 3),
            "form": round(form, 3),
            "pairs": len(pairs),
        },
        "mass": mass,
        "in_order": in_order,
        "anywhere": anywhere,
        "old_lines": [old[i].line for i, _, _ in pairs],
        "new_lines": [new[j].line for _, j, _ in pairs],
    }
