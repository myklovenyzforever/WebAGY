"""Ethane-over-methane selectivity, using mol/kg and mole fractions."""
from math import isfinite


def selectivity(q_ch4, q_c2h6, y_c2h6):
    methane, ethane, y = map(float, (q_ch4, q_c2h6, y_c2h6))
    return (ethane / methane) * (y / (1.0 - y))
