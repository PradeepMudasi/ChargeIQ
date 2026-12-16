"""Bounded analytical queries against a verified local serving snapshot."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from math import isfinite
from threading import RLock

from .catalog import DEFAULT_ROOT, DOCUMENTS, TABLES
from .snapshot import ServingError, Snapshot

MAX_LIMIT = 500
MAX_OFFSET = 100_000
ENUMS = {
    "scope": {"network", "station"},
    "season": {"all", "spring", "summer", "autumn", "winter"},
    "period_grain": {"month", "year"},
    "prediction_target": {"energy_kwh", "sessions"},
    "metric": {"energy_kwh", "sessions"},
    "evaluation": {"validation", "test"},
    "classification": {"spike", "drop", "within_threshold", "zero_mad", "insufficient_history"},
    "engine": {"mapreduce", "hive", "rdd", "dataframe"},
}
RANGES = {"weekday": (1, 7), "hour": (0, 23), "start_hour": (0, 23), "local_hour": (0, 23),
          "latitude": (-90, 90), "longitude": (-180, 180)}


@dataclass(frozen=True)
class Page:
    dataset: str
    data_kind: str
    content_id: str
    coverage: dict
    rows: tuple[dict, ...]
    limit: int
    offset: int
    next_offset: int | None


def window(limit, offset):
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ServingError("invalid_query", f"limit must be an integer from 1 to {MAX_LIMIT}.")
    if type(offset) is not int or not 0 <= offset <= MAX_OFFSET:
        raise ServingError("invalid_query", f"offset must be an integer from 0 to {MAX_OFFSET}.")


def date_value(value):
    if type(value) is date:
        return value
    if isinstance(value, str) and len(value) == 10:
        try:
            parsed = date.fromisoformat(value)
            if parsed.isoformat() == value:
                return parsed
        except ValueError:
            pass
    raise ServingError("invalid_query", "Dates must be ISO YYYY-MM-DD values.")


def filter_value(dataset, field, kind, value):
    if kind == "DATE":
        return date_value(value)
    if kind == "BOOLEAN":
        if type(value) is bool:
            return value
    elif kind == "BIGINT":
        if type(value) is int and -(2**63) <= value < 2**63:
            if field not in RANGES or RANGES[field][0] <= value <= RANGES[field][1]:
                return value
    elif kind.startswith(("DOUBLE", "DECIMAL")):
        low, high = RANGES.get(field, (-1e15, 1e15))
        if (type(value) in (int, float, Decimal) and (type(value) is not Decimal or value.is_finite())
                and low <= value <= high and isfinite(value)):
            return Decimal(str(value)) if kind.startswith("DECIMAL") else float(value)
    elif kind == "VARCHAR":
        allowed = None if dataset == "data_quality" else ENUMS.get(field)
        if (isinstance(value, str) and 0 < len(value) <= 180 and value.isprintable()
                and (allowed is None or value in allowed)):
            return value
    raise ServingError("invalid_query", f"Invalid value for filter {field}.", dataset)


def predicates(dataset, table, filters, date_from, date_to, bounds):
    conditions, parameters = [], []
    columns = dict(table.schema)
    if filters is not None:
        if not isinstance(filters, dict) or len(filters) > 8:
            raise ServingError("invalid_query", "Use at most eight named equality filters.", dataset)
        for field, value in filters.items():
            if field not in columns or columns[field].endswith("[]"):
                raise ServingError("invalid_query", "Unknown or unsupported filter field.", dataset)
            if value is None:
                conditions.append(f'"{field}" IS NULL')
            else:
                conditions.append(f'"{field}" = ?')
                parameters.append(filter_value(dataset, field, columns[field], value))
    if date_from is not None or date_to is not None:
        if table.date_column is None:
            raise ServingError("invalid_query", "This dataset has no date range filter.", dataset)
        start = date_value(date_from) if date_from is not None else None
        end = date_value(date_to) if date_to is not None else None
        if start and end and start > end:
            raise ServingError("invalid_query", "The start date is after the end date.", dataset)
        for value, operator in ((start, ">="), (end, "<=")):
            if value is not None:
                conditions.append(f'"{table.date_column}" {operator} ?')
                parameters.append(value)
    if bounds is not None:
        if not {"latitude", "longitude"} <= columns.keys() or not isinstance(bounds, (tuple, list)) or len(bounds) != 4:
            raise ServingError("invalid_query", "Use bounds as west, south, east, north on a geographic dataset.", dataset)
        west, south, east, north = [filter_value(dataset, field, "DOUBLE", value) for field, value in zip(
            ("longitude", "latitude", "longitude", "latitude"), bounds)]
        if west > east or south > north:
            raise ServingError("invalid_query", "Bounds must not reverse coordinates or cross the antimeridian.", dataset)
        conditions.extend(('"longitude" BETWEEN ? AND ?', '"latitude" BETWEEN ? AND ?'))
        parameters.extend((west, east, south, north))
    return (" WHERE " + " AND ".join(conditions)) if conditions else "", parameters


class AnalyticalService:
    """Local-only DuckDB connections with schema checks and no arbitrary SQL endpoint."""

    def __init__(self, root=DEFAULT_ROOT, *, max_age_hours=None):
        self.snapshot = Snapshot(root, max_age_hours=max_age_hours)
        self._conn = None
        self._duckdb = None
        self._schema_stamps = {}
        self._lock = RLock()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
                self._schema_stamps.clear()

    def _connection(self):
        if self._conn is None:
            try:
                import duckdb
            except ImportError:
                raise ServingError("engine_unavailable", "Install DuckDB from serving/requirements.txt.") from None
            self._duckdb = duckdb
            options = {"autoinstall_known_extensions": "false", "autoload_known_extensions": "false",
                       "allow_unsigned_extensions": "false", "threads": "2", "memory_limit": "256MB",
                       "temp_directory": ""}
            generation = self.snapshot.root / "snapshots" / self.snapshot.manifest["generation"]
            conn = None
            try:
                conn = duckdb.connect(":memory:", config=options)
                conn.execute("SET allowed_directories = ?", [[generation.as_posix()]])
                conn.execute("SET enable_external_access = false")
                conn.execute("SET lock_configuration = true")
            except duckdb.Error:
                if conn is not None:
                    conn.close()
                raise ServingError("engine_unavailable", "DuckDB could not start in local-only mode.") from None
            self._conn = conn
        return self._conn

    def _table(self, dataset):
        path, stamp = self.snapshot.file_path(dataset)
        conn = self._connection()
        source = path.as_posix()
        if self._schema_stamps.get(dataset) != stamp:
            try:
                actual = tuple((row[0], row[1]) for row in conn.execute(
                    "DESCRIBE SELECT * FROM read_parquet(?, hive_partitioning=false)", [source]).fetchall())
                rows, = conn.execute(
                    "SELECT count(*) FROM read_parquet(?, hive_partitioning=false)", [source]).fetchone()
            except self._duckdb.Error:
                raise ServingError("corrupt_dataset", "DuckDB could not read the local Parquet file.", dataset) from None
            if actual != TABLES[dataset].schema or rows != self.snapshot.manifest["datasets"][dataset]["rows"]:
                raise ServingError("schema_mismatch", "Parquet schema or row count differs from the contract.", dataset)
            self._schema_stamps[dataset] = stamp
        return conn, source

    def query(self, dataset, *, filters=None, date_from=None, date_to=None, bounds=None,
              sort=None, descending=False, limit=50, offset=0):
        if not isinstance(dataset, str) or dataset not in TABLES:
            raise ServingError("unknown_dataset", "Unknown queryable analytical dataset.", dataset)
        window(limit, offset)
        table = TABLES[dataset]
        if type(descending) is not bool or (sort is not None and sort not in table.names):
            raise ServingError("invalid_query", "Sort must name a field in this dataset.", dataset)
        if sort is not None and dict(table.schema)[sort].endswith("[]"):
            raise ServingError("invalid_query", "Sorting by an array field is unsupported.", dataset)
        where, params = predicates(dataset, table, filters, date_from, date_to, bounds)
        leading = sort if sort is not None else table.key[0]
        directions = [f'"{leading}" {"DESC" if descending else "ASC"} NULLS LAST']
        directions.extend(f'"{field}" ASC NULLS LAST' for field in table.key if field != leading)
        order = ", ".join(directions)
        with self._lock:
            conn, source = self._table(dataset)
            try:
                values = conn.execute(f"SELECT * FROM read_parquet(?, hive_partitioning=false)"
                                      f"{where} ORDER BY {order} LIMIT ? OFFSET ?",
                                      [source, *params, limit + 1, offset]).fetchall()
            except self._duckdb.Error:
                raise ServingError("query_failed", "DuckDB could not complete the bounded query.", dataset) from None
        rows = tuple(dict(zip(table.names, row)) for row in values[:limit])
        return self._page(dataset, rows, limit, offset, len(values) > limit)

    def _page(self, dataset, rows, limit, offset, more):
        record = self.snapshot.manifest["datasets"][dataset]
        kind = "exploratory_historical_assessment" if dataset == "decision_inputs" else record["kind"]
        following = offset + limit if more and offset + limit <= MAX_OFFSET else None
        return Page(dataset, kind, self.snapshot.manifest["content_id"], record["coverage"],
                    rows, limit, offset, following)

    def status(self, *, verify=False):
        manifest = self.snapshot.manifest
        datasets = {}
        with self._lock:
            for name, record in sorted(manifest["datasets"].items()):
                try:
                    self.snapshot.file_path(name)
                    if verify:
                        if name == "transport_history":
                            self.history()
                        elif name in DOCUMENTS:
                            self.snapshot.document(name)
                        else:
                            self._table(name)
                    health = {"status": "verified" if verify else "checksum_verified"}
                except ServingError as exc:
                    health = {"status": "unavailable", "error": exc.as_dict()}
                datasets[name] = {**record, **health}
        return {
            "status": "ready" if all(item["status"] != "unavailable" for item in datasets.values()) else "degraded",
            "content_id": manifest["content_id"], "exported_at": manifest["exported_at"],
            "age_hours": self.snapshot.age_hours, "archive": manifest["archive"],
            "payload_bytes": sum(record["bytes"] for record in datasets.values()), "datasets": datasets,
        }

    def history(self):
        from transport.history import HistoricalCatalog

        self.snapshot.document("transport_history")
        path, _ = self.snapshot.file_path("transport_history")
        try:
            return HistoricalCatalog.load(path)
        except ValueError:
            raise ServingError("schema_mismatch", "Invalid historical site catalog.", "transport_history") from None

    def transportation(self, nlr, ors):
        """Reuse the existing service with caller-supplied cache or fixture clients."""
        from transport.transportation import TransportationService

        return TransportationService(nlr, ors, self.history())

    def station_history(self, registry_payload):
        """Match an already supplied AFDC station row without requesting provider data."""
        from transport.history import historical_intelligence
        from transport.nlr import station

        try:
            normalized = station(registry_payload)
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            raise ServingError("invalid_query", "Expected an AFDC electric station object.") from None
        return {"registry_kind": "external_registry_supplied_by_caller", "station_id": normalized.station_id,
                "historical": historical_intelligence(normalized, self.history())}

    def rankings(self, *, study=None, limit=50, offset=0):
        from decision_support.ranking import assess_candidates

        window(limit, offset)
        data = self.snapshot.document("decision_inputs")
        options = {} if study is None else {"policy": study.evidence, "perturbation": study.perturbation,
                                            "top_k": study.top_k}
        weights = data["default_weights"] if study is None or study.weights is None else study.weights
        ranking = assess_candidates(data["candidates"], weights, **options)
        rows = ranking.pop("candidates")
        return {"assessment": ranking, "page": self._page(
            "decision_inputs", tuple(rows[offset:offset + limit]), limit, offset, len(rows) > offset + limit)}

    def simulate(self, study):
        from decision_support.reports import run_simulations

        return run_simulations(self.snapshot.document("decision_inputs"), study)
