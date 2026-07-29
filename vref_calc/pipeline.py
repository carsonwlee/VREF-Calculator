"""End-to-end VREF computation pipeline.

Ties together log parsing, model resolution, atmosphere math, the POM weight
solve, fuel-burn integration, landing detection, and the AFM VREF lookup.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from vref_calc import afm, atmosphere, log_parser, pom
from vref_calc.aircraft_data import AircraftModel, resolve_and_load

CRUISE_BIN_FT = 100.0
CRUISE_BLOCK_TOLERANCE_FT = 200.0
CRUISE_MIN_IAS_KT = 120.0
CRUISE_MIN_TAS_KT = 150.0
# Require IAS to stay below the landing threshold this long to count as landed,
# so a single-sample dropout during descent can't trigger a false landing.
LANDING_PERSIST_SECONDS = 3.0
# POM cruise charts assume engines at maximum continuous power (MCP). Below roughly
# FL300, indicated airspeed approaches VMO and thrust must be reduced to stay within
# limits, so logged TAS/fuel-flow no longer match chart conditions. Require a
# sustained high-altitude segment before estimating VREF.
FL300_FT = 30_000.0
MIN_HIGH_ALT_SECONDS = 20 * 60


@dataclass
class VrefResult:
    model_id: str
    model_name: str

    cruise_altitude_ft: float
    cruise_block_seconds: float
    cruise_mid_pressure_alt_ft: float
    cruise_mid_oat_c: float
    cruise_mid_tas_kt: float
    cruise_mid_ias_kt: float
    isa_delta_c: float
    cruise_weight_lb: float

    fuel_burned_gal: float
    fuel_burned_lb: float
    fuel_density_lb_per_gal: float

    landing_ias_kt: float
    landing_oat_c: float
    landing_pressure_alt_ft: float
    landing_weight_lb: float

    vref_kias: float
    warnings: list[str] = field(default_factory=list)


def _longest_seconds_above_altitude(
    pa: pd.Series,
    sample_dt: float,
    altitude_ft: float,
) -> float:
    """Return the duration (seconds) of the longest contiguous run with PA >= altitude_ft."""
    above = pa.ge(altitude_ft).fillna(False).to_numpy()
    block_lo, block_hi = _longest_true_run(above)
    return (block_hi - block_lo) * sample_dt


def _require_sustained_high_altitude(
    pa: pd.Series,
    sample_dt: float,
    altitude_ft: float,
    min_seconds: float,
) -> None:
    """Reject logs that lack a long enough contiguous segment above ``altitude_ft``."""
    high_alt_seconds = _longest_seconds_above_altitude(pa, sample_dt, altitude_ft)
    if high_alt_seconds < min_seconds:
        min_minutes = min_seconds / 60.0
        observed_minutes = high_alt_seconds / 60.0
        raise ValueError(
            f"VREF estimate requires at least {min_minutes:.0f} continuous minutes above "
            f"FL{altitude_ft / 100:.0f} ({altitude_ft:.0f} ft pressure altitude); "
            f"longest segment was {observed_minutes:.1f} min. "
            "POM cruise performance assumes maximum continuous power (MCP); below ~FL300 "
            "thrust must be reduced to stay under VMO, so cruise data from lower altitudes "
            "cannot be used for an accurate weight estimate."
        )


def _longest_true_run(mask: np.ndarray) -> tuple[int, int]:
    """Return [start, end) positional bounds of the longest run of True in ``mask``."""
    best_start, best_len = 0, 0
    run_start = None
    for i, val in enumerate(mask):
        if val:
            if run_start is None:
                run_start = i
            run_len = i - run_start + 1
            if run_len > best_len:
                best_len, best_start = run_len, run_start
        else:
            run_start = None
    return best_start, best_start + best_len


def _cruise_eligible_mask(
    pa: pd.Series,
    ias: pd.Series,
    tas: pd.Series,
    pom_min_alt_ft: float,
) -> pd.Series:
    """Rows that look like airborne cruise (within POM altitude range and moving)."""
    speed_ok = (ias >= CRUISE_MIN_IAS_KT) | (tas >= CRUISE_MIN_TAS_KT)
    return (pa >= pom_min_alt_ft) & speed_ok.fillna(False)


def _detect_cruise_block(
    pa: pd.Series,
    ias: pd.Series,
    tas: pd.Series,
    pom_min_alt_ft: float,
    warnings: list[str],
) -> tuple[float, int, int]:
    """Return ``(cruise_altitude_ft, block_lo, block_hi)`` for the cruise segment.

    Picks the 100-ft pressure-altitude bin with the most dwell among cruise-eligible
    rows, then the longest contiguous eligible run within tolerance of that altitude.
    Falls back to unfiltered bin selection when no rows qualify.
    """
    binned = (pa / CRUISE_BIN_FT).round() * CRUISE_BIN_FT
    if binned.dropna().empty:
        raise ValueError("Could not compute pressure altitude from the log (missing AltInd/BaroA).")

    eligible = _cruise_eligible_mask(pa, ias, tas, pom_min_alt_ft)
    eligible_binned = binned[eligible]
    if eligible_binned.empty:
        warnings.append(
            f"No cruise-eligible samples found (PA >= {pom_min_alt_ft:.0f} ft and "
            f"IAS >= {CRUISE_MIN_IAS_KT:.0f} kt or TAS >= {CRUISE_MIN_TAS_KT:.0f} kt); "
            "falling back to unfiltered altitude dwell."
        )
        cruise_altitude_ft = float(binned.value_counts().idxmax())
        near = (pa - cruise_altitude_ft).abs() <= CRUISE_BLOCK_TOLERANCE_FT
    else:
        cruise_altitude_ft = float(eligible_binned.value_counts().idxmax())
        near = eligible & ((pa - cruise_altitude_ft).abs() <= CRUISE_BLOCK_TOLERANCE_FT)

    near_arr = near.fillna(False).to_numpy()
    block_lo, block_hi = _longest_true_run(near_arr)
    return cruise_altitude_ft, block_lo, block_hi


def _block_median(series: pd.Series, lo: int, hi: int, label: str,
                  warnings: list[str]) -> float:
    """Median of ``series`` over the cruise block ``[lo, hi)``.

    A block median is far less noisy than a single mid-row sample, which matters
    because the POM KTAS-vs-weight curve is shallow (a few kt of TAS error maps to
    hundreds of pounds of weight). Warns and returns NaN if the block is empty.
    """
    value = series.iloc[lo:hi].median()
    if pd.isna(value):
        warnings.append(f"{label} has no valid samples across the cruise block; result may be unreliable.")
        return float("nan")
    return float(value)


def compute_vref(csv_path: str | Path, model_override: str | None = None) -> VrefResult:
    """Compute VREF for a flight log CSV, auto-detecting the aircraft model."""
    warnings: list[str] = []

    flog = log_parser.load_flight_log(csv_path)
    model: AircraftModel = resolve_and_load(flog.airframe_name, model_override)
    frame = flog.frame

    for col in (log_parser.COL_ALT_IND, log_parser.COL_BARO, log_parser.COL_OAT,
                log_parser.COL_IAS, log_parser.COL_TAS):
        if col not in frame.columns:
            raise ValueError(f"Flight log is missing required column '{col}'.")
    if not flog.fuel_flow_columns:
        raise ValueError("Flight log has no engine fuel-flow columns (expected 'E1 FFlow', etc.).")

    if len(flog.fuel_flow_columns) < model.num_engines:
        warnings.append(
            f"Log has {len(flog.fuel_flow_columns)} fuel-flow channel(s) but the model "
            f"expects {model.num_engines} engine(s); fuel burn may be underestimated."
        )

    # --- Sample interval (seconds per row) for time-based integration --------------
    sample_dt, dt_warning = log_parser.sample_interval_seconds(frame)
    if dt_warning:
        warnings.append(dt_warning)

    # --- Pressure altitude per row -------------------------------------------------
    pa = frame[log_parser.COL_ALT_IND] + (
        atmosphere.STD_PRESSURE_INHG - frame[log_parser.COL_BARO]
    ) * atmosphere.FT_PER_INHG

    # --- High-altitude eligibility (MCP/VMO; see FL300_FT / MIN_HIGH_ALT_SECONDS) ---
    _require_sustained_high_altitude(pa, sample_dt, FL300_FT, MIN_HIGH_ALT_SECONDS)

    # --- Cruise altitude and block (eligible rows only; see _detect_cruise_block) ---
    pom_min_alt_ft = float(model.pom["altitude_ft"].min())
    cruise_altitude_ft, block_lo, block_hi = _detect_cruise_block(
        pa,
        frame[log_parser.COL_IAS],
        frame[log_parser.COL_TAS],
        pom_min_alt_ft,
        warnings,
    )
    block_seconds = (block_hi - block_lo) * sample_dt
    mid_idx = block_lo + (block_hi - block_lo) // 2

    # Representative cruise sample: block medians drive the physics (weight solve);
    # the mid-row IAS is kept purely as an informational data point.
    cruise_pa = _block_median(pa, block_lo, block_hi, "Pressure altitude", warnings)
    cruise_oat = _block_median(frame[log_parser.COL_OAT], block_lo, block_hi, "OAT", warnings)
    cruise_tas = _block_median(frame[log_parser.COL_TAS], block_lo, block_hi, "TAS", warnings)
    mid_ias = frame[log_parser.COL_IAS].iloc[mid_idx]
    mid_ias = float(mid_ias) if pd.notna(mid_ias) else float("nan")

    # --- ISA deviation and cruise weight ------------------------------------------
    isa_delta = atmosphere.isa_delta_c(cruise_oat, cruise_pa)
    weight_solution = pom.solve_cruise_weight(model.pom, cruise_pa, isa_delta, cruise_tas)
    warnings.extend(weight_solution.warnings)
    cruise_weight = weight_solution.cruise_weight_lb

    # --- Landing detection: first sustained drop below the IAS threshold -----------
    ias = frame[log_parser.COL_IAS]
    threshold = model.landing_ias_threshold_kt
    persist_rows = max(1, round(LANDING_PERSIST_SECONDS / sample_dt))
    n_rows = len(frame)
    below = (ias < threshold) & ias.notna()
    landing_idx = None
    for i in range(mid_idx, n_rows):
        window = below.iloc[i:i + persist_rows]
        # Near the end of the log the window is short; accept whatever remains.
        if window.all() and len(window) > 0:
            landing_idx = i
            break
    if landing_idx is None:
        landing_idx = n_rows - 1
        final_ias = ias.iloc[landing_idx]
        if pd.notna(final_ias) and final_ias >= threshold:
            warnings.append(
                f"IAS never stayed below {threshold:.0f} kt after cruise (final row was "
                f"{final_ias:.0f} kt, still airborne); used the final logged row as the "
                "landing point, so landing weight may be overestimated."
            )
        else:
            warnings.append(
                f"No sustained drop below {threshold:.0f} kt IAS after cruise; "
                "used the final logged row as the landing point."
            )

    # --- Fuel burned from mid-cruise to landing (gal/h * sample_dt -> gal -> lb) ---
    burn_slice = frame.loc[frame.index[mid_idx]:frame.index[landing_idx], flog.fuel_flow_columns]

    # Rows with no fuel-flow data at all silently contribute zero burn; flag when a
    # meaningful fraction of the descent is affected so the estimate isn't trusted blindly.
    if len(burn_slice) > 0:
        empty_rows = int(burn_slice.isna().all(axis=1).sum())
        empty_frac = empty_rows / len(burn_slice)
        if empty_frac >= 0.05:
            warnings.append(
                f"{empty_frac:.0%} of rows from mid-cruise to landing have no fuel-flow data "
                "(counted as zero burn); fuel burned and landing weight may be underestimated."
            )

    per_row_gph = burn_slice.sum(axis=1, skipna=True)  # total across engines
    fuel_burned_gal = float(per_row_gph.sum() * sample_dt / 3600.0)
    fuel_burned_lb = fuel_burned_gal * model.fuel_density_lb_per_gal

    landing_weight = cruise_weight - fuel_burned_lb

    # --- Landing-point atmospherics (informational) --------------------------------
    landing_ias = float(ias.iloc[landing_idx]) if pd.notna(ias.iloc[landing_idx]) else float("nan")
    land_oat_raw = frame[log_parser.COL_OAT].iloc[landing_idx]
    landing_oat = float(land_oat_raw) if pd.notna(land_oat_raw) else float("nan")
    landing_pa = float(pa.iloc[landing_idx]) if pd.notna(pa.iloc[landing_idx]) else float("nan")

    # --- VREF ----------------------------------------------------------------------
    vref_solution = afm.vref_from_weight(model.afm_vref, landing_weight)
    warnings.extend(vref_solution.warnings)

    return VrefResult(
        model_id=model.model_id,
        model_name=model.display_name,
        cruise_altitude_ft=cruise_altitude_ft,
        cruise_block_seconds=block_seconds,
        cruise_mid_pressure_alt_ft=cruise_pa,
        cruise_mid_oat_c=cruise_oat,
        cruise_mid_tas_kt=cruise_tas,
        cruise_mid_ias_kt=mid_ias,
        isa_delta_c=isa_delta,
        cruise_weight_lb=cruise_weight,
        fuel_burned_gal=fuel_burned_gal,
        fuel_burned_lb=fuel_burned_lb,
        fuel_density_lb_per_gal=model.fuel_density_lb_per_gal,
        landing_ias_kt=landing_ias,
        landing_oat_c=landing_oat,
        landing_pressure_alt_ft=landing_pa,
        landing_weight_lb=landing_weight,
        vref_kias=vref_solution.vref_kias,
        warnings=warnings,
    )
