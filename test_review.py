import unittest

from reviewer import assess


class ReviewTests(unittest.TestCase):
    def test_measured_threshold_constrains_advice(self):
        self.assertEqual(assess([37, 58, 100], "inspectSlowPath"), "monitor")
        self.assertEqual(assess([37, 58, 101], "monitor"), "repeatMeasurement")
        self.assertEqual(assess([37, 58, 150], "inspectSlowPath"), "inspectSlowPath")
        with self.assertRaises(ValueError):
            assess([37, 58, 99], "execute")
