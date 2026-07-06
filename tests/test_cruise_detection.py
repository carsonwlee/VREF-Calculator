"""Tests for cruise altitude/block detection in the VREF pipeline."""
from __future__ import annotations

import pandas as pd

from vref_calc.pipeline import _detect_cruise_block

POM_MIN_ALT_FT = 10_000.0


def _detect(pa: list[float], ias: list[float], tas: list[float]) -> tuple[float, int, int, list[str]]:
    warnings: list[str] = []
    cruise_alt, block_lo, block_hi = _detect_cruise_block(
        pd.Series(pa, dtype=float),
        pd.Series(ias, dtype=float),
        pd.Series(tas, dtype=float),
        POM_MIN_ALT_FT,
        warnings,
    )
    return cruise_alt, block_lo, block_hi, warnings


def test_ground_dwell_does_not_beat_cruise():
    """Regression: long ground time at ~900 ft must not win over FL170 cruise."""
    n_ground, n_cruise = 942, 500
    pa = [900.0] * n_ground + [17_000.0] * n_cruise
    ias = [0.0] * n_ground + [262.0] * n_cruise
    tas = [0.0] * n_ground + [343.0] * n_cruise

    cruise_alt, block_lo, block_hi, warnings = _detect(pa, ias, tas)

    assert cruise_alt == 17_000.0
    assert block_lo == n_ground
    assert block_hi == n_ground + n_cruise
    assert not warnings


def test_longest_eligible_run_skips_gap():
    """A break in the high-altitude segment should not bridge across ineligible rows."""
    pa = (
        [17_000.0] * 100
        + [900.0] * 50
        + [17_000.0] * 200
    )
    ias = [262.0] * 100 + [0.0] * 50 + [262.0] * 200
    tas = [343.0] * 100 + [0.0] * 50 + [343.0] * 200

    cruise_alt, block_lo, block_hi, _ = _detect(pa, ias, tas)

    assert cruise_alt == 17_000.0
    assert block_lo == 150
    assert block_hi == 350


def test_fallback_when_no_eligible_rows():
    """Logs that never reach POM altitude fall back with a warning."""
    pa = [900.0] * 200
    ias = [0.0] * 200
    tas = [0.0] * 200

    cruise_alt, block_lo, block_hi, warnings = _detect(pa, ias, tas)

    assert cruise_alt == 900.0
    assert block_lo == 0
    assert block_hi == 200
    assert len(warnings) == 1
    assert "falling back to unfiltered altitude dwell" in warnings[0]


def test_speed_filter_excludes_idle_at_altitude():
    """High PA with low speed should not count toward cruise dwell."""
    pa = [17_000.0] * 300 + [15_000.0] * 100
    ias = [50.0] * 300 + [250.0] * 100
    tas = [50.0] * 300 + [330.0] * 100

    cruise_alt, block_lo, block_hi, _ = _detect(pa, ias, tas)

    assert cruise_alt == 15_000.0
    assert block_lo == 300
    assert block_hi == 400
