"""Offline Phase 9C financial, capacity, ranking and output tests."""

from dataclasses import asdict, replace
import csv
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from importlib.util import find_spec

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from decision_support.model import (Baseline, Capacity, Economics, Emissions, Scenario, StressFactors,
                                    estimate_capacity, simulate)
from decision_support.ranking import COMPONENTS, EvidencePolicy, assess_candidates, rank_candidates
from decision_support.reports import Study, build_report, json_text, write_report
from transport.history import (ARCHIVE_END, ARCHIVE_START, CATALOG_VERSION, TIME_ZONE,
                               HistoricalAnchor, HistoricalSite, HistoricalSummary)

BASE = Baseline(
    year=2019, first_date="2019-01-01", last_date="2019-12-31", calendar_days=365, partial_year=False,
    sessions=365, total_energy_kwh=1460, distinct_observed_ports=1, arrival_days=365,
    valid_connection_count=365, connection_total_seconds=2628000, occupied_port_seconds=2304000,
    positive_occupancy_days=300, peak_occupied_ports=1,
)
CAP = Capacity(1, 4, 3, .5, .8)
ECON = Economics("USD", 100, 50, .1, 20, 10, 1)
ENV = Emissions(.3, .6, .5)
WEIGHTS = {key: 1 for key in COMPONENTS}


def cell(identifier, demand=.55, occupancy=.5, **changes):
    return {
        "cell_id": identifier, "latitude": 0, "longitude": 1, "grid_m": 400, "demand": demand,
        "occupancy": occupancy, "distance": .4, "infrastructure_scarcity": .5,
        "positive_trend": .3, "coverage": .7, "nearby_device_observed_days": 55,
        "nearby_sessions": 110, "nearby_sites": 2, "nearby_energy_kwh": "400.25",
        "nearby_occupied_port_seconds": 303120, "nearest_site_m": 320, "search_radius_m": 800,
        "matched_energy_growth": "0.3", **changes,
    }


class CapacityTests(unittest.TestCase):
    def test_baseline_average_and_exact_capacity_boundary(self):
        base = estimate_capacity(BASE, CAP, Scenario("Reference"))
        self.assertEqual(BASE.mean_connection_hours, 2)
        self.assertEqual(BASE.mean_energy_kwh, 4)
        self.assertEqual(base.theoretical_open_port_hours, 1460)
        self.assertEqual(base.theoretical_nameplate_kwh, 4380)
        self.assertEqual(base.planned_usable_port_hours, 730)
        self.assertEqual(base.served_sessions, 365)
        self.assertEqual(base.required_ports, 1)
        self.assertEqual(base.modeled_utilization, .5)

    def test_growth_shortfall_and_expansion(self):
        short = estimate_capacity(BASE, CAP, Scenario("Growth", demand_multiplier=2))
        expanded = estimate_capacity(BASE, CAP, Scenario("Expanded", demand_multiplier=2, added_ports=1))
        self.assertEqual(short.status, "capacity_shortfall")
        self.assertEqual((short.required_ports, short.additional_ports_required), (2, 1))
        self.assertEqual((short.served_sessions, short.unserved_sessions), (365, 365))
        self.assertEqual(short.unserved_kwh, 1460)
        self.assertEqual(short.demand_utilization, 1)
        self.assertEqual(expanded.status, "within_planned_capacity")
        self.assertEqual((expanded.served_sessions, expanded.unserved_sessions), (730, 0))

    def test_demand_duration_and_energy_multipliers_are_separate(self):
        outcome = estimate_capacity(BASE, CAP, Scenario("Changes", .5, 1.5, 1.25))
        self.assertEqual(outcome.estimated_demand_sessions, 182.5)
        self.assertEqual(outcome.mean_connection_hours, 3)
        self.assertEqual(outcome.mean_delivered_kwh_per_session, 5)
        self.assertEqual(outcome.requested_connection_port_hours, 547.5)
        self.assertEqual(outcome.requested_delivered_kwh, 912.5)

    def test_more_ports_do_not_fix_an_infeasible_session(self):
        outcome = estimate_capacity(BASE, CAP, Scenario("Energy constrained", energy_multiplier=2, added_ports=10))
        self.assertEqual(outcome.status, "session_energy_exceeds_connection_time")
        self.assertIsNone(outcome.required_ports)
        self.assertIsNone(outcome.additional_ports_required)
        self.assertEqual(outcome.served_sessions, 0)
        self.assertEqual(outcome.unserved_kwh, 2920)

    def test_zero_length_sessions_never_create_unlimited_capacity(self):
        outcome = estimate_capacity(BASE, CAP, Scenario("Zero hours", duration_multiplier=0, energy_multiplier=0))
        self.assertEqual(outcome.status, "zero_connection_time")
        self.assertIsNone(outcome.required_ports)
        self.assertEqual(outcome.unserved_sessions, 365)

    def test_zero_demand_and_zero_installed_ports(self):
        cap = replace(CAP, existing_ports=0)
        outcome = simulate(BASE, cap, Scenario("Closed", demand_multiplier=0), economics=ECON)
        self.assertEqual(outcome["estimate"]["status"], "zero_demand")
        self.assertEqual(outcome["estimate"]["required_ports"], 0)
        self.assertEqual(outcome["estimate"]["served_sessions"], 0)
        self.assertIsNone(outcome["estimate"]["modeled_utilization"])
        self.assertIsNone(outcome["economics"]["operating_margin_pct"])
        self.assertIsNone(outcome["economics"]["operating_break_even_tariff_per_delivered_kwh"])
        full = estimate_capacity(BASE, cap, Scenario("Demand with no ports"))
        self.assertEqual(full.unserved_sessions, 365)
        self.assertEqual(full.required_ports, 1)

    def test_missing_duration_evidence_is_a_structured_input_error(self):
        missing = replace(BASE, valid_connection_count=0, connection_total_seconds=0)
        with self.assertRaisesRegex(ValueError, "valid connection-duration evidence"):
            estimate_capacity(missing, CAP, Scenario("Unknown duration"))

    def test_partial_year_uses_its_own_calendar_denominator(self):
        partial = replace(BASE, first_date="2019-12-22", calendar_days=10, partial_year=True, arrival_days=9,
                          positive_occupancy_days=9)
        outcome = estimate_capacity(partial, CAP, Scenario("Partial year"))
        self.assertEqual(outcome.theoretical_open_port_hours, 40)
        self.assertEqual(outcome.modeled_days, 10)

    def test_assumption_validation(self):
        for factory in (
            lambda: replace(BASE, calendar_days=364), lambda: replace(CAP, existing_ports=True),
            lambda: replace(CAP, open_hours_per_day=25), lambda: replace(CAP, utilization_target=0),
            lambda: replace(CAP, grid_to_vehicle_efficiency=1.01), lambda: Scenario("Bad", demand_multiplier=-1),
            lambda: Scenario("Bad", added_ports=1.5), lambda: StressFactors(demand=(1.1, 1.2)),
            lambda: replace(ENV, displacement_fraction=1.1), lambda: replace(ECON, currency="usd"),
            lambda: replace(ECON, electricity_per_grid_kwh=float("nan")),
        ):
            with self.subTest(factory=factory), self.assertRaises(ValueError):
                factory()

    def test_stress_corners_are_reproducible_and_uncertainty_keeps_null_cases(self):
        scenario = Scenario("Demand stress", demand_multiplier=2)
        bounds = StressFactors(demand=(.5, 1.5), duration=(.5, 1.5), energy=(.5, 2))
        first = simulate(BASE, CAP, scenario, stress=bounds)
        self.assertEqual(first, simulate(BASE, CAP, scenario, stress=bounds))
        self.assertEqual(first["uncertainty"]["cases"], 9)
        required = first["uncertainty"]["metrics"]["required_ports"]
        self.assertEqual(required, {"min": 1, "max": 5, "unavailable_cases": 2})
        self.assertEqual(first["observed_baseline"]["occupied_port_seconds"], 2304000)
        self.assertEqual(first["modeled_historical_demand_reference"]["theoretical_open_port_hours"], 1460)


class EconomicAndEnvironmentalTests(unittest.TestCase):
    def test_cost_grid_energy_revenue_and_incremental_payback(self):
        result = simulate(BASE, CAP, Scenario("Expanded", demand_multiplier=2, added_ports=1),
                          economics=ECON, emissions=ENV)
        finance = result["economics"]
        self.assertEqual(result["estimate"]["grid_input_kwh"], 3650)
        self.assertEqual(finance["electricity_expense"], 365)
        self.assertEqual(finance["maintenance_expense"], 50)
        self.assertEqual(finance["revenue"], 2920)
        self.assertEqual(finance["operating_margin"], 2505)
        self.assertEqual(finance["annual_incremental_operating_margin"], 1257.5)
        self.assertAlmostEqual(finance["simple_payback_years"], 150 / 1257.5)
        self.assertAlmostEqual(finance["operating_break_even_tariff_per_delivered_kwh"], 415 / 2920)
        self.assertAlmostEqual(result["sustainability"]["net_avoided_kg_co2e"], -219)

    def test_negative_margin_and_no_positive_incremental_payback(self):
        expensive = replace(ECON, electricity_per_grid_kwh=.5, tariff_per_delivered_kwh=.2)
        result = simulate(BASE, CAP, Scenario("Expanded", added_ports=1), economics=expensive)
        self.assertLess(result["economics"]["operating_margin"], 0)
        self.assertLess(result["economics"]["annual_incremental_operating_margin"], 0)
        self.assertIsNone(result["economics"]["simple_payback_years"])
        self.assertEqual(result["economics"]["payback_status"], "no_positive_incremental_margin")

    def test_no_market_or_environmental_assumptions_are_invented(self):
        result = simulate(BASE, CAP, Scenario("No optional factors"))
        self.assertIsNone(result["economics"])
        self.assertIsNone(result["sustainability"])
        self.assertIsNone(result["uncertainty"])


class RankingTests(unittest.TestCase):
    def test_contributions_and_weight_sensitivity_can_change_ranks(self):
        weights = dict.fromkeys(COMPONENTS, 0)
        weights.update(demand=1, occupancy=1)
        assessment = assess_candidates([cell("a", .95, .25), cell("b", .4, .75)], weights,
                                       perturbation=.5, top_k=1)
        a, b = assessment["candidates"]
        self.assertEqual((a["cell_id"], b["cell_id"]), ("a", "b"))
        self.assertEqual(a["score"], sum(a["weighted_contributions"].values()))
        self.assertEqual(a["ranking_drivers"][0]["component"], "demand")
        self.assertEqual(a["sensitivity"]["worst_rank"], 2)
        self.assertEqual(b["sensitivity"]["best_rank"], 1)
        self.assertEqual(len(assessment["weight_cases"]), 5)

    def test_evidence_gates_and_optional_trend(self):
        rows = [cell("few", nearby_sessions=1), cell("missing", positive_trend=None, matched_energy_growth=None)]
        results = rank_candidates(rows, WEIGHTS, EvidencePolicy(min_sessions=10))
        self.assertTrue(all(result["score"] is None for result in results))
        self.assertIn("missing matched-year trend", results[1]["evidence_flags"])
        result, = rank_candidates(rows[1:], {**WEIGHTS, "positive_trend": 0},
                                  EvidencePolicy(require_matched_trend=False))
        self.assertEqual(result["status"], "scored")
        self.assertIsNone(result["components"]["positive_trend"])
        self.assertEqual(result["weighted_contributions"]["positive_trend"], 0)

    def test_weight_and_component_validation(self):
        for weights in ({}, dict.fromkeys(COMPONENTS, 0), {**WEIGHTS, "distance": -1}):
            with self.subTest(weights=weights), self.assertRaises(ValueError):
                rank_candidates([cell("a")], weights)
        with self.assertRaises(ValueError):
            rank_candidates([cell("a", demand=1.01)], WEIGHTS)
        with self.assertRaises(ValueError):
            rank_candidates([cell("a"), cell("a")], WEIGHTS)

    def test_ties_use_stable_cell_id_order(self):
        results = rank_candidates([cell("b"), cell("a")], WEIGHTS)
        self.assertEqual([item["cell_id"] for item in results], ["a", "b"])


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        snapshot = {"version": 1, "archive_start": ARCHIVE_START, "archive_end": ARCHIVE_END,
                    "timezone": TIME_ZONE, "baselines": [asdict(BASE)], "candidates": [cell("fixture-grid")],
                    "default_weights": WEIGHTS, "sources": {"grid": "hdfs:///synthetic/grid"}}
        environment = {"sessions": 365, "reported_ghg_rows": 360, "missing_ghg_rows": 5,
                       "reported_gasoline_rows": 350, "missing_gasoline_rows": 15,
                       "reported_ghg_savings_kg": "72.00", "reported_gasoline_savings_gallons": "5.00"}
        summary = HistoricalSummary("2019-01-01", "2019-12-31", 1, 1, 365, 1460, 4, 365,
                                    365, 7200, 365, 7000, 300, 7200, 2304000, .09, 1)
        site = HistoricalSite("synthetic", (HistoricalAnchor("Fixture", None, None, None, None, 1, 0, ()),),
                              summary, ())
        catalog = {"version": CATALOG_VERSION, "archive_start": ARCHIVE_START, "archive_end": ARCHIVE_END,
                   "timezone": TIME_ZONE, "sites": [asdict(site)]}
        for filename, data in (("phase9c_inputs.json", snapshot), ("transport_history.json", catalog),
                               ("hive_report.json", {"additional_results": {"environmental_estimates": environment}})):
            (self.directory / filename).write_text(json.dumps(data), encoding="utf-8")
        (self.directory / "forecast_model_comparison.csv").write_text(
            "prediction_target,model,evaluation,rows,mae,rmse,r2,wape_pct,bias,mae_improvement_vs_seasonal_pct,recommended\n"
            "energy_kwh,seasonal_naive,test,366,10,15,0.2,8,-1,0,True\n", encoding="utf-8")
        self.study = Study(2019, CAP, (Scenario("=Fixture growth", 2, added_ports=1),), ECON, ENV, StressFactors())

    def test_csv_and_json_include_provenance_and_each_report_section(self):
        report = build_report(self.study, self.directory)
        self.assertEqual(json_text(report), json_text(build_report(self.study, self.directory)))
        data = self.directory / "report.json"
        table = self.directory / "report.csv"
        write_report(report, data)
        write_report(report, table)
        decoded = json.loads(data.read_text(encoding="utf-8"))
        self.assertEqual(decoded["historical"]["sessions"], 365)
        self.assertEqual(decoded["forecasting"]["metrics"][0]["mae"], 10)
        self.assertEqual(decoded["scenarios"][0]["data_kind"], "hypothetical_scenario")
        with table.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertTrue({"source", "historical", "candidate", "scenario", "forecast"} <=
                        {row["section"] for row in rows})
        self.assertTrue(any(row["metric"] == "components.demand" and row["unit"] == "fraction" for row in rows))
        self.assertTrue(any(row["metric"] == "mae" and row["unit"] == "kWh/day" for row in rows))
        self.assertTrue(any(row["record"] == "'=Fixture growth" for row in rows))
        self.assertEqual(len(report["provenance"][0]["sha256"]), 64)

    def test_pdf_dependency_failure_preserves_an_existing_output(self):
        report = build_report(self.study, self.directory)
        path = self.directory / "report.pdf"
        path.write_bytes(b"original")
        with patch.dict(sys.modules, {"fpdf": None}):
            with self.assertRaisesRegex(RuntimeError, "optional PDF dependency"):
                write_report(report, path)
        self.assertEqual(path.read_bytes(), b"original")

    @unittest.skipUnless(find_spec("fpdf"), "Optional offline PDF dependency is required")
    def test_pdf_sections_and_page_structure(self):
        path = self.directory / "report.pdf"
        write_report(build_report(self.study, self.directory), path)
        raw = path.read_bytes()
        self.assertTrue(raw.startswith(b"%PDF-"))
        self.assertTrue(raw.rstrip().endswith(b"%%EOF"))
        self.assertIn(b"xref", raw)
        for heading in ("Historical archive", "Forecast performance", "Exploratory candidate rankings",
                        "Capacity scenarios", "Assumptions and provenance"):
            self.assertIn(heading.encode(), raw)

    def test_unknown_year_and_unknown_export_format_are_errors(self):
        with self.assertRaisesRegex(ValueError, "Choose a baseline year"):
            build_report(replace(self.study, year=1901), self.directory)
        with self.assertRaisesRegex(ValueError, "Report destination"):
            write_report({}, self.directory / "report.docx")


if __name__ == "__main__":
    unittest.main()
