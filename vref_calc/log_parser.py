"""Parse Garmin-style flight data log CSVs.

The logs have three header lines before the data:
  1. ``#airframe_info, ... airframe_name="Honda HA-420" ...`` (metadata)
  2. ``# yyyy-mm-dd, hh:mm:ss, ...`` (units row)
  3. ``Lcl Date, Lcl Time, ...`` (column names)
Data rows follow at ~1 Hz. Blank cells are runs of spaces.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

# Columns the engine relies on (post skipinitialspace names).
COL_ALT_IND = "AltInd"
COL_BARO = "BaroA"
COL_ALT_MSL = "AltMSL"
COL_OAT = "OAT"
COL_IAS = "IAS"
COL_TAS = "TAS"
COL_GND_SPD = "GndSpd"
COL_DATE = "Lcl Date"
COL_TIME = "Lcl Time"

DEFAULT_SAMPLE_INTERVAL_S = 1.0  # logs are nominally ~1 Hz

_FUEL_FLOW_RE = re.compile(r"^E\d+\s*FFlow$", re.IGNORECASE)
# Accepts quoted (airframe_name="X"), CSV-doubled (airframe_name=""X"""), and
# unquoted (airframe_name=X) values, ending at the next comma or end of line.
_AIRFRAME_RE = re.compile(r'airframe_name=+"*([^",]+?)"*(?:\s*,|\s*$)', re.IGNORECASE)


@dataclass
class FlightLog:
    """A cleaned flight log plus metadata extracted from the header."""

    frame: pd.DataFrame
    airframe_name: str | None
    fuel_flow_columns: list[str]
    source_path: Path


def _extract_airframe_name(header_line: str) -> str | None:
    match = _AIRFRAME_RE.search(header_line)
    if not match:
        return None
    name = match.group(1).strip()
    return name or None


def sample_interval_seconds(frame: pd.DataFrame) -> tuple[float, str | None]:
    """Median row-to-row time step (seconds) from ``Lcl Date``/``Lcl Time``.

    Returns ``(interval, warning)``. When timestamps are absent or unparseable,
    falls back to :data:`DEFAULT_SAMPLE_INTERVAL_S` and returns an explanatory
    warning string; otherwise ``warning`` is ``None``.
    """
    if COL_TIME not in frame.columns:
        return DEFAULT_SAMPLE_INTERVAL_S, (
            f"No '{COL_TIME}' column found; assumed {DEFAULT_SAMPLE_INTERVAL_S:.0f} Hz "
            "(1 s/row) for fuel-burn and cruise-time integration."
        )

    if COL_DATE in frame.columns:
        stamp = frame[COL_DATE].astype(str).str.strip() + " " + frame[COL_TIME].astype(str).str.strip()
    else:
        stamp = frame[COL_TIME].astype(str).str.strip()

    times = pd.to_datetime(stamp, errors="coerce")
    deltas = times.diff().dt.total_seconds()
    deltas = deltas[deltas > 0]
    if deltas.empty:
        return DEFAULT_SAMPLE_INTERVAL_S, (
            f"Could not parse timestamps from '{COL_TIME}'; assumed "
            f"{DEFAULT_SAMPLE_INTERVAL_S:.0f} s/row for integration."
        )

    interval = float(deltas.median())
    if interval <= 0:
        return DEFAULT_SAMPLE_INTERVAL_S, (
            f"Non-positive sample interval derived from '{COL_TIME}'; assumed "
            f"{DEFAULT_SAMPLE_INTERVAL_S:.0f} s/row."
        )
    return interval, None


def load_flight_log(path: str | Path) -> FlightLog:
    """Load and clean a flight log CSV into a :class:`FlightLog`."""
    path = Path(path)
    with path.open("r", encoding="utf-8", errors="replace") as f:
        header_line = f.readline()

    airframe_name = _extract_airframe_name(header_line)

    # Line 3 (0-indexed row 2) holds the real column names.
    frame = pd.read_csv(path, skiprows=2, skipinitialspace=True, low_memory=False)
    frame.columns = [str(c).strip() for c in frame.columns]

    fuel_flow_columns = [c for c in frame.columns if _FUEL_FLOW_RE.match(c)]

    numeric_cols = [
        COL_ALT_IND, COL_BARO, COL_ALT_MSL, COL_OAT, COL_IAS, COL_TAS, COL_GND_SPD,
        *fuel_flow_columns,
    ]
    for col in numeric_cols:
        if col in frame.columns:
            frame[col] = pd.to_numeric(frame[col], errors="coerce")

    return FlightLog(
        frame=frame,
        airframe_name=airframe_name,
        fuel_flow_columns=fuel_flow_columns,
        source_path=path,
    )
