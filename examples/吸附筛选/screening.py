"""Rank by the mean of replicate selectivities at a requested pressure."""
from math import isclose
from units import to_bar
from metrics import selectivity


def rank_materials(rows, target_bar):
    raise NotImplementedError("Implement mixed-unit grouping and stable ranking")
