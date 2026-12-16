# ChargeIQ Phase 9B.1 transport integration

Run from the repository root with Python 3.10 or newer. The transport module uses the Python standard library. Set `NLR_API_KEY` and `ORS_API_KEY` in the root `.env` using `.env.example` as a template. A process environment variable takes precedence over its file entry. Each CLI command loads only the credentials for the services it uses.

## CLI

```powershell
python -B -m transport nearby -122.1430 37.4419 --radius-miles 5 --limit 5
python -B -m transport nearby -122.1430 37.4419 --connector J1772COMBO --level dc_fast --limit 5
python -B -m transport details 397996
python -B -m transport geocode "1213 Newell Road, Palo Alto, CA" --country USA --limit 1
python -B -m transport route "San Francisco, California" "San Jose, California" --country USA --stations --distance-miles 2 --limit 5
python -B -m transport route "San Francisco, California" "San Jose, California" --via "Palo Alto, California" --country USA
python -B -m transport matrix "San Francisco, California" "San Jose, California" --country USA
python -B tests/test_transport.py
```

The CLI writes JSON results and per-provider HTTP attempt counts to stdout. It writes structured errors to stderr and exits with code 1 for provider errors or code 2 for invalid input. Routing from place text uses the first geocoder result. Use specific addresses or a country filter when a name is ambiguous.

## Python clients and schemas

- `transport.nlr.NlrClient` exposes `nearby(longitude, latitude)`, `details(station_id)`, and `along_route(geometry)`. Searches default to public access and AFDC registry status `E` (operational). `StationFilters` accepts access `public`, `private`, or `all`; status `E`, `P`, `T` (comma-separated when needed), or `all`; connector codes such as `J1772COMBO` (CCS), `TESLA` (NACS), or `all`; and level `1`, `2`, `dc_fast`, or `all`. Multiple connector codes match any selected connector. Public sites can still restrict access to patrons.
- `transport.ors.OrsClient` exposes `geocode(text)`, `directions(coordinates)`, and `matrix(coordinates)`. Geocoding returns the underlying Pelias data source when supplied. Matrix source and destination index lists are optional, and output rows and columns follow those lists. Distances are in meters, durations are in seconds, and coordinates always use longitude then latitude. Matrix cells are null when the provider cannot determine a value.
- `transport.service.drive` accepts ordered text locations or coordinate pairs. `discover_corridor` submits the resulting driving GeoJSON LineString to NLR as a WKT LineString. Corridor distances describe proximity to the route in miles. Road detour times and distances are outside this phase.
- Station responses preserve nullable metadata, including hours, pricing, connector types, port counts and any published per-unit connector power. Hours and pricing are verbatim registry text. Registry status describes the station's lifecycle. Connector and charging-level filters operate at the station level. Use the charging-unit records to see which connectors a particular unit supports when the registry supplies that detail.
- Results carry provider identity and UTC retrieval time in `source`. Station `registry_updated_at` and `last_confirmed_on` are separate AFDC fields. Search `total_results` can exceed the number of station records returned under `limit`.

## Provider contracts and limits

| Provider operation | Request | Authentication |
| --- | --- | --- |
| AFDC nearby | `GET https://developer.nlr.gov/api/alt-fuel-stations/v1/nearest.json` with coordinates, radius and filters in the query | `X-Api-Key` header |
| AFDC details | `GET https://developer.nlr.gov/api/alt-fuel-stations/v1/{id}.json` | `X-Api-Key` header |
| AFDC route corridor | `POST https://developer.nlr.gov/api/alt-fuel-stations/v1/nearby-route.json` with a URL-encoded form containing WKT, corridor distance and filters | `X-Api-Key` header |
| HeiGIT geocoding | `GET https://api.heigit.org/pelias/v1/search` with `text`, `size` and optional `boundary.country` query fields | `Authorization` header containing the API key |
| HeiGIT directions | `POST https://api.heigit.org/openrouteservice/v2/directions/driving-car/geojson` with JSON `coordinates` and `Accept: application/geo+json` | `Authorization` header containing the API key |
| HeiGIT matrix | `POST https://api.heigit.org/openrouteservice/v2/matrix/driving-car` with JSON `locations`, `sources`, `destinations`, `metrics` and `units` | `Authorization` header containing the API key |

AFDC supports nearby radii up to 500 miles and route corridors up to 100 miles. NLR documents a default rolling quota of 1,000 requests per hour per key across its APIs, subject to service-specific limits. [Nearby](https://developer.nlr.gov/docs/transportation/alt-fuel-stations-v1/nearest/) · [Details](https://developer.nlr.gov/docs/transportation/alt-fuel-stations-v1/get/) · [Corridor](https://developer.nlr.gov/docs/transportation/alt-fuel-stations-v1/nearby-route/) · [Authentication](https://developer.nlr.gov/docs/api-key/) · [Rate limits](https://developer.nlr.gov/docs/rate-limits/)

HeiGIT’s free Standard plan lists daily and per-minute limits of 3,000 and 100 for geocoding, 2,000 and 40 for directions, and 500 and 40 for matrix calls. The integration caps directions at 50 input positions and matrices at 3,500 origin–destination pairs. The provider can also impose route-length and graph restrictions. ORS results include HeiGIT and OpenStreetMap attribution. [API playground](https://playground.heigit.org/) · [Standard plan](https://account.heigit.org/info/plans) · [Request restrictions](https://staging.openrouteservice.org/restrictions/) · [Hostname migration](https://ask.openrouteservice.org/t/url-api-openrouteservice-org-removed/8189)

## Reliability and storage

Each attempt uses a 10-second socket timeout by default. The client makes up to three attempts for transient connection failures, timeouts and selected HTTP failures. HTTP 429 is surfaced as `rate_limited`. A `Retry-After` value up to five seconds can be honored within the attempt budget. Longer waits are returned in the structured error. Errors expose provider, operation, code, optional HTTP status and optional retry delay. Credentials travel in HTTPS headers. Redirects are disabled and error output omits request URLs, headers and provider messages.

Successful AFDC responses use a 15-minute in-memory TTL. HeiGIT licenses ORS routing results under CC BY-SA 4.0, and directions and matrices use a five-minute TTL. Geocoding requests bypass the cache so address query text and results from the different Pelias data sources are discarded after each lookup. Each client holds up to 128 entries. Cache hits preserve the original retrieval timestamp and set `cache_hit`. Set `cache_seconds=0` on either client to bypass caching. The implementation writes no cache files. Git ignores `.env`, local credential variants, and generated `outputs/`. [NLR terms](https://developer.nlr.gov/terms/) · [HeiGIT terms and attribution](https://account.heigit.org/info/tos)
