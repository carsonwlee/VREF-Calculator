"""Read VREF (KIAS) from the AFM landing chart.

On the HA-420 "Uncorrected Landing Field Length" chart, VREF is a function of
landing weight only (pressure altitude and temperature affect the field-length
body, not VREF). We linearly interpolate the weight -> VREF table.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class VrefSolution:
    vref_kias: float
    landing_weight_lb: float
    warnings: list[str] = field(default_factory=list)


def vref_from_weight(afm_vref: pd.DataFrame, landing_weight_lb: float) -> VrefSolution:
    """Interpolate VREF (KIAS) for a landing weight, clamping outside the table."""
    table = afm_vref.sort_values("landing_weight_lb")
    weights = table["landing_weight_lb"].to_numpy(dtype=float)
    vrefs = table["vref_kias"].to_numpy(dtype=float)

    warnings: list[str] = []
    if landing_weight_lb < weights[0] or landing_weight_lb > weights[-1]:
        warnings.append(
            f"Landing weight {landing_weight_lb:.0f} lb is outside the AFM VREF table range "
            f"[{weights[0]:.0f}, {weights[-1]:.0f}] lb; VREF clamped to the nearest endpoint."
        )

    # numpy.interp clamps to endpoints outside the range, which is the desired behavior.
    vref = float(np.interp(landing_weight_lb, weights, vrefs))
    return VrefSolution(vref_kias=vref, landing_weight_lb=landing_weight_lb, warnings=warnings)
