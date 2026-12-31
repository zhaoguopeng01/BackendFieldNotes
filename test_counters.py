import unittest
from itertools import product

from counters import SAMPLES, compare, increments, intervals


class CounterTests(unittest.TestCase):
    def test_rollout(self):
        self.assertEqual(intervals(SAMPLES), (
            (0, 15, 30, 10, 20),
            (15, 30, 18, 8, 60),
            (30, 45, 16, 100, 6),
            (45, 60, 30, 10, 20),
        ))
        self.assertEqual(compare(SAMPLES), (94, 234))

    def test_replay_known_request_counts_across_all_reset_patterns(self):
        # A fresh worker handles fewer requests than the previous reading.
        # This makes every restart visible. Count arrivals independently.
        for resets in product((False, True), repeat=4):
            a, b = 40, 10
            rows, arrivals = [(0, a, b)], 0
            for i, (x, y) in enumerate(((7, 6), (5, 4))):
                a = (0 if resets[2 * i] else a) + x
                b = (0 if resets[2 * i + 1] else b) + y
                rows.append((15 * (i + 1), a, b))
                arrivals += x + y
            self.assertEqual(compare(rows)[1], arrivals, resets)

    def test_unchanged_worker_and_reset_to_zero(self):
        self.assertEqual(increments([12, 12, 0, 4]), (0, 0, 4))
        self.assertEqual(increments([12]), ())

    def test_single_visible_reset_can_make_merged_total_too_high(self):
        self.assertEqual(compare([(0, 100, 60), (15, 4, 70)]), (74, 14))

    def test_hidden_restart_is_indistinguishable_from_normal_traffic(self):
        self.assertEqual(increments([50, 58]), (8,))

    def test_reject_missing_counts_and_unordered_rows(self):
        for row in ((1, None, 3), (1, 2), (1, -1, 2), (0, 1, 2), (-1, 1, 2)):
            with self.subTest(row=row), self.assertRaises(ValueError):
                compare([(0, 0, 0), row])
        with self.assertRaises(ValueError):
            compare([(0, 0, 0)])


if __name__ == "__main__":
    unittest.main()
