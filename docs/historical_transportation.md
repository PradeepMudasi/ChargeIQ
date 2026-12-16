# ChargeIQ Phase 9B.3 historical transportation services

## Historical export

Run the export from the repository root as the owner of the private local HDFS publication.

```powershell
spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false advanced/export_transport_history.py
python -B tests/test_transport_history.py
```

The exporter reads validated Phase 9A sites, station metadata, all-season activity, daily technology facts, and verified connection segments. It reconciles sessions, delivered energy, and occupied-port seconds against the existing site publication. It validates and atomically publishes versioned JSON at `outputs/transport_history.json`. Load that file once per service instance using `HistoricalCatalog.load`. Ordinary requests need only Python's standard library. The export contains site IDs and public facility descriptors. It omits device and port identifiers, driver fields, individual sessions, and credentials.

## Matching rules

Each match compares an AFDC listing with a single coherent historical device anchor. Coordinates are compared using Haversine distance. The initial search includes only anchors within 150 m. Address comparison requires a numbered street after case, punctuation, direction and street-suffix normalization. When present, known city, state, country and numbered street values must agree. Names are compared as exact substantive token sets after removing EV branding terms and the leading city label. Facility numbers are retained. Equipment comparison uses recognized AFDC and historical connector aliases.

| Confidence | Evidence |
| --- | --- |
| High | Numbered street and substantive name agree within 150 m. |
| Moderate | Numbered street agrees within 75 m. |
| Moderate | Substantive name and recognized connector agree within 40 m when at least one numbered street is missing. |

Proximity alone cannot qualify. Missing coordinates or weak identity evidence return `unmatched`. If two site groups qualify, the result is `ambiguous` and includes their evidence without serving either profile. An accepted result identifies a geographical site group. Historical connector agreement is corroboration because equipment may change. The integration checks vehicle compatibility separately against the AFDC registry equipment.

## Historical metrics and limitations

The archive spans July 29, 2011 through December 31, 2020, Pacific time. Each site has its own observed first and last arrival dates and distinct days sampled. The weekday/hour patterns use ISO weekdays and Pacific local clock hours. Arrival counts sum station activity to the site. Average arrivals divide by site days having recorded arrivals and a real occurrence of that local hour. Occupancy means divide verified port-seconds by the real clock hours on dates with positive site occupancy. Fall-back clock hours contribute twice to that hourly denominator.

Site peaks come from simultaneous weighted device segments. Mean delivered kWh uses session count, and mean charging and connection seconds use their own validity counts. The model retains the Phase 9A sampling and ranking thresholds. Each ranked weekday/hour needs at least 12 observed arrival days and 12 observed occupancy days. A site needs at least eight adequately sampled buckets with differing activity. The lowest and highest quarters by mean occupied ports, then mean arrivals, are quieter and busier. Sparse profiles preserve counts and nulls without adding activity labels.

The archive represents a historical sample of Palo Alto-area sites. Connection occupancy includes connected idle time and does not measure charger uptime or the fraction of installed capacity in use. AFDC registry status describes a listing's lifecycle. Historical observations cannot establish current availability, current pricing, or a predicted wait time.

## Service interfaces

```python
from dataclasses import asdict

from transport.history import HistoricalCatalog
from transport.nlr import NlrClient
from transport.ors import OrsClient
from transport.transportation import TransportationService
from transport.vehicle import EXAMPLE_VEHICLES

catalog = HistoricalCatalog.load("outputs/transport_history.json")
service = TransportationService(NlrClient(), OrsClient(), catalog)
result = service.details(397996, vehicle=EXAMPLE_VEHICLES["compact"])
payload = asdict(result)
```

The example permits zero HTTP attempts. A cold cache returns `budget_exhausted` with configured credentials. Callers can provide a shared `RequestBudget` to bound authorized calls and retries. Lookup and routing behavior comes from the existing transport clients. A service may be created without a catalog and will return `catalog_unavailable` for the historical field.

| Method | Data |
| --- | --- |
| `nearby(location, vehicle=..., budget=...)` | AFDC registry summaries, connector compatibility, nullable prices and per-station historical intelligence. Location can be a coordinate pair or place text. |
| `details(station_id, vehicle=..., budget=...)` | Registry provenance and station intelligence for one AFDC ID. |
| `route(locations, vehicle=..., corridor=True, budget=...)` | Routed geometry, optional trip energy, and optionally enriched corridor results. A failed corridor preserves the route and returns `partial`. |
| `plan(origin, destination, vehicle, options=..., budget=...)` | The existing reserve-validated plan and historical enrichment for recommended stops. Enrichment uses the registry rows already discovered by the planner. |

Responses carry a status, data, credential-free provider errors, and cumulative attempt counts for the supplied budget. Invalid parameters raise `ValueError`. Historical lookup status is independent of routing feasibility and never changes itinerary scoring. The original Phase 9B.1 and 9B.2 CLI behavior is preserved. See the separate [pending live verification procedure](phase9b3_live_verification.md).
