"""International Standard Atmosphere (ISA) helpers.

Only the pieces needed for VREF: pressure altitude from indicated altitude and
altimeter setting, the ISA temperature (troposphere lapse plus the isothermal
tropopause), and the ISA temperature deviation.
"""
from __future__ import annotations

STD_PRESSURE_INHG = 29.92
# ~1000 ft of pressure altitude per inHg near sea level (standard approximation).
FT_PER_INHG = 1000.0

ISA_SEA_LEVEL_TEMP_C = 15.0
ISA_LAPSE_C_PER_FT = 1.98 / 1000.0  # ~1.98 C per 1000 ft
TROPOPAUSE_FT = 36089.0
TROPOPAUSE_TEMP_C = ISA_SEA_LEVEL_TEMP_C - ISA_LAPSE_C_PER_FT * TROPOPAUSE_FT  # -56.5 C


def pressure_altitude(alt_ind_ft: float, baro_inhg: float) -> float:
    """Pressure altitude from indicated altitude and altimeter setting (inHg)."""
    return alt_ind_ft + (STD_PRESSURE_INHG - baro_inhg) * FT_PER_INHG


def isa_temp_c(pressure_alt_ft: float) -> float:
    """Standard-atmosphere temperature (C) at a pressure altitude.

    Linear lapse below the tropopause, isothermal (-56.5 C) at and above it.
    """
    if pressure_alt_ft <= TROPOPAUSE_FT:
        return ISA_SEA_LEVEL_TEMP_C - ISA_LAPSE_C_PER_FT * pressure_alt_ft
    return TROPOPAUSE_TEMP_C


def isa_delta_c(oat_c: float, pressure_alt_ft: float) -> float:
    """ISA temperature deviation: actual OAT minus standard temperature."""
    return oat_c - isa_temp_c(pressure_alt_ft)
