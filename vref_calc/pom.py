"""Solve cruise weight from the POM High Speed Cruise table.

The POM gives KTAS as a function of (ISA deviation, pressure altitude, weight).
At the observed altitude and ISA deviation we build a KTAS-vs-weight curve by
bilinear interpolation, then invert it: the weight whose predicted KTAS matches
the logged TAS is the estimated cruise weight.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

# A KTAS-vs-weight spread at or below this is treated as too flat to invert
# reliably (Mach-limited plateau), so we fall back to the covered-weight midpoint.
FLAT_CURVE_TOLERANCE_KT = 3.0


@dataclass
class WeightSolution:
    cruise_weight_lb: float
    isa_delta_used: float
    altitude_used: float
    tas_used: float
    ktas_curve: list[tuple[float, float]]  # (weight_lb, interpolated_ktas)
    warnings: list[str] = field(default_factory=list)


def _bracket(sorted_vals: list[float], x: float) -> tuple[float, float]:
    """Return the two grid values bracketing ``x`` (assumes x is within range)."""
    if x <= sorted_vals[0]:
        return sorted_vals[0], sorted_vals[0]
    if x >= sorted_vals[-1]:
        return sorted_vals[-1], sorted_vals[-1]
    for lo, hi in zip(sorted_vals, sorted_vals[1:]):
        if lo <= x <= hi:
            return lo, hi
    return sorted_vals[-1], sorted_vals[-1]


def _bilinear(grid: dict[tuple[float, float], float], isas: list[float], alts: list[float],
              isa: float, alt: float) -> float | None:
    """Bilinear interpolate a value over (ISA deviation, altitude). None if a corner is missing."""
    isa_c = min(max(isa, isas[0]), isas[-1])
    alt_c = min(max(alt, alts[0]), alts[-1])
    i0, i1 = _bracket(isas, isa_c)
    a0, a1 = _bracket(alts, alt_c)

    v00, v01 = grid.get((i0, a0)), grid.get((i0, a1))
    v10, v11 = grid.get((i1, a0)), grid.get((i1, a1))
    if None in (v00, v01, v10, v11):
        return None

    fa = 0.0 if a1 == a0 else (alt_c - a0) / (a1 - a0)
    fi = 0.0 if i1 == i0 else (isa_c - i0) / (i1 - i0)
    v0 = v00 * (1 - fa) + v01 * fa
    v1 = v10 * (1 - fa) + v11 * fa
    return v0 * (1 - fi) + v1 * fi


def _invert_curve(curve: list[tuple[float, float]], tas: float, warnings: list[str]) -> float:
    """Find the weight whose predicted KTAS equals ``tas`` along the curve."""
    weights = [w for w, _ in curve]
    ktas = [k for _, k in curve]

    # Interior brackets: linear interpolate within the first spanning segment.
    for (w0, k0), (w1, k1) in zip(curve, curve[1:]):
        lo, hi = sorted((k0, k1))
        if lo <= tas <= hi:
            if k1 == k0:
                return (w0 + w1) / 2
            frac = (tas - k0) / (k1 - k0)
            return w0 + frac * (w1 - w0)

    # Outside the curve's KTAS range -> clamp to the nearest end and warn.
    if abs(tas - ktas[0]) <= abs(tas - ktas[-1]):
        nearest_w, nearest_k = weights[0], ktas[0]
    else:
        nearest_w, nearest_k = weights[-1], ktas[-1]
    warnings.append(
        f"Observed TAS {tas:.0f} kt is outside the POM KTAS range "
        f"[{min(ktas):.0f}, {max(ktas):.0f}] kt at this altitude/ISA; "
        f"clamped cruise weight to {nearest_w:.0f} lb (nearest KTAS {nearest_k:.0f})."
    )
    return nearest_w


def solve_cruise_weight(pom: pd.DataFrame, pressure_alt_ft: float, isa_delta: float,
                        tas: float) -> WeightSolution:
    """Estimate cruise weight from pressure altitude, ISA deviation, and observed TAS."""
    warnings: list[str] = []

    isas = sorted(pom["isa_delta_c"].unique())
    alts = sorted(pom["altitude_ft"].unique())
    weights = sorted(pom["weight_lb"].unique())

    if not (isas[0] <= isa_delta <= isas[-1]):
        warnings.append(
            f"ISA deviation {isa_delta:+.1f} C is outside the POM range "
            f"[{isas[0]:+.0f}, {isas[-1]:+.0f}] C; clamped."
        )
    if not (alts[0] <= pressure_alt_ft <= alts[-1]):
        warnings.append(
            f"Pressure altitude {pressure_alt_ft:.0f} ft is outside the POM range "
            f"[{alts[0]:.0f}, {alts[-1]:.0f}] ft; clamped."
        )

    # Per-weight lookup of (isa_delta, altitude) -> ktas.
    grids: dict[float, dict[tuple[float, float], float]] = {w: {} for w in weights}
    for row in pom.itertuples(index=False):
        grids[row.weight_lb][(row.isa_delta_c, row.altitude_ft)] = row.ktas

    curve: list[tuple[float, float]] = []
    for w in weights:
        grid = grids[w]
        if not grid:
            continue
        # Bracket against the grid nodes actually present for this weight, so a
        # weight that is missing one intermediate node can still interpolate from
        # its own neighbors instead of collapsing to None.
        w_isas = sorted({i for i, _ in grid})
        w_alts = sorted({a for _, a in grid})
        ktas = _bilinear(grid, w_isas, w_alts, isa_delta, pressure_alt_ft)
        if ktas is not None:
            curve.append((w, ktas))

    if len(curve) < 2:
        warnings.append(
            "Not enough POM coverage at this altitude/ISA to solve weight; "
            "returning the table's weight midpoint."
        )
        weight = float(sum(weights) / len(weights))
        return WeightSolution(weight, isa_delta, pressure_alt_ft, tas, curve, warnings)

    spread = max(k for _, k in curve) - min(k for _, k in curve)
    if spread <= FLAT_CURVE_TOLERANCE_KT:
        warnings.append(
            f"KTAS varies by only {spread:.1f} kt across weights here (Mach-limited); "
            "cruise weight is poorly constrained, using the covered weight midpoint."
        )
        weight = float(sum(w for w, _ in curve) / len(curve))
        return WeightSolution(weight, isa_delta, pressure_alt_ft, tas, curve, warnings)

    weight = _invert_curve(curve, tas, warnings)
    return WeightSolution(weight, isa_delta, pressure_alt_ft, tas, curve, warnings)
