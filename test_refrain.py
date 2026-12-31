import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import branch
from evaluate import score
from reconsider import from_project, inspect


def packet(*drafts, notes=(), task="", context=""):
    def entries(texts, prefix):
        return [dict(id=f"{prefix}{k}", text=text) for k, text in enumerate(texts, 1)]

    return dict(task=task, feedback=entries(notes, "u"), context=context,
                history=entries(drafts, "v"))


class RevisionTests(unittest.TestCase):
    lines = ["沙漠面积增长", "深海压力变小", "北极冰盖消融",
             "地磁方向偏移", "层云高度上升", "火山熔岩凝固"]
    base = "\n".join(lines)

    def test_cut_preserves_mixed_line_endings(self):
        draft = packet("A\r\n\r\nB\nC\rD\u2028\n\nE")
        result = branch.deletion(draft, 3, 5)
        self.assertEqual(result["elided"], "A\r\n\r\n\n\nE")
        self.assertIn("A", result["seam"])
        self.assertIn("E", result["seam"])
        self.assertNotIn("D", result["seam"])
        self.assertEqual(branch.deletion(draft, 1, 8)["elided"], "")

    def test_bounds(self):
        self.assertEqual(branch.analyze(packet())["line_count"], 0)
        for first, last in [(0, 1), (1, 4), (2, 1), (True, 1), (1, 1.1)]:
            with self.assertRaises(ValueError):
                branch.challenge(packet("a\n\nb"), first, last)
        self.assertIn("[start] [cut] [end]", branch.challenge(packet("a"), 1, 1))

    def test_levels(self):
        drafts = [self.base, self.base.replace("增长", "增加"), self.base.replace("熔岩", "岩浆")]
        for level in range(3):
            data = packet(*drafts[:level + 1])
            self.assertEqual(branch.analyze(data)["level"], level)
            self.assertEqual(branch.deletion(data, 5, 5)["level"], level)
        self.assertEqual(branch.analyze(packet(self.base, "奶油打发\n加糖\n倒入模具"))["level"], 0)

    def test_reversed_lines(self):
        data = packet(self.base, "\n".join(reversed(self.lines)))
        stats = branch.analyze(data)["comparisons"][0]
        self.assertEqual(stats["anywhere"], 1)
        self.assertLess(stats["ordered"], 0.2)
        self.assertEqual(stats["pairs"], 1)

    def test_repeated_line_matches_once(self):
        single = self.lines[0]
        repeated = "\n".join([single] * 6)
        for drafts in [(single, repeated), (repeated, single)]:
            stats = branch.analyze(packet(*drafts))["comparisons"][0]
            self.assertEqual(stats["pairs"], 1)
            self.assertLess(stats["ordered"], 0.30)

    def test_unmatched_gap(self):
        data = packet(self.base, self.base.replace(self.lines[2], "高压闸门关闭"))
        local = branch.deletion(data, 3, 3)["comparisons"][0]
        self.assertEqual(local["ordered"], 0)
        self.assertEqual(local["bracket"], [2, 4])

    def test_feedback_scope(self):
        data = packet(self.base, notes=["页码为红色。北极冰盖标为蓝色。",
                                      "北极冰盖标为灰色。", "附录略去。", "换个方案！"],
                      task="重排北极冰盖的读数。", context="附录另页。")
        report = branch.analyze(data)
        self.assertEqual(report["candidates"][0]["first"], 3)
        self.assertEqual(report["memory"][0]["updates"][0]["id"], "u2")
        self.assertEqual(report["memory"][2]["state"], "context only")
        self.assertEqual(report["memory"][3]["state"], "no overlap")
        detail = branch.challenge(data, 3, 3)
        for term in ("蓝色", "灰色", "换个方案"):
            self.assertIn(term, detail)
        self.assertNotIn("页码", detail)

    def test_repeatable_without_mutation(self):
        draft = "\n".join([v * 30 for v in self.lines])
        data = packet(draft, draft, draft, notes=[draft] * 5, task=draft)
        snapshot = json.dumps(data)
        self.assertLess(len(branch.preview(data)), 550)
        self.assertLess(len(branch.challenge(data, 3, 4)), 950)
        self.assertEqual(branch.analyze(data), branch.analyze(data))
        self.assertEqual(json.dumps(data), snapshot)

    def test_cutoff_and_project_scope(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "example journal.db"
            with closing(sqlite3.connect(db)) as conn:
                conn.executescript("""
                    CREATE TABLE journal_meta (format TEXT);
                    INSERT INTO journal_meta VALUES ('refrain-revise/1');
                    CREATE TABLE versions (project TEXT, version INTEGER, content TEXT, feedback TEXT);
                """)
                for project, version, note in [
                    ("p", 1, "earlier"), ("p", 2, "later"), ("p", 3, "future"), ("q", 1, "other")
                ]:
                    body = json.dumps({"part": note, "header": "omitted"})
                    conn.execute("INSERT INTO versions VALUES (?,?,?,?)", (project, version, body, note))
                conn.commit()
            before = db.read_bytes()
            data = from_project(db, "p", "One\nTwo", "revise", cutoff=2, field="part")
            self.assertEqual([x["text"] for x in data["feedback"]], ["earlier", "later", "revise"])
            self.assertEqual([x["text"] for x in data["history"]], ["earlier", "later", "One\nTwo"])
            self.assertEqual(inspect(data, (1, 1))["elided"], "Two")
            self.assertEqual(db.read_bytes(), before)
            with self.assertRaises(ValueError):
                from_project(db, "p", "draft", "request", cutoff=0)


class RetrievalTests(unittest.TestCase):
    def test_only_earlier_feedback(self):
        from retrieval import recall

        data = packet("田野", notes=["北门的屋檐", "窗外的风景", "再看看屋檐"])
        self.assertEqual([n["text"] for n in recall(data)], ["北门的屋檐"])

    def test_votes_only_rerank_matches(self):
        from retrieval import rank

        notes = [dict(id=str(i), text=t) for i, t in enumerate(["train", "train", "taxi"])]
        self.assertEqual(rank(notes, "train"), notes[:2])
        self.assertEqual(rank(notes, "train", {"1": (2, 0), "2": (4, 0)}), [notes[1], notes[0]])


class ScoreTests(unittest.TestCase):
    def test_imbalanced_targets(self):
        cases = [
            dict(wanted=[1, 1, 0], present=[1, 1, 1]),
            dict(wanted=[1], present=[1]),
        ]
        self.assertEqual(score(cases), dict(keep=[3, 3], drop=[0, 1], balanced_percent=50.0,
                                           whole=[1, 2], mixed=[0, 1]))

    def test_empty_answer_earns_no_drop_credit(self):
        result = score([dict(wanted=[0], present=[0], valid=False)])
        self.assertEqual(result["drop"], [0, 1])
        self.assertIsNone(result["balanced_percent"])
        self.assertEqual(result["whole"], [0, 1])

    def test_mismatched_lengths(self):
        with self.assertRaises(ValueError):
            score([dict(wanted=[0, 1], present=[0])])


if __name__ == "__main__":
    unittest.main()
