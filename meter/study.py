"""Run with Python 3.10+ and JDK 17+: python -B study.py"""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from cover import minimum, disjoint_rows, optima
from fixtures import probes


def simulate():
    cases = list(probes())
    requests = "".join(case.encode() + "\n" for case in cases)
    with TemporaryDirectory() as build:
        source = Path(__file__).resolve().with_name("Meter.java")
        subprocess.run(["javac", "--release", "17", "-d", build, str(source)], check=True)
        result = subprocess.run(["java", "-cp", build, "Meter"], input=requests,
                                text=True, stdout=subprocess.PIPE, check=True)

    # Each row of failures is the set of probe IDs distinguishing a single
    # stale-method variant from the current specification.
    failures = [[set() for _ in range(5 * 15)] for _ in range(2)]
    for i, (case, line) in enumerate(zip(cases, result.stdout.splitlines(), strict=True)):
        values = line.split()
        if len(values) != 160:
            raise ValueError(f"Unexpected output size for probe {i}")
        for history in range(2):
            for step in range(5):
                offset = (5 * history + step) * 16
                expected = case.answer(history, step + 1)
                if values[offset] != expected:
                    raise ValueError(f"Reference failed on probe {i}, history {history}, step {step}")
                for mask in range(1, 16):
                    if values[offset + mask] != expected:
                        failures[history][step * 15 + mask - 1].add(i)
    return failures


def detected(rows, suite):
    return sum(not suite.isdisjoint(row) for row in rows)


def main():
    train, test = simulate()
    selected = minimum(train)
    witnesses = list(disjoint_rows(train))
    if len(witnesses) != len(selected):
        raise ValueError("No matching lower bound for this suite")
    print(f"{len(list(probes()))} probes, {len(train) + len(test)} stale variants")
    print("Selected IDs:", *selected)
    print("Lower bound:", len(witnesses), "pairwise disjoint failure sets")
    for label, rows in [("Fit", train), ("Transfer", test)]:
        print(f"{label}: {detected(rows, set(selected))}/{sum(map(bool, rows))} detectable variants")

    # Explore tie sensitivity only after scoring the frozen selection.
    scores = [detected(test, suite) for suite in optima(train, witnesses)]
    print(f"Transfer across {len(scores)} minimum suites: {min(scores)} to {max(scores)}")


if __name__ == "__main__":
    main()
