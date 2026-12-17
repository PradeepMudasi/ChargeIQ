"""Content-addressed storage and validation for local serving generations."""

from dataclasses import fields
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4

from .catalog import ARCHIVE, CANDIDATE_KEYS, DEFAULT_ROOT, DOCUMENTS, DOCUMENT_SCHEMAS, TABLES, VERSION


class ServingError(Exception):
    def __init__(self, code, message, dataset=None):
        super().__init__(message)
        self.code = code
        self.dataset = dataset

    def as_dict(self):
        return {"code": self.code, "message": str(self), "dataset": self.dataset}


def digest(path):
    checksum = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def canonical(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n").encode()


def parse_json(path, maximum):
    with path.open("rb") as handle:
        data = handle.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("Serving document exceeds the size limit")
    try:
        result = json.loads(data)
    except RecursionError:
        raise ValueError("Serving JSON nesting exceeds the supported depth") from None
    if not isinstance(result, dict):
        raise ValueError("Expected a serving JSON object")
    return result


def expected(dataset):
    if isinstance(dataset, str) and dataset in TABLES:
        table = TABLES[dataset]
        return {"path": f"{table.group}/{dataset}.parquet", "format": "parquet", "schema": dict(table.schema),
                "kind": table.kind, "source": table.source}
    if isinstance(dataset, str) and dataset in DOCUMENTS:
        group, kind, source, _ = DOCUMENTS[dataset]
        return {"path": f"{group}/{dataset}.json", "format": "json", "schema": DOCUMENT_SCHEMAS[dataset],
                "kind": kind, "source": source}
    raise ServingError("unknown_dataset", "Unknown analytical dataset.", dataset)


def metadata(root, dataset, rows, coverage):
    record = expected(dataset)
    path = root / record["path"]
    return {**record, "rows": rows, "coverage": coverage, "bytes": path.stat().st_size,
            "sha256": digest(path)}


def content_id(datasets):
    return sha256(canonical({"version": VERSION, "datasets": datasets})).hexdigest()


def publish(root, stage, datasets, *, now=None):
    """Publish an immutable generation, then atomically switch its manifest."""
    root = Path(root).resolve()
    if set(datasets) != set(TABLES) | set(DOCUMENTS):
        raise ValueError("Cannot publish an incomplete serving snapshot")
    key = content_id(datasets)
    parent = root / "snapshots"
    parent.mkdir(parents=True, exist_ok=True)
    name = key
    generation = parent / name
    if generation.exists():
        try:
            intact = all(digest(generation / record["path"]) == record["sha256"] for record in datasets.values())
        except OSError:
            intact = False
        if not intact:
            name = f"{key}-{uuid4().hex}"
            generation = parent / name
    if not generation.exists():
        try:
            stage.rename(generation)
        except OSError:
            # Another exporter may have finished publishing the same generation first.
            if not generation.is_dir() or not all(
                    digest(generation / record["path"]) == record["sha256"] for record in datasets.values()):
                raise
    manifest = {"version": VERSION, "content_id": key, "generation": name,
                "exported_at": (now or datetime.now(timezone.utc)).isoformat(),
                "archive": {"start": ARCHIVE[0], "end": ARCHIVE[1], "timezone": "America/Los_Angeles"},
                "datasets": datasets}
    temporary = None
    try:
        with NamedTemporaryFile(dir=root, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(canonical(manifest))
        temporary.replace(root / "manifest.json")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return manifest


class Snapshot:
    def __init__(self, root=DEFAULT_ROOT, *, max_age_hours=None, now=None):
        self.root = Path(root).resolve()
        try:
            manifest = parse_json(self.root / "manifest.json", 512 * 1024)
        except FileNotFoundError:
            raise ServingError("missing_snapshot", "No serving manifest is present. Export the serving snapshot.") from None
        except (OSError, ValueError):
            raise ServingError("corrupt_manifest", "The serving manifest could not be read.") from None
        if type(manifest.get("version")) is not int or manifest["version"] != VERSION:
            raise ServingError("outdated_snapshot", "The serving manifest version is unsupported. Re-export the snapshot.")
        try:
            records = manifest["datasets"]
            if not isinstance(records, dict) or set(records) != set(TABLES) | set(DOCUMENTS):
                raise ValueError
            key = content_id(records)
            if key != manifest["content_id"] or not re.fullmatch(key + r"(?:-[a-f0-9]{32})?", manifest["generation"]):
                raise ValueError
            if manifest["archive"] != {"start": ARCHIVE[0], "end": ARCHIVE[1], "timezone": "America/Los_Angeles"}:
                raise ServingError("outdated_snapshot", "Archive coverage differs from the supported publication.")
            for dataset, record in records.items():
                coverage = record["coverage"]
                if (not isinstance(coverage, dict) or not isinstance(coverage.get("basis"), str)
                        or not set(coverage) <= {"basis", "start", "end"}
                        or any(coverage.get(field) is not None and not isinstance(coverage[field], str)
                               for field in ("start", "end"))):
                    raise ValueError
                if any(record.get(field) != value for field, value in expected(dataset).items()):
                    raise ServingError("schema_mismatch", "Manifest does not match the serving contract.", dataset)
                if (type(record["rows"]) is not int or record["rows"] < 0 or
                        type(record["bytes"]) is not int or record["bytes"] <= 0 or
                        not re.fullmatch(r"[a-f0-9]{64}", record["sha256"])):
                    raise ValueError
            exported = datetime.fromisoformat(manifest["exported_at"])
            if exported.utcoffset() != timedelta(0):
                raise ValueError
            local = now or datetime.now(timezone.utc)
            age_hours = (local - exported).total_seconds() / 3600
            if age_hours < -1 / 12:
                raise ValueError
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            raise ServingError("corrupt_manifest", "The serving manifest has inconsistent metadata.") from None
        if max_age_hours is not None:
            if (type(max_age_hours) not in (int, float) or not 0 < max_age_hours <= 10**10
                    or not isfinite(max_age_hours)):
                raise ServingError("invalid_query", "max_age_hours must be a positive finite number.")
            if age_hours > max_age_hours:
                raise ServingError("outdated_snapshot", "The export is older than the configured freshness limit.")
        self.manifest = manifest
        self.age_hours = max(0.0, age_hours)
        self._verified = {}

    def file_path(self, dataset):
        expected(dataset)
        record = self.manifest["datasets"][dataset]
        folder = self.root / "snapshots" / self.manifest["generation"]
        path = folder / record["path"]
        if path.resolve() != path:
            raise ServingError("corrupt_dataset", "Serving datasets must be local files without redirecting links.", dataset)
        try:
            stat = path.stat()
        except FileNotFoundError:
            raise ServingError("missing_dataset", "A file belonging to the serving snapshot is missing.", dataset) from None
        except OSError:
            raise ServingError("corrupt_dataset", "The serving dataset cannot be accessed.", dataset) from None
        if not path.is_file() or stat.st_size != record["bytes"]:
            raise ServingError("corrupt_dataset", "Serving file type or size differs from the manifest.", dataset)
        stamp = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        if self._verified.get(dataset) != stamp:
            try:
                matches = digest(path) == record["sha256"]
            except OSError:
                matches = False
            if not matches:
                raise ServingError("corrupt_dataset", "Serving file checksum differs from the manifest.", dataset)
            self._verified[dataset] = stamp
        return path, stamp

    def document(self, dataset):
        if dataset not in DOCUMENTS:
            raise ServingError("unknown_dataset", "Unknown serving document.", dataset)
        path, _ = self.file_path(dataset)
        try:
            value = parse_json(path, 4 * 1024 * 1024)
            if (set(value) != set(DOCUMENT_SCHEMAS[dataset])
                    or value["version"] != 1
                    or (value["archive_start"], value["archive_end"]) != ARCHIVE
                    or value["timezone"] != "America/Los_Angeles"):
                raise ValueError
            rows = value[DOCUMENTS[dataset][3]]
            if not isinstance(rows, list) or len(rows) != self.manifest["datasets"][dataset]["rows"]:
                raise ValueError
            if dataset == "decision_inputs":
                from decision_support.reports import baselines
                from decision_support.model import Baseline
                from decision_support.ranking import normalized_weights

                baseline_fields = {item.name for item in fields(Baseline)}
                if any(set(row) != set(CANDIDATE_KEYS) for row in rows) or any(
                        set(row) != baseline_fields for row in value["baselines"]):
                    raise ValueError
                annual = baselines(value)
                if not annual or len({entry.year for entry in annual}) != len(annual):
                    raise ValueError
                normalized_weights(value["default_weights"])
        except (KeyError, OSError, TypeError, ValueError):
            raise ServingError("schema_mismatch", "Serving document differs from its schema.", dataset) from None
        return value
