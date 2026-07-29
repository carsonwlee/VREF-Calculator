# VREF Calculator

Estimate an aircraft's **VREF** (landing reference speed, in KIAS) from a recorded
flight, using only the flight data log and the aircraft's published performance
tables.

You give it a Garmin-style flight data log CSV. It detects the aircraft type,
estimates the cruise weight from how fast the airplane was actually flying,
subtracts the fuel burned on the way down to get the landing weight, and reads VREF
off the landing chart.

The calculation is **make/model agnostic**: all aircraft-specific numbers live in
data files under [`data/aircraft/`](data/aircraft/), so adding a new airplane is
just a matter of adding data files — no code changes.

---

## Requirements

- Python 3.9+
- Install with `pip install -e .` (dependencies are declared in `pyproject.toml`)
- A performance-data folder for your aircraft in `data/aircraft/` (see
  [Adding an aircraft](#adding-an-aircraft)). One example model ships with the repo.

---

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

python -m vref_calc path/to/flight_log.csv
```

The aircraft model is auto-detected from the log. To force a specific model:

```bash
python -m vref_calc path/to/flight_log.csv --model <make>_<model>
```

### GUI

Prefer a window? Browse for a CSV, click **Calculate**, and read the result:

```bash
./vref
```

The `./vref` launcher creates `.venv`, installs dependencies on first run, and opens the GUI — no manual setup or `source .venv/bin/activate` needed.

After a one-time `pip install -e .` with the venv activated, you can also run `vref` directly from that shell.

The GUI uses tkinter, which ships with standard Python. If it fails to start, use a
Python build that includes Tcl/Tk (e.g. the python.org installer) or install your
platform's `python-tk` package.

---

## Input format

The tool expects a Garmin-style engine/airframe log CSV with **three header lines**
before the data:

1. `#airframe_info, ... airframe_name="..." ...` — metadata used to auto-detect the
   aircraft.
2. A units row.
3. The column-name row (`Lcl Date, Lcl Time, ...`).

Data rows follow at roughly **1 Hz** (one row per second). Blank cells are treated
as missing.

Columns the calculation uses:

| Column                      | Meaning                         | Units  |
| --------------------------- | ------------------------------- | ------ |
| `AltInd`                    | Indicated (barometric) altitude | ft     |
| `BaroA`                     | Altimeter setting               | inHg   |
| `OAT`                       | Outside air temperature         | °C     |
| `IAS`                       | Indicated airspeed              | kt     |
| `TAS`                       | True airspeed                   | kt     |
| `E1 FFlow`, `E2 FFlow`, ... | Per-engine fuel flow            | gal/hr |

Any column matching `E<n> FFlow` is treated as an engine fuel-flow channel, so
single- and multi-engine logs both work automatically.

---

## How it works

```mermaid
flowchart TD
    Z["Detect model from airframe_name (or --model) -> load POM/AFM data"] --> A
    A["Load & clean CSV"] --> B["Compute pressure altitude per row"]
    B --> B2{"Longest run PA >= FL300 >= 20 min?"}
    B2 -->|no| X["Reject: MCP/VMO performance requirement not met"]
    B2 -->|yes| C["Cruise alt = PA bin (nearest 100 ft) with max dwell time"]
    C --> D["Cruise block = longest run near that alt; take middle row"]
    D --> E["Read mid-row OAT and TAS"]
    E --> F["ISA deviation = OAT - ISA(PA), tropopause-aware"]
    F --> G["POM: KTAS-vs-weight at (PA, ISA dev); invert with TAS -> cruise weight"]
    G --> H["Sum engine fuel flow per second from mid-cruise to landing -> lb"]
    H --> I["Landing = first IAS < threshold after cruise; landing weight = cruise weight - burn"]
    I --> J["AFM chart: VREF (KIAS) from landing weight"]
```

1. **Detect the aircraft** from the log's `airframe_name` (or `--model`), and load
   that model's data files and parameters.
2. **High-altitude eligibility:** after computing pressure altitude, the log must
   contain at least **20 continuous minutes** above **FL300** (30,000 ft pressure
   altitude). Otherwise the tool rejects the flight. POM cruise charts assume engines
   at maximum continuous power (MCP); below roughly FL300, indicated airspeed
   approaches VMO and thrust must be reduced, so logged TAS and fuel flow no longer
   match chart conditions.
3. **Find the cruise altitude:** pressure altitude is computed per row and binned to
   the nearest 100 ft. Only *cruise-eligible* rows count toward dwell time: pressure
   altitude at or above the POM table minimum, and IAS ≥ 120 kt or TAS ≥ 150 kt
   (to exclude ground/taxi/idle). The eligible bin with the most dwell time wins. If
   no rows qualify, the tool falls back to unfiltered dwell and warns.
4. **Sample mid-cruise:** take the middle row of the longest continuous stretch of
   eligible samples near the cruise altitude for a representative OAT and TAS.
5. **ISA deviation:** subtract standard-atmosphere temperature at that pressure
   altitude from the observed OAT (tropopause-aware — the standard temperature holds
   constant above 36,089 ft).
6. **Solve cruise weight:** the POM cruise table gives KTAS as a function of (ISA
   deviation, altitude, weight). At the observed altitude and ISA deviation, build a
   KTAS-vs-weight curve and invert it to find the weight matching the logged TAS.
7. **Integrate fuel burn:** sum engine fuel flow second-by-second from mid-cruise to
   landing and convert to pounds using the model's fuel density.
8. **Detect landing:** the first row after cruise where IAS drops below the model's
   threshold. Landing weight = cruise weight − fuel burned.
9. **Read VREF:** interpolate VREF (KIAS) from the landing chart, which depends on
   landing weight only.

---

## Key formulas

- **Pressure altitude:** `PA = AltInd + (29.92 − BaroA) × 1000` (ft)
- **ISA temperature:** `15 − 1.98 × (PA / 1000)` °C below 36,089 ft; constant
  **−56.5 °C** at/above the tropopause
- **ISA deviation:** `OAT − ISA_temp(PA)`
- **Fuel mass:** `gallons × fuel_density_lb_per_gal`

---

## Adding an aircraft

No code changes are required — drop in a new data directory:

```
data/aircraft/<make>_<model>/
  model.json
  pom_high_speed_cruise.csv
  afm_vref.csv
```

### `model.json`

```json
{
  "make": "Example",
  "model": "X-100",
  "airframe_aliases": ["Example X-100", "X-100", "X100"],
  "fuel_density_lb_per_gal": 6.71,
  "landing_ias_threshold_kt": 60,
  "num_engines": 2,
  "pom_file": "pom_high_speed_cruise.csv",
  "afm_vref_file": "afm_vref.csv"
}
```

- `airframe_aliases` are matched (case- and punctuation-insensitive) against the
  log's `airframe_name` for auto-detection.
- `fuel_density_lb_per_gal` converts logged fuel flow (gal/hr) to pounds.
- `landing_ias_threshold_kt` is the IAS below which the airplane is considered landed.

### `pom_high_speed_cruise.csv`

One row per (ISA deviation, altitude, weight) point. Omit rows for blank cells in the
source chart.

```csv
isa_delta_c,altitude_ft,weight_lb,ktas,mach,fuel_flow_lbph
0,41000,10000,398,0.693,723
0,41000,10500,393,0.685,722
...
```

### `afm_vref.csv`

The chart's landing-weight → VREF mapping.

```csv
landing_weight_lb,vref_kias
7500,101
8000,105
...
```

All models are assumed to use this same schema and table structure.

---

## Assumptions & limitations

- **High-altitude requirement:** VREF is only computed when the log contains at least
  20 continuous minutes above FL300 (30,000 ft pressure altitude). POM cruise
  performance assumes maximum continuous power (MCP); below roughly FL300, thrust must
  be reduced to stay under VMO, so lower-altitude cruise data cannot support an
  accurate weight estimate.
- **Sampling rate** is assumed to be 1 Hz (one row = one second) for fuel-burn
  integration.
- **Weight from TAS** can be poorly constrained where KTAS barely changes with weight
  (Mach-limited altitudes). The tool detects a near-flat curve, warns, and falls back
  to the covered weight midpoint.
- **Out-of-range inputs** (ISA deviation, altitude, weight, or VREF weight) are
  clamped to the table edges, and a warning is printed.
- VREF is computed from the *uncorrected* landing chart — it reflects the airplane's
  weight, not runway/wind/gradient corrections.

---

## Project layout

```
vref_calc/
  __main__.py       # python -m vref_calc entry point
  cli.py            # argument parsing + report formatting
  gui.py            # simple desktop GUI
  pipeline.py       # orchestrates the full computation
  log_parser.py     # load/clean the Garmin CSV, extract airframe name
  aircraft_data.py  # resolve + load per-model data files
  atmosphere.py     # pressure altitude, ISA temp (tropopause), ISA deviation
  pom.py            # KTAS-vs-weight interpolation + inversion for cruise weight
  afm.py            # weight -> VREF(KIAS) interpolation
data/aircraft/
  <make>_<model>/   # per-model performance data (POM + AFM)
```
