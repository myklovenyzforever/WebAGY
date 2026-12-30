import csv
import io
import unittest
from pathlib import Path
from metrics import selectivity
from screening import rank_materials
from units import to_bar


def data():
    text = Path(__file__).with_name("mixtures.csv").read_text(encoding="utf-8")
    return list(csv.DictReader(io.StringIO(text)))


class PressureTests(unittest.TestCase):
    def test_bar(self):
        self.assertEqual(to_bar("1.2", "bar"), 1.2)

    def test_pascal(self):
        self.assertAlmostEqual(to_bar(250000, "Pa"), 2.5)

    def test_normalized_unit(self):
        self.assertAlmostEqual(to_bar(100, " KpA "), 1.0)
        self.assertEqual(to_bar(0.5, "mpa"), 5.0)

    def test_unknown_unit(self):
        with self.assertRaises(ValueError):
            to_bar(2, "psi")

    def test_invalid_pressure(self):
        for p in (-0.01, "inf", "nan"):
            with self.assertRaises(ValueError):
                to_bar(p, "bar")


class MetricTests(unittest.TestCase):
    def test_equal_fraction(self):
        self.assertAlmostEqual(selectivity(1, 2.5, 0.5), 2.5)

    def test_dilute_fraction(self):
        self.assertAlmostEqual(selectivity("1", "2", "0.2"), 8)

    def test_zero_ethane(self):
        self.assertEqual(selectivity(1, 0, 0.2), 0)

    def test_invalid_adsorption(self):
        for a, b in ((0, 1), (-1, 1), (1, -1), (1, "nan"), ("inf", 0)):
            with self.assertRaises(ValueError):
                selectivity(a, b, 0.2)

    def test_invalid_fraction(self):
        for y in (0, 1, -1, "nan", "inf"):
            with self.assertRaises(ValueError):
                selectivity(1, 2, y)


class RankingTests(unittest.TestCase):
    def test_average_ratios_and_tie(self):
        rows = list(reversed(data()))
        before = [row.copy() for row in rows]
        ranked = rank_materials(iter(rows), 1.0)
        self.assertEqual([r[0] for r in ranked], ["AFX", "BEA", "CHA"])
        self.assertEqual([r[2] for r in ranked], [2, 1, 1])
        for row, expected in zip(ranked, (5.0, 3.0, 3.0)):
            self.assertAlmostEqual(row[1], expected)
        self.assertEqual(rows, before)

    def test_off_target_is_filtered_before_metrics(self):
        rows = data()
        rows[-1]["q_ch4"] = 0
        self.assertEqual(len(rank_materials(rows, 1.0)), 3)

    def test_tolerance_and_multiple_pressures(self):
        result = rank_materials(data(), 2.0000000002)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][0], "BEA")
        self.assertAlmostEqual(result[0][1], 15.0)

    def test_empty(self):
        self.assertEqual(rank_materials(data(), 9), [])
        self.assertEqual(rank_materials([], 1), [])
