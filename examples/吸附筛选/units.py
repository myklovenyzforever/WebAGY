"""Pressure normalization for the mixed-gas screening table."""
from math import isfinite

FACTORS = {"pa": 1e-4, "kpa": 1e-2, "mpa": 10.0, "bar": 1.0}


def to_bar(value, unit):
    pressure = float(value)
    return pressure * FACTORS[unit]
