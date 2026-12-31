"""Score one run against held-out editorial decisions.

Pass a JSON array on stdin or as a file. Each item describes one draft.
A one in 'wanted' means keep. A one in 'present' means the feature survived.
Example: [{"wanted": [1, 0], "present": [1, 1], "valid": true}]
"""

import argparse
import json
import sys


def score(cases):
    hits = [0, 0]
    totals = [0, 0]
    exact = mixed = exact_mixed = count = 0
    for case in cases:
        wanted = case["wanted"]
        present = case["present"]
        valid = case.get("valid", True)
        if not wanted or len(wanted) != len(present):
            raise ValueError("Each case needs matching, nonempty decision lists.")
        if type(valid) is not bool or any(v not in (0, 1) for v in [*wanted, *present]):
            raise ValueError("Use binary decisions and a boolean validity flag.")

        # An invalid submission cannot earn credit by omitting everything.
        complete = valid
        for target, observed in zip(wanted, present):
            correct = valid and target == observed
            totals[int(target)] += 1
            hits[int(target)] += correct
            complete &= correct
        count += 1
        exact += complete
        if len(set(wanted)) == 2:
            mixed += 1
            exact_mixed += complete

    balanced = None
    if all(totals):
        balanced = round(50 * sum(h / n for h, n in zip(hits, totals)), 3)
    return {
        "keep": [hits[1], totals[1]],
        "drop": [hits[0], totals[0]],
        "balanced_percent": balanced,
        "whole": [exact, count],
        "mixed": [exact_mixed, mixed],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", nargs="?", type=argparse.FileType("r", encoding="utf-8-sig"), default=sys.stdin)
    args = parser.parse_args()
    try:
        print(json.dumps(score(json.load(args.file)), indent=2))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(str(exc))
