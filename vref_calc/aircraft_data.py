"""Resolve and load make/model-specific aircraft performance data.

All per-aircraft numbers live under ``data/aircraft/<make>_<model>/`` as data
files (``model.json`` + POM/AFM CSVs). This module is the single place that
knows that on-disk layout; the rest of the engine works on the loaded objects.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

DATA_ROOT = Path(__file__).resolve().parent.parent / "data" / "aircraft"


class ModelResolutionError(Exception):
    """Raised when the aircraft model cannot be determined or loaded."""


@dataclass(frozen=True)
class AircraftModel:
    """A fully loaded aircraft performance data set."""

    model_id: str
    make: str
    model: str
    fuel_density_lb_per_gal: float
    landing_ias_threshold_kt: float
    num_engines: int
    pom: pd.DataFrame  # columns: isa_delta_c, altitude_ft, weight_lb, ktas, mach, fuel_flow_lbph
    afm_vref: pd.DataFrame  # columns: landing_weight_lb, vref_kias
    source_dir: Path

    @property
    def display_name(self) -> str:
        return f"{self.make} {self.model}"


def _normalize(name: str) -> str:
    """Lowercase and strip non-alphanumerics for tolerant alias matching."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _iter_model_dirs() -> list[Path]:
    if not DATA_ROOT.is_dir():
        return []
    return sorted(p for p in DATA_ROOT.iterdir() if p.is_dir() and (p / "model.json").is_file())


def available_models() -> list[str]:
    """Return the list of installed model ids (directory names)."""
    return [p.name for p in _iter_model_dirs()]


def resolve_model_dir(airframe_name: str | None, override: str | None) -> Path:
    """Pick a model directory from an explicit override or the log's airframe name.

    ``override`` matches a directory name (case-insensitive) or any of a model's
    aliases. When no override is given, the log ``airframe_name`` is matched
    against every model's ``airframe_aliases``.
    """
    model_dirs = _iter_model_dirs()
    if not model_dirs:
        raise ModelResolutionError(
            f"No aircraft data found under {DATA_ROOT}. Add a data/aircraft/<make>_<model>/ directory."
        )

    if override:
        target = _normalize(override)
        for path in model_dirs:
            config = _read_config(path)
            aliases = [path.name, config.get("make", ""), config.get("model", ""), *config.get("airframe_aliases", [])]
            if any(_normalize(a) == target for a in aliases if a):
                return path
        raise ModelResolutionError(
            f"--model '{override}' did not match any installed model. Available: {', '.join(available_models())}"
        )

    if airframe_name:
        target = _normalize(airframe_name)
        for path in model_dirs:
            config = _read_config(path)
            aliases = config.get("airframe_aliases", [])
            if any(_normalize(a) == target for a in aliases):
                return path
        raise ModelResolutionError(
            f"Log airframe '{airframe_name}' matched no installed model. "
            f"Available: {', '.join(available_models())}. Pass --model to override."
        )

    raise ModelResolutionError(
        "Could not determine aircraft model: the log has no airframe name and no --model was given. "
        f"Available: {', '.join(available_models())}."
    )


# Cache of parsed model.json keyed by (path, mtime) so resolution and loading
# don't re-read/parse the same file twice, while still picking up on-disk edits.
_CONFIG_CACHE: dict[tuple[str, float], dict] = {}


def _read_config(model_dir: Path) -> dict:
    config_path = model_dir / "model.json"
    try:
        key = (str(config_path), config_path.stat().st_mtime)
        cached = _CONFIG_CACHE.get(key)
        if cached is not None:
            return cached
        config = json.loads(config_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ModelResolutionError(f"Failed to read {config_path}: {exc}") from exc
    _CONFIG_CACHE[key] = config
    return config


def load_model(model_dir: Path) -> AircraftModel:
    """Load a model directory (config + POM/AFM CSVs) into an ``AircraftModel``."""
    config = _read_config(model_dir)

    pom_path = model_dir / config.get("pom_file", "pom_high_speed_cruise.csv")
    afm_path = model_dir / config.get("afm_vref_file", "afm_vref.csv")

    pom = _load_pom(pom_path)
    afm_vref = _load_afm(afm_path)

    return AircraftModel(
        model_id=model_dir.name,
        make=config.get("make", ""),
        model=config.get("model", ""),
        fuel_density_lb_per_gal=float(config["fuel_density_lb_per_gal"]),
        landing_ias_threshold_kt=float(config["landing_ias_threshold_kt"]),
        num_engines=int(config.get("num_engines", 1)),
        pom=pom,
        afm_vref=afm_vref,
        source_dir=model_dir,
    )


def _load_pom(path: Path) -> pd.DataFrame:
    required = {"isa_delta_c", "altitude_ft", "weight_lb", "ktas"}
    df = pd.read_csv(path)
    missing = required - set(df.columns)
    if missing:
        raise ModelResolutionError(f"{path} is missing required columns: {sorted(missing)}")
    return df.sort_values(["isa_delta_c", "altitude_ft", "weight_lb"]).reset_index(drop=True)


def _load_afm(path: Path) -> pd.DataFrame:
    required = {"landing_weight_lb", "vref_kias"}
    df = pd.read_csv(path)
    missing = required - set(df.columns)
    if missing:
        raise ModelResolutionError(f"{path} is missing required columns: {sorted(missing)}")
    return df.sort_values("landing_weight_lb").reset_index(drop=True)


def resolve_and_load(airframe_name: str | None, override: str | None) -> AircraftModel:
    """Convenience: resolve the model directory then load it."""
    return load_model(resolve_model_dir(airframe_name, override))
