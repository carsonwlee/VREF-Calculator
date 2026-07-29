"""Tests for the FL300 / 20-minute high-altitude eligibility gate."""
from __future__ import annotations

import pytest
import pandas as pd

from vref_calc.pipeline import (
    FL300_FT,
    MIN_HIGH_ALT_SECONDS,
    _longest_seconds_above_altitude,
    _require_sustained_high_altitude,
)


def test_longest_seconds_above_altitude_maps_rows_to_seconds():
    pa = pd.Series([29_000.0] * 100 + [31_000.0] * 1200 + [29_000.0] * 50)
    assert _longest_seconds_above_altitude(pa, sample_dt=1.0, altitude_ft=FL300_FT) == 1200.0


def test_longest_seconds_above_altitude_picks_longest_contiguous_run():
    pa = pd.Series(
        [31_000.0] * 500
        + [29_000.0] * 100
        + [31_000.0] * 1500
    )
    assert _longest_seconds_above_altitude(pa, sample_dt=1.0, altitude_ft=FL300_FT) == 1500.0


def test_longest_seconds_above_altitude_respects_sample_dt():
    pa = pd.Series([31_000.0] * 600)
    assert _longest_seconds_above_altitude(pa, sample_dt=2.0, altitude_ft=FL300_FT) == 1200.0


def test_require_sustained_high_altitude_rejects_short_segment():
    pa = pd.Series([31_000.0] * 600)  # 10 min at 1 Hz
    with pytest.raises(ValueError, match="at least 20 continuous minutes above FL300"):
        _require_sustained_high_altitude(pa, 1.0, FL300_FT, MIN_HIGH_ALT_SECONDS)


def test_require_sustained_high_altitude_rejects_all_below_fl300():
    pa = pd.Series([29_000.0] * 2000)
    with pytest.raises(ValueError, match="MCP"):
        _require_sustained_high_altitude(pa, 1.0, FL300_FT, MIN_HIGH_ALT_SECONDS)


def test_require_sustained_high_altitude_accepts_twenty_minute_segment():
    pa = pd.Series([29_000.0] * 100 + [31_000.0] * 1200 + [29_000.0] * 100)
    _require_sustained_high_altitude(pa, 1.0, FL300_FT, MIN_HIGH_ALT_SECONDS)
