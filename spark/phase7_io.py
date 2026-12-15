"""Private HDFS paths, protected input checksums, and Phase 7 run metadata."""

from hashlib import sha256
import json
from pathlib import Path
import re
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
RAW = "/chargeiq/raw/EVChargingStationUsage.csv"
CSV = "/chargeiq/processed/sessions_csv"
PARQUET = "/chargeiq/processed/sessions_parquet"
SPARK_OUTPUT = "/chargeiq/analytics/spark"
BENCHMARK_ROOT = "/chargeiq/benchmarks"
PROTECTED = {
    "raw": (RAW,), "processed_csv": (CSV + "/part-*.csv",),
    "processed_parquet": (PARQUET + "/year=*/month=*/part-*.parquet",),
    "rejected": ("/chargeiq/rejected/sessions/part-*.parquet",),
    "mapreduce": ("/chargeiq/analytics/mapreduce/*/part-*",),
    "hive": ("/chargeiq/analytics/hive/*/[0-9]*",),
}
FILE_COUNTS = {"raw": 1, "processed_csv": 8, "processed_parquet": 114, "rejected": 1, "mapreduce": 4}
ENGINES = ("rdd", "dataframe", "sql")


def stage_path(parent, token):
    if parent not in ("/chargeiq/analytics", BENCHMARK_ROOT) or not re.fullmatch(r"[a-f0-9]{32}", token):
        raise ValueError("Invalid Phase 7 staging path.")
    return f"{parent}/.phase7-{token}"


def output_path(root, engine, name):
    from phase7_validation import KEYS

    if (root != SPARK_OUTPUT and not re.fullmatch(r"/chargeiq/analytics/\.phase7-[a-f0-9]{32}/results", root)
            or engine not in ENGINES or name not in KEYS):
        raise ValueError("Invalid Spark analytical output path.")
    return f"{root}/{engine}/{name}"


def benchmark_path(stage, category, name):
    if (not re.fullmatch(r"/chargeiq/benchmarks/\.phase7-[a-f0-9]{32}", stage)
            or category not in ("inputs", "trials")
            or not re.fullmatch(r"[a-z0-9_]+", name)):
        raise ValueError("Invalid benchmark output path.")
    return f"{stage}/{category}/{name}"


def fingerprint(checksums):
    per_dataset = {}
    for name, patterns in PROTECTED.items():
        entries = sorted(row for pattern in patterns for row in checksums(pattern))
        if (not entries or any(not re.fullmatch(r"\S+\s+\S+\s+[a-fA-F0-9]+", line) for line in entries)
                or (name in FILE_COUNTS and len(entries) != FILE_COUNTS[name])):
            raise ValueError(f"Unexpected protected HDFS checksum catalog for {name}.")
        per_dataset[name] = {"files": len(entries), "sha256": sha256("\n".join(entries).encode()).hexdigest()}
    return per_dataset


class Hdfs:
    def __init__(self, spark):
        self.jvm = spark._jvm
        self.path = self.jvm.org.apache.hadoop.fs.Path
        self.fs = self.path(RAW).getFileSystem(spark._jsc.hadoopConfiguration())
        if self.fs.getUri().getScheme() != "hdfs":
            raise ValueError("Phase 7 requires HDFS as the default filesystem.")

    def private(self, directory):
        info = self.fs.getFileStatus(self.path(directory))
        owner = self.jvm.org.apache.hadoop.security.UserGroupInformation.getCurrentUser().getShortUserName()
        if not info.isDirectory() or info.getOwner() != owner or info.getPermission().toShort() & 0o077:
            raise PermissionError(f"Run Phase 7 as the owner of the private HDFS directory {directory}.")

    def mkdir(self, path):
        if not self.fs.mkdirs(self.path(path), self.jvm.org.apache.hadoop.fs.permission.FsPermission("700")):
            raise OSError(f"Unable to create {path}.")

    def files(self, pattern):
        return [status for status in (self.fs.globStatus(self.path(pattern)) or []) if status.isFile()]

    def checksums(self, pattern):
        for status in self.files(pattern):
            path = status.getPath()
            value = self.fs.getFileChecksum(path)
            yield f"{path.toUri().getPath()}\t{value.getAlgorithmName()}\t{bytes(value.getBytes()).hex()}"

    def lines(self, pattern):
        statuses = self.files(pattern)
        if not statuses or len(statuses) > 128 or sum(file.getLen() for file in statuses) > 8_000_000:
            raise ValueError(f"Missing or oversized grouped input at {pattern}.")
        for status in statuses:
            reader = self.jvm.java.io.BufferedReader(self.jvm.java.io.InputStreamReader(
                self.fs.open(status.getPath()), "UTF-8",
            ))
            try:
                line = reader.readLine()
                while line is not None:
                    yield line
                    line = reader.readLine()
            finally:
                reader.close()

    def publish(self, staged, final, backup):
        source, target, previous = map(self.path, (staged, final, backup))
        exists = self.fs.exists(target)
        if exists and (not self.fs.getFileStatus(target).isDirectory() or not self.fs.rename(target, previous)):
            raise OSError(f"Unable to back up {final}.")
        try:
            if not self.fs.rename(source, target):
                raise OSError(f"Unable to publish {final}.")
        except Exception:
            if exists:
                try:
                    if self.fs.exists(target) or not self.fs.rename(previous, target):
                        raise OSError("Could not restore the previous Spark publication.")
                except Exception as error:
                    raise RuntimeError(f"Publication rollback incomplete. Prior data may be in {backup}.") from error
            raise


def new_stage(parent):
    return stage_path(parent, uuid4().hex)


def write_json(path, payload):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    temporary.replace(path)


def spark_settings(spark):
    config = spark.sparkContext.getConf()
    return {"spark_version": spark.version, "master": spark.sparkContext.master,
            "default_parallelism": spark.sparkContext.defaultParallelism,
            "driver_memory": config.get("spark.driver.memory", "1g"),
            "python_worker_reuse": config.get("spark.python.worker.reuse", "true"),
            "shuffle_partitions": int(spark.conf.get("spark.sql.shuffle.partitions")),
            "adaptive_execution": spark.conf.get("spark.sql.adaptive.enabled"),
            "session_timezone": spark.conf.get("spark.sql.session.timeZone"),
            "hadoop_client_version": spark._jvm.org.apache.hadoop.util.VersionInfo.getVersion(),
            "java_version": spark._jvm.java.lang.System.getProperty("java.version")}
