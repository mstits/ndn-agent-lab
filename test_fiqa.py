"""Small examples for the retrieval benchmark. No dataset or model download."""

import unittest

from benchmark_fiqa import pack, paired, score


class BenchmarkTests(unittest.TestCase):
    def test_skip_oversized_body_and_fill_remaining_bytes(self):
        sizes = {"first": 3000, "long": 1100, "exact": 1096, "extra": 1}
        self.assertEqual(pack(list(sizes), sizes), ["first", "exact"])
        self.assertEqual(pack(list("abcd"), dict.fromkeys("abcd", 1)), list("abc"))

    def test_multiple_labels_count_as_one_hit(self):
        runs = [({"a", "b"}, ["other", "a", "b"], 2), ({"c"}, [], 1)]
        result = score(runs)
        self.assertEqual((result["hit1"], result["hit3"], result["noEvidence"]), (0, 1, 1))
        self.assertEqual(result["mrr3"], 0.25)
        self.assertEqual(result["recall3"], 0.5)

    def test_pair_by_question_and_ignore_ties(self):
        first = ({"a"}, ["a"], 1)
        second = ({"a"}, ["x", "a"], 1)
        empty = ({"a"}, [], 1)
        left = [first] * 6 + [first, empty]
        right = [second] * 6 + [first, empty]
        result = paired(left, right)
        self.assertEqual(
            result["hit1"],
            {"rustOnly": 6, "baselineOnly": 0, "ties": 2, "twoSidedExactP": 0.03125},
        )
        self.assertEqual(result["hit3"]["ties"], 8)
        self.assertEqual(result["hit3"]["twoSidedExactP"], 1)
        self.assertEqual(paired(right, left)["hit1"]["twoSidedExactP"], 0.03125)
        with self.assertRaises(ValueError):
            paired(left, right[:-1])
