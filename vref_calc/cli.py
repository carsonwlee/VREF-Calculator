"""Command-line interface for the VREF Calculator."""
from __future__ import annotations

import argparse
import sys

from vref_calc.aircraft_data import ModelResolutionError, available_models
from vref_calc.gui import main as gui_main
from vref_calc.pipeline import VrefResult, compute_vref


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vref_calc",
        description="Compute VREF (landing reference speed) from a flight data log CSV.",
    )
    parser.add_argument(
        "csv",
        nargs="?",
        help="Path to the flight data log CSV. Omit to open the desktop GUI.",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Open the desktop GUI.",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Override aircraft model (directory name or alias). "
             f"Installed: {', '.join(available_models()) or 'none'}.",
    )
    return parser


def _format_report(result: VrefResult) -> str:
    lines = [
        "=" * 60,
        f" VREF Calculation - {result.model_name} [{result.model_id}]",
        "=" * 60,
        "",
        "Cruise (block-median sample):",
        f"  Cruise altitude (max dwell) : {result.cruise_altitude_ft:>10,.0f} ft PA",
        f"  Time at cruise altitude     : {result.cruise_block_seconds:>10,.0f} s",
        f"  Cruise pressure altitude    : {result.cruise_mid_pressure_alt_ft:>10,.0f} ft",
        f"  Cruise OAT (median)         : {result.cruise_mid_oat_c:>10.1f} C",
        f"  Cruise TAS (median)         : {result.cruise_mid_tas_kt:>10.1f} kt",
        f"  Mid-cruise IAS              : {result.cruise_mid_ias_kt:>10.1f} kt",
        f"  ISA deviation               : {result.isa_delta_c:>+10.1f} C",
        f"  Cruise weight (from POM)    : {result.cruise_weight_lb:>10,.0f} lb",
        "",
        "Descent to landing:",
        f"  Fuel burned mid-cruise->land: {result.fuel_burned_gal:>10,.1f} gal "
        f"({result.fuel_burned_lb:,.0f} lb @ {result.fuel_density_lb_per_gal} lb/gal)",
        f"  Landing IAS (detection)     : {result.landing_ias_kt:>10.1f} kt",
        f"  Landing OAT (info)          : {result.landing_oat_c:>10.1f} C",
        f"  Landing pressure altitude   : {result.landing_pressure_alt_ft:>10,.0f} ft",
        f"  Landing weight              : {result.landing_weight_lb:>10,.0f} lb",
        "",
        "-" * 60,
        f"  VREF                        : {result.vref_kias:>10.0f} KIAS",
        "-" * 60,
    ]
    if result.warnings:
        lines.append("")
        lines.append("Warnings:")
        lines.extend(f"  - {w}" for w in result.warnings)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.gui or args.csv is None:
        gui_main()
        return 0

    try:
        result = compute_vref(args.csv, model_override=args.model)
    except ModelResolutionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(_format_report(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
