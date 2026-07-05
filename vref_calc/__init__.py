"""VREF Calculator.

A make/model-agnostic tool that reads a Garmin flight data log CSV, auto-detects
the aircraft type, loads that model's POM/AFM performance data from CSV files, and
computes the landing reference speed (VREF).

The physics/engine code lives in this package; all per-aircraft numbers live in
``data/aircraft/<make>_<model>/`` so new aircraft can be added without code changes.
"""

from vref_calc.pipeline import VrefResult, compute_vref

__all__ = ["VrefResult", "compute_vref"]
