"""Regenerate the browser itinerary fixtures using socket-free provider replays."""

from datetime import datetime
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.runtime import Settings
from test_backend import disabled_network
from test_planning import A, B, END, FIXTURE, START, SyntheticProviders, station
from transport.http import RequestBudget
from transport.scenario import synthetic_journey


class FixtureTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 1, 1, tzinfo=tz)


def plan(origin, destination, nlr, ors, **options):
    # Enable the two in-memory openers only. The replay clients have no network fallback.
    with TestClient(create_app(Settings(providers_enabled=True), providers={"nlr": nlr, "ors": ors})) as client:
        response = client.post("/api/v1/drive/itineraries", json={
            "origin": origin, "destination": destination, "vehicle": "compact",
            "options": {"corridor_sections": 1, **options},
        })
        response.raise_for_status()
        return response.json()


def write(path, data):
    (ROOT / path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main():
    with disabled_network(), patch("transport.http.datetime", FixtureTime):
        # Same example and search bounds as docs/charging_stop_planning.md.
        demo = plan(*synthetic_journey(FIXTURE), max_stops=2)
        assert len(demo["data"]["plan"]["itineraries"][0]["stops"]) == 2
        write("frontend/tests/trip-multi-fixture.json", demo)

        direct = SyntheticProviders(baseline=200000, geometry=(START, (1, 0.16), (2, -0.12), END))
        # Seed only the in-process ORS cache to exercise the cached-source label.
        direct.ors.directions((START, END), budget=RequestBudget(1, ors=1))
        single = SyntheticProviders([station(10, A, station_name="West Crossing"),
                                     station(20, B, power=70, ev_pricing="Ask host", station_name="East Crossing"),
                                     station(30, (2.6, 0.1), power=70, station_name="Ridge Station")],
            matrix=[[0, 130000, 150000, 230000, 300000], [140000, 0, 40000, 220000, 172000],
                    [150000, 40000, 0, 210000, 153000], [230000, 220000, 210000, 0, 120000],
                    [300000, 172000, 153000, 120000, 0]],
            paths={(START, A, END): [135000, 170000], (START, B, END): [152000, 157000]})
        unknown = SyntheticProviders([station(10, A, power=None)])
        infeasible = SyntheticProviders()
        states = {
            "direct": plan(START, END, direct.nlr, direct.ors),
            "single": plan(START, END, single.nlr, single.ors, max_stops=1),
            "infeasible": plan(START, END, infeasible.nlr, infeasible.ors, max_stops=0),
            "unknownPower": plan(START, END, unknown.nlr, unknown.ors),
        }
        assert [len(itinerary["stops"]) for itinerary in states["single"]["data"]["plan"]["itineraries"]] == [1, 1]
        assert states["single"]["data"]["plan"]["itineraries"][1]["estimated_charging_cost_usd"] is None
        write("frontend/tests/trip-fixtures.json", states)


if __name__ == "__main__":
    main()
