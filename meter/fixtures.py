"""Fixed packet captures and independent expected values for the two policy histories."""

from typing import NamedTuple


# Log entry format: event ID, packet sequence, receipt time in ms, payload.
# The four hand-counted totals are delivered, retries, late events, late-only sequences.
LOGS = {
    "mixed": ("6-3-101-a/2-1-101-x/3-1-100-y/4-1-0-y/6-3-101-a/7-3-102-b/5-2-9-a/4-1-0-y", 2, 1, 3, 1),
    "repeat": ("3-1-100-a/1-1-90-a/2-1-92-a/1-1-90-a/4-2-99-a/5-3-100-b", 3, 2, 0, 0),
    "full": ("1-1-100-a/2-2-0-a/3-3-1-b", 3, 0, 0, 0),
    "twin": ("3-2-9-a/2-1-100-a/1-1-100-a/4-3-40-a", 3, 1, 0, 0),
    "old": ("1-1-101-x/2-1-100-a/3-2-100-a/4-3-99-a", 3, 0, 1, 0),
    "many": ("1-1-101-a/2-1-102-b/3-1-101-x/4-1-103-y/5-2-101-c/6-3-105-z", 0, 0, 6, 3),
    "late": ("1-1-101-a/2-1-102-a/1-1-101-a", 0, 0, 2, 1),
    "gap": ("8-2-100-a/5-1-1-a/5-1-1-a", 2, 0, 0, 0),
    "id": ("1-1-101-a/1-1-102-a", -1, -1, -1, -1),
    "seq": ("1-1-100-a/2-1-100-x", -1, -1, -1, -1),
    "cross": ("1-1-100-a/1-1-101-a", -1, -1, -1, -1),
    "one": ("1-1-1-z", 1, 0, 0, 0),
    "none": ("", 0, 0, 0, 0),
}


class Run(NamedTuple):
    board: str
    firmware: str
    log: str
    original: str = "+"
    reviews: str = "+a/-b"
    minimum: int = 65
    expected: int = 3
    name: str = "u"

    def encode(self):
        return ",".join((self.name, self.board, self.firmware, str(self.expected),
                         str(self.minimum), self.original, self.reviews, LOGS[self.log][0]))


def expected(run, history, revision, version):
    x, y = run.board == "X", run.board == "Y"
    blue, green = run.firmware == "blue", run.firmware == "green"
    _, packets, retries, events, sequences = LOGS[run.log]
    i = revision - 1
    if history == 0:
        by_sequence = (x, x, x or green, False, x and blue)[i]
        cap = (None, 1 if blue else None, 1 if blue else None,
               1 if blue and not x else None, 0 if blue and not x else None)[i]
        fallback = (x, x and blue, False, green, green and version == "stage")[i]
        strict = (False, x, x and not blue, x and not blue, x and not blue)[i]
        live = revision == 5 and blue
    else:
        by_sequence = (green, y and green, y and green, y, y and blue)[i]
        cap = (None, 1 if y else None, 1 if y else None,
               0 if y and not blue else None, None)[i]
        fallback = (green, green, False, y and blue, y and blue and version == "stage")[i]
        strict = (False, green, y, False, y and green)[i]
        live = revision == 5 and green and not y

    late = sequences if by_sequence else events
    limit_ok = cap is None or (retries if history == 0 else late) <= cap
    minimum = int(version) if version.isdigit() else run.minimum
    n = run.expected
    ready = packets >= 0 and limit_ok and 100 * packets >= n * minimum
    shown = -1 if packets < 0 else (200 * packets + n) // (2 * n)

    # An absent review can fall back for a demo. Invalid reviews remain invalid.
    reviews = {s[1:]: s[0] for s in run.reviews.split("/") if s}
    status = {"v1": run.original, **reviews}.get(version)
    release = run.original == "+" and (not strict or status == "+") and (not live or ready)
    if status is None and fallback:
        graded = [v for v in reviews.values() if v in "+-"]
        if graded:
            status = graded[-1 if history == 0 else 0]
    demo = run.original in "+-" and status == "+"
    return {"A": (packets, retries, late), "B": (shown, ready), "C": (demo,), "D": (release,)}


class Probe(NamedTuple):
    op: str
    version: str
    runs: tuple[Run, ...]
    firmware: str = ""

    def encode(self):
        header = [self.op, self.version]
        if self.op == "E":
            header.append(self.firmware)
        return " ".join(header + [run.encode() for run in self.runs])

    def answer(self, history, revision):
        if self.op != "E":
            values = expected(self.runs[0], history, revision, self.version)[self.op]
        else:
            unique = {r.name: r for r in self.runs if r.firmware == self.firmware}.values()
            results = [expected(r, history, revision, self.version) for r in unique]
            values = (sum(r.original == "+" for r in unique),
                      sum(r.original in "+-" for r in unique),
                      sum(q["C"][0] for q in results), sum(q["D"][0] for q in results))
        return ",".join(map(str, values)).lower()


def probes():
    # Probe IDs stay fixed across revisions and histories.
    for h, f in [
        ("X", "blue"), ("X", "green"), ("X", "other"), ("Y", "blue"), ("Y", "green"),
        ("Y", "other"), ("x", "green"), ("Y", "Blue"), ("Z", "blue"), ("Z", "Green")
    ]:
        for log in ("old", "late", "many", "mixed"):
            yield Probe("A", "_", (Run(h, f, log),))
        for log, cut in [("old", 100), ("late", 0), ("mixed", 66),
                         ("twin", 100), ("repeat", 99), ("many", 0)]:
            yield Probe("B", str(cut), (Run(h, f, log),))
        for orig, reviews, version in [
            ("+", "!x/+z/-a/?w", "stage"), ("-", "?z/-v9/+a/!b", "stage"),
            ("+", "+a", "other"), ("+", "+Z", "Stage"), ("+", "+x", "stage"),
            ("+", "+a/!stage/+c", "stage"), ("+", "+x/-stage/+y", "stage"),
            ("+", "-z/+stage/-a", "stage"), ("+", "?stage/+later", "stage"),
            ("+", "", "stage"), ("-", "+v2", "v1"), ("!", "+a", "a"), ("?", "+a", "stage")
        ]:
            yield Probe("C", version, (Run(h, f, "none", orig, reviews),))
        for log, orig, reviews, version, minimum in [
            ("full", "+", "+a", "stage", 100), ("full", "+", "-a", "a", 65),
            ("full", "+", "!a", "a", 65), ("none", "+", "+a", "a", 1),
            ("mixed", "+", "+a", "a", 67), ("mixed", "+", "+a", "a", 66),
            ("repeat", "+", "+a", "v1", 100), ("full", "-", "+a", "a", 100),
            ("seq", "+", "+a", "a", 0), ("full", "?", "+a", "a", 65),
            ("full", "+", "-a", "v1", 100)
        ]:
            yield Probe("D", version, (Run(h, f, log, orig, reviews, minimum),))

    for h, f in [("X", "blue"), ("Y", "green")]:
        for key in ("id", "cross", "seq", "none", "gap", "twin"):
            yield Probe("A", "_", (Run(h, f, key),))
            yield Probe("B", "0", (Run(h, f, key),))
        for n, cut in [(8, 13), (8, 12), (2147483647, 100), (2147483647, 2), (3, 34)]:
            yield Probe("B", str(cut), (Run(h, f, "one", expected=n),))

    rows = tuple(
        Run(h, f, log, orig, reviews, 67, name=str(i) + f)
        for f in ("blue", "green", "other")
        for i, (h, log, orig, reviews) in enumerate([
            ("X", "mixed", "+", "+a/-z"), ("Y", "repeat", "+", "-a/+z"),
            ("Z", "none", "+", "-stage"), ("Y", "none", "-", "+a"),
            ("X", "mixed", "-", "+a"), ("X", "seq", "?", "+stage"),
            ("Y", "full", "!", "+a"), ("X", "full", "+", "+a"),
            ("Y", "mixed", "+", "+a"), ("Y", "none", "+", "+stage")
        ])
    )
    for firmware in ("blue", "green", "other", "missing"):
        for version in ("stage", "other", "v1", "a"):
            yield Probe("E", version, rows + rows[::-1] + rows[:2], firmware)
    yield Probe("E", "v1", (), "blue")
