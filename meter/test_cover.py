import unittest
from itertools import combinations

from cover import minimum, disjoint_rows, optima


class CoverTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(minimum([set(), set()]), ())

    def test_every_family_on_three_probes(self):
        # An independent exhaustive search also checks deterministic tie breaking.
        suites = [s for n in range(4) for s in combinations(range(3), n)]
        for mask in range(128):
            rows = [set(s) for i, s in enumerate(suites[1:]) if mask >> i & 1]
            expected = next(s for s in suites if all(r.intersection(s) for r in rows))
            self.assertEqual(minimum(rows), expected)

    def test_enumerate_duplicate_columns(self):
        rows = [{0, 1}, {2, 3}, {2, 3}, {0, 1, 2, 3}]
        witnesses = list(disjoint_rows(rows))
        self.assertEqual(len(witnesses), len(minimum(rows)))
        self.assertEqual(sorted(tuple(sorted(x)) for x in optima(rows, witnesses)),
                         [(0, 2), (0, 3), (1, 2), (1, 3)])


if __name__ == "__main__":
    unittest.main()
