"""Offline tests for benchmark labels, attribution and regression checks."""
import json
from pathlib import Path
import unittest

from metrics import contains, evaluate, recall, timing, validate


class QualityTests(unittest.TestCase):
    def setUp(self):
        self.corpus = json.loads(Path(__file__).with_name("cases.json").read_text(encoding="utf-8"))

    def test_labels_have_evidence(self):
        validate(self.corpus)
        self.corpus["cases"][0]["pages"] = ["A99"]
        with self.assertRaises(ValueError):
            validate(self.corpus)

    def test_recall_counts_distinct_pages_in_the_first_four(self):
        hits = [{"page": p} for p in ["A1", "A1", "B3", "C4", "A2"]]
        self.assertEqual(recall(["A1", "A2"], hits), 0.5)
        self.assertIsNone(recall([], hits))

    def test_keyword_boundaries(self):
        self.assertTrue(contains("工作\n手册", "工作手册"))
        self.assertFalse(contains("28天", "8"))

    def test_nearest_rank_skips_missing_timings(self):
        rows = [{"ms": n} for n in range(1, 21)] + [{"ms": None}, {"error": "timeout"}]
        self.assertEqual(timing(rows, "ms"), {"n": 20, "p50": 10, "p95": 19})

    def test_failure_cannot_count_as_refusal_or_verified_citation(self):
        self.corpus["cases"] = [c for c in self.corpus["cases"] if c["id"] in ("M1", "N1")]
        rows = [{"id": "M1", "vector": [], "hybrid": [{"page": "A2"}], "answered": True,
                 "answer": "28 和 45", "citations": [{"page": "A2", "valid": False}]},
                {"id": "N1", "vector": [], "hybrid": [], "error": "SSE error"}]
        report = evaluate(self.corpus, {"results": rows})
        m = report["metrics"]
        self.assertEqual((m["errors"], m["matched"], m["refused"], m["citation_recall"]), (1, 0, 0, 0))
        self.assertEqual(m["hybrid"]["recall_at_4"], 0.5)
        self.assertTrue(report["warnings"])
        with self.assertRaises(ValueError):
            evaluate(self.corpus, {"results": rows[:1]})
