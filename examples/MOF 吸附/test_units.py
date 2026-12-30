import unittest

from units import pa_to_bar


class PressureTest(unittest.TestCase):
    def test_definition(self):
        self.assertEqual(pa_to_bar(100000), 1)

    def test_series(self):
        for value in (0, 1, 50, 1000, 303975, 1000000, 12500000):
            with self.subTest(pressure_pa=value):
                self.assertAlmostEqual(pa_to_bar(value), value / 1e5)
