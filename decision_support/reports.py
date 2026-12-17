"""Load verified publications and export a reusable analytical report."""

from dataclasses import asdict, dataclass
import csv
from hashlib import sha256
import json
from math import fsum, isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile

from transport.history import HistoricalCatalog

from .model import Baseline, Capacity, Economics, Emissions, Scenario, StressFactors, integer, simulate
from .ranking import EvidencePolicy, assess_candidates

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUTS = ROOT / "outputs"
LIMITATIONS = (
    "Grid rankings are exploratory assessments of archived records. Site due diligence requires recent local evidence.",
    "Coverage catchments overlap. Candidate energy and session totals cannot be summed across cells.",
    "Observed connection occupancy includes connected idle time. Modeled ports, power and open hours define theoretical capacity.",
    "Capacity assumes uniform aggregate demand and constant power. Peaks, outages, queues and site electrical limits are outside the model.",
    "Stress ranges are deterministic corner cases for supplied assumptions. They carry no probability or prediction coverage.",
    "Money and emissions use supplied assumptions. Historical Hive environmental estimates are source-reported context.",
    "Forecast errors are from the existing Phase 8 validation and 2020 held-out evaluation. No models were refit.",
)


@dataclass(frozen=True)
class Study:
    year: int
    capacity: Capacity
    scenarios: tuple[Scenario, ...]
    economics: Economics | None = None
    emissions: Emissions | None = None
    stress: StressFactors | None = None
    evidence: EvidencePolicy = EvidencePolicy()
    weights: dict | None = None
    perturbation: float = .25
    top_k: int = 5

    def __post_init__(self):
        integer("baseline year", self.year, 1900, 9999)
        if not 1 <= len(self.scenarios) <= 30 or len({scenario.name for scenario in self.scenarios}) != len(self.scenarios):
            raise ValueError("Provide 1 to 30 scenarios with unique names")

    @classmethod
    def load(cls, path):
        data = read_json(Path(path))
        try:
            year = data.pop("year")
            capacity = Capacity(**data.pop("capacity"))
            scenarios = tuple(Scenario(**row) for row in data.pop("scenarios"))
            ranking = data.pop("ranking", {})
            economics = data.pop("economics", None)
            emissions = data.pop("emissions", None)
            stress = data.pop("stress", None)
            if data:
                raise ValueError("Unknown Phase 9C study field")
            return cls(year, capacity, scenarios, Economics(**economics) if economics is not None else None,
                       Emissions(**emissions) if emissions is not None else None,
                       StressFactors(**stress) if stress is not None else None,
                       EvidencePolicy(**ranking.pop("evidence", {})), **ranking)
        except (AttributeError, KeyError, TypeError) as exc:
            raise ValueError("Invalid Phase 9C study configuration") from exc


def read_json(path):
    try:
        with path.open(encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read JSON input {path.name}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path.name}")
    return data


def load_snapshot(directory=DEFAULT_INPUTS):
    snapshot = read_json(Path(directory) / "phase9c_inputs.json")
    if snapshot.get("version") != 1 or not snapshot.get("baselines") or not snapshot.get("candidates"):
        raise ValueError("Invalid Phase 9C input snapshot")
    return snapshot


def baselines(snapshot):
    return tuple(Baseline(**{**row, "total_energy_kwh": float(row["total_energy_kwh"])})
                 for row in snapshot["baselines"])


def run_simulations(snapshot, study):
    matching = [row for row in baselines(snapshot) if row.year == study.year]
    if len(matching) != 1:
        raise ValueError("Choose a baseline year present in the historical snapshot")
    return [simulate(matching[0], study.capacity, scenario, economics=study.economics,
                     emissions=study.emissions, stress=study.stress) for scenario in study.scenarios]


def forecast_performance(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        rows = []
        for row in csv.DictReader(handle):
            metrics = dict(prediction_target=row["prediction_target"], model=row["model"],
                           evaluation=row["evaluation"], rows=int(row["rows"]),
                           recommended=row["recommended"] == "True")
            for field in ("mae", "rmse", "r2", "wape_pct", "bias", "mae_improvement_vs_seasonal_pct"):
                value = float(row[field]) if row[field] else None
                if value is not None and not isfinite(value):
                    raise ValueError("Forecast metrics must be finite or empty")
                metrics[field] = value
            rows.append(metrics)
    if not rows:
        raise ValueError("Missing Phase 8 forecast scorecard")
    return rows


def provenance(directory, snapshot):
    items = []
    for file, purpose in (
        ("phase9c_inputs.json", "Compact annual and candidate snapshot of Phase 9A"),
        ("hive_report.json", "Validated Hive source-reported environmental estimates"),
        ("forecast_model_comparison.csv", "Phase 8 validation and held-out forecast scorecard"),
        ("transport_history.json", "Phase 9B.3 observed geographical site summary"),
    ):
        items.append({"path": f"outputs/{file}", "purpose": purpose,
                      "sha256": sha256((directory / file).read_bytes()).hexdigest()})
    items.extend({"path": path, "purpose": "Phase 9A validated snapshot source", "sha256": None}
                 for _, path in sorted(snapshot["sources"].items()))
    return items


def build_report(study, directory=DEFAULT_INPUTS):
    directory = Path(directory)
    snapshot = load_snapshot(directory)
    historical = HistoricalCatalog.load(directory / "transport_history.json")
    environmental = read_json(directory / "hive_report.json")["additional_results"]["environmental_estimates"]
    return assemble_report(study, snapshot, historical, environmental,
                           forecast_performance(directory / "forecast_model_comparison.csv"),
                           provenance(directory, snapshot))


def assemble_report(study, snapshot, historical, environmental, metrics, sources):
    """Build the report from validated inputs provided by the CLI or serving snapshot."""
    annual = baselines(snapshot)
    sessions = sum(year.sessions for year in annual)
    if (environmental["sessions"] != sessions or any(
            environmental[f"reported_{kind}_rows"] + environmental[f"missing_{kind}_rows"] != sessions
            for kind in ("ghg", "gasoline"))):
        raise ValueError("Hive environmental coverage differs from the annual archive totals")
    return {
        "version": 1, "title": "ChargeIQ Infrastructure Decision Support", "archive_start": snapshot["archive_start"],
        "archive_end": snapshot["archive_end"], "timezone": snapshot["timezone"],
        "provenance": sources, "limitations": LIMITATIONS,
        "historical": {
            "data_kind": "observed_archive", "sessions": sessions,
            "total_energy_kwh": fsum(year.total_energy_kwh for year in annual),
            "located_site_groups": len(historical.sites),
            "located_sessions": sum(site.summary.sessions for site in historical.sites),
            "located_occupied_port_seconds": sum(site.summary.occupied_port_seconds for site in historical.sites),
            "yearly_baselines": [{**asdict(year), "mean_connection_hours": year.mean_connection_hours,
                                 "mean_energy_kwh": year.mean_energy_kwh} for year in annual],
            "hive_reported_environmental_estimates": environmental,
        },
        "forecasting": {"phase": 8, "held_out_year": 2020,
                        "metrics": metrics},
        "scenarios": run_simulations(snapshot, study),
        "candidate_assessment": assess_candidates(
            snapshot["candidates"], snapshot["default_weights"] if study.weights is None else study.weights,
            study.evidence, study.perturbation, study.top_k),
    }


def json_text(report):
    return json.dumps(report, indent=2, allow_nan=False) + "\n"


def leaf_values(value, prefix=""):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from leaf_values(child, f"{prefix}.{key}" if prefix else key)
    elif isinstance(value, (tuple, list)):
        for i, child in enumerate(value, 1):
            yield from leaf_values(child, f"{prefix}[{i}]")
    else:
        yield prefix, value


def csv_unit(metric, row):
    key = metric.rsplit(".", 1)[-1]
    if metric.startswith("uncertainty.metrics.") and key in ("min", "max"):
        key = metric.rsplit(".", 2)[-2]
    if metric.startswith("economics_assumptions."):
        currency = row["economics_assumptions"]["currency"]
        return {"electricity_per_grid_kwh": f"{currency}/grid kWh",
                "tariff_per_delivered_kwh": f"{currency}/delivered kWh",
                "installation_per_added_port": f"{currency}/port", "fixed_installation": currency,
                "annual_maintenance_per_port": f"{currency}/port/year",
                "annual_fixed_maintenance": f"{currency}/year"}.get(key, "")
    if metric.startswith("economics.") and key not in ("currency", "payback_status", "simple_payback_years"):
        currency = row["economics"]["currency"]
        if key == "operating_break_even_tariff_per_delivered_kwh":
            return f"{currency}/delivered kWh"
        if key == "annual_incremental_operating_margin":
            return f"{currency}/year"
        if not key.endswith("_pct"):
            return currency
    if metric.startswith("emissions_assumptions.") and key != "displacement_fraction":
        return "kg CO2e/grid kWh" if key.startswith("grid_") else "kg CO2e/delivered kWh"
    suffixes = {"_kwh": "kWh", "_kg_co2e": "kg CO2e", "_kg": "kg", "_gallons": "US gal",
                "_meters": "m", "_m": "m", "_seconds": "s", "_hours": "h",
                "_pct": "%", "_days": "days", "_years": "years", "_ports": "ports", "_sessions": "sessions",
                "_kw_per_port": "kW/port"}
    if key in ("mae", "rmse", "bias") and "prediction_target" in row:
        return "kWh/day" if row["prediction_target"] == "energy_kwh" else "sessions/day"
    if key in ("required_ports", "additional_ports_required"):
        return "ports"
    if key in ("utilization_target", "demand_utilization", "modeled_utilization", "displacement_fraction",
               "grid_to_vehicle_efficiency") or metric.startswith("components."):
        return "fraction"
    if key in ("latitude", "longitude"):
        return "degrees"
    return next((unit for suffix, unit in suffixes.items() if key.endswith(suffix)), "")


def csv_records(report):
    historical = report["historical"]
    assessment = report["candidate_assessment"]
    groups = (
        ("historical", (("archive", {**{key: value for key, value in historical.items() if key != "yearly_baselines"},
                                     "archive_start": report["archive_start"], "archive_end": report["archive_end"],
                                     "timezone": report["timezone"]}),)),
        ("baseline", ((row["year"], row) for row in historical["yearly_baselines"])),
        ("forecast", ((f"{row['prediction_target']}/{row['model']}/{row['evaluation']}", row)
                      for row in report["forecasting"]["metrics"])),
        ("scenario", ((row["scenario"]["name"], row) for row in report["scenarios"])),
        ("ranking", (("policy", {key: value for key, value in assessment.items() if key != "candidates"}),)),
        ("candidate", ((row["cell_id"], row) for row in assessment["candidates"])),
        ("source", ((i, row) for i, row in enumerate(report["provenance"], 1))),
        ("limitation", ((i, {"description": text}) for i, text in enumerate(report["limitations"], 1))),
    )
    for section, rows in groups:
        for identifier, row in rows:
            for metric, value in leaf_values(row):
                yield section, identifier, metric, value, csv_unit(metric, row)


def csv_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def render_csv(report, handle):
    writer = csv.writer(handle)
    writer.writerow(("section", "record", "metric", "value", "unit"))
    writer.writerows(tuple(csv_cell(value) for value in row) for row in csv_records(report))


def write_report(report, path):
    """Export PDF, CSV, or JSON based on the destination suffix."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in (".json", ".csv", ".pdf"):
        raise ValueError("Report destination must end in .json, .csv or .pdf")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            if suffix == ".json":
                handle.write(json_text(report))
            elif suffix == ".csv":
                render_csv(report, handle)
        if suffix == ".pdf":
            from .pdf import write_pdf
            write_pdf(report, temporary)
        temporary.replace(path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
