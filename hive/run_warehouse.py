"""Run ChargeIQ HiveQL against Hive CLI and publish validated HDFS aggregates."""

import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = ROOT / "outputs"
ANALYTICS = "/chargeiq/analytics"
PUBLISHED = ANALYTICS + "/hive"
PROCESSED = "/chargeiq/processed/sessions_parquet"
CSV = "/chargeiq/processed/sessions_csv"
RAW = "/chargeiq/raw/EVChargingStationUsage.csv"
MAPREDUCE = ANALYTICS + "/mapreduce"
MR_OUTPUTS = ("station_energy", "daily_demand", "hourly_patterns", "station_duration")
OUTPUTS = (
    "overall", "station_energy", "daily_demand", "hourly_patterns", "station_duration",
    "monthly_trends", "yearly_trends", "weekpart_comparison", "technology",
    "environmental_impact", "revenue", "station_rankings", "station_summary", "daily_moving_average",
)
JOB_ID = r"job_\d+_\d+"
PARTITION = r"year=\d{4}/month=(?:[1-9]|1[0-2])"
QUERY_MARK = "CHARGEIQ_QUERY|"
PROBE_YEAR, PROBE_MONTH = 2020, 12


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_report(name):
    return json.loads((OUT / name).read_text(encoding="utf-8-sig"))


def output_path(root, name):
    require(name in OUTPUTS, "Unknown ChargeIQ Hive output name.")
    require(root == PUBLISHED or re.fullmatch(re.escape(ANALYTICS) + r"/\.phase6-[0-9a-f]{32}", root),
            "Unsafe ChargeIQ Hive output root.")
    return str(PurePosixPath(root) / name)


def config(hive_home):
    directory = Path(os.environ.get("HIVE_CONF_DIR") or hive_home / "conf")
    xml = ElementTree.parse(directory / "hive-site.xml")
    values = {prop.findtext("name"): prop.findtext("value") for prop in xml.findall("property")}
    driver = values.get("javax.jdo.option.ConnectionDriverName")
    connection = values.get("javax.jdo.option.ConnectionURL") or ""
    database = re.search(r"(?:databaseName=|jdbc:derby:)([A-Za-z]:[/\\][^;]+)", connection)
    require(driver == "org.apache.derby.jdbc.EmbeddedDriver" and database and not values.get("hive.metastore.uris"),
            "Expected the existing Windows embedded Derby Hive metastore.")
    derby = Path(database.group(1))
    require((derby / "service.properties").is_file(), "Configured Derby metastore is missing.")
    return directory, {"type": "embedded Apache Derby", "driver": driver, "database_directory": str(derby),
                       "remote_uri_configured": False, "warehouse": values.get("hive.metastore.warehouse.dir"),
                       "configured_execution_engine": values.get("hive.execution.engine")}


def marked(name, query):
    return f"SELECT '{QUERY_MARK}{name}';\n{query.strip()}\n"


def compile_queries(staging, station_name_count):
    require(isinstance(station_name_count, int) and station_name_count >= 0, "Invalid station name count.")
    found = []
    statements = []
    label_pattern = r"(?m)^-- @query ([a-z_]+)\s*$"
    for filename in ("analytics.hql", "advanced.hql"):
        source = (HERE / filename).read_text(encoding="utf-8")
        parts = re.split(label_pattern, source)
        for name, query in zip(parts[1::2], parts[2::2]):
            targets = re.findall(r"INSERT\s+OVERWRITE\s+DIRECTORY\s+'([^']+)'", query, re.I)
            names = [target.removeprefix("{{STAGE}}/") for target in targets]
            require(bool(names) and all(target == "{{STAGE}}/" + name for target, name in zip(targets, names)),
                    "Every Hive statement needs only allowlisted staging destinations.")
            found.extend(names)
            for name_out in names:
                query = query.replace("{{STAGE}}/" + name_out + "'", output_path(staging, name_out) + "'")
            query = query.replace("{{RAW_STATION_NAMES}}", str(station_name_count))
            require("{{" not in query, "An unresolved Hive SQL placeholder was found.")
            statements.append((name, marked(name, query)))
    require(sorted(found) == sorted(OUTPUTS), "Hive queries must write each expected output exactly once.")
    # Check the most complex query before spending time on the established rollups.
    statements.sort(key=lambda statement: statement[0] != "daily_moving_average")
    return "".join(sql for _, sql in statements)


def utc_worker_options():
    config_dir = Path(os.environ.get("HADOOP_CONF_DIR") or Path(os.environ["HADOOP_HOME"]) / "etc/hadoop")
    xml = ElementTree.parse(config_dir / "mapred-site.xml")
    values = {prop.findtext("name"): prop.findtext("value") for prop in xml.findall("property")}
    settings = {}
    for key in ("mapreduce.map.java.opts", "mapreduce.reduce.java.opts"):
        existing = values.get(key) or "-Xmx200m"
        options = re.sub(r"(?:^|\s)-Duser\.timezone=\S+", "", existing).strip()
        require(";" not in options and "\n" not in options, "Unsupported task JVM options in mapred-site.xml.")
        settings[key] = f"{options} -Duser.timezone=UTC"
    return settings


def type_probe_sql():
    return f"""SELECT COUNT(*), COUNT(start_utc), COUNT(start_local), COUNT(energy_kwh),
        SUM(energy_kwh), SUM(CASE WHEN CAST(start_local AS DATE) = start_date
            AND HOUR(start_local) = hour_of_day THEN 0 ELSE 1 END),
        CAST(MIN(start_utc) AS STRING), CAST(MAX(start_utc) AS STRING)
        FROM chargeiq.charging_sessions WHERE year={PROBE_YEAR} AND month={PROBE_MONTH};"""


class Runtime:
    def __init__(self, java, hadoop_cp, hive_home, config_dir, scratch, metastore):
        self.fs_command = [java, "-cp", hadoop_cp, "org.apache.hadoop.fs.FsShell"]
        self.cli = [
            java, "-Duser.timezone=UTC", "-Dfile.encoding=UTF-8", "-Djline.terminal=jline.UnsupportedTerminal",
            f"-Dhive.log.dir={scratch}", f"-Dderby.stream.error.file={scratch / 'derby.log'}",
            "-cp", f"{config_dir};{hive_home / 'lib' / '*'};{hadoop_cp}",
            "org.apache.hadoop.hive.cli.CliDriver",
        ]
        for setting in (
            "hive.cli.errors.ignore=false", "hive.execution.engine=mr", "mapreduce.framework.name=yarn",
            "hive.exec.mode.local.auto=false", "hive.local.time.zone=UTC",
            "hive.parquet.timestamp.skip.conversion=true", "hive.stats.autogather=false",
            "hive.exec.compress.output=false", "hive.query.results.cache.enabled=false",
            "hive.auto.convert.join=false",
        ):
            self.cli.extend(("--hiveconf", setting))
        for key, options in utc_worker_options().items():
            self.cli.extend(("--hiveconf", f"{key}={options}"))
        self.scratch = scratch
        self.derby_parent = Path(metastore["database_directory"]).parent
        self.hive_runs = []

    def fs(self, *args, allow_missing=False):
        result = subprocess.run([*self.fs_command, *args], capture_output=True, text=True, encoding="utf-8")
        if result.returncode:
            if allow_missing and result.stderr.lstrip().startswith("ls:") and "No such file or directory" in result.stderr:
                return ""
            raise RuntimeError(f"HDFS {args[0]} failed ({result.returncode}): {result.stderr.strip()}")
        return result.stdout

    @contextmanager
    def stream_hdfs(self, path):
        with subprocess.Popen([*self.fs_command, "-cat", path], stdout=subprocess.PIPE,
                              text=True, encoding="utf-8") as process:
            try:
                yield process.stdout
                require(process.wait() == 0, "HDFS streaming read failed.")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()

    def hive(self, label, sql):
        script = self.scratch / f"{label}.hql"
        script.write_text(sql, encoding="utf-8")
        started = perf_counter()
        with subprocess.Popen([*self.cli, "-f", str(script)], cwd=self.derby_parent,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                              errors="replace") as process:
            lines = []
            for raw_line in process.stdout:
                line = raw_line.rstrip("\r\n")
                lines.append(line)
                if line.startswith(QUERY_MARK) or re.match(rf"^(?:Starting|Ended) Job = {JOB_ID}", line):
                    print(line, flush=True)
            status = process.wait()
        (self.scratch / f"{label}.console.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
        start_jobs = set(re.findall(rf"(?m)^Starting Job = ({JOB_ID})", "\n".join(lines)))
        ended_jobs = set(re.findall(rf"(?m)^Ended Job = ({JOB_ID})(?:\s|$)", "\n".join(lines)))
        failed_lines = [line for line in lines if re.search(r"^(?:FAILED:|Error:|Job Submission failed)", line)]
        if status or failed_lines or start_jobs != ended_jobs:
            detail = "\n".join(failed_lines if failed_lines else lines[-15:])
            raise RuntimeError(f"Hive {label} failed (exit {status}).\n{detail}")
        self.hive_runs.append({"batch": label, "client_wall_seconds": round(perf_counter() - started, 3),
                               "process_exit_code": status, "mapreduce_jobs_completed": sorted(ended_jobs)})
        return lines


def sections(lines):
    data = {}
    active = None
    for line in lines:
        if line.startswith(QUERY_MARK):
            active = line.removeprefix(QUERY_MARK)
            require(bool(re.fullmatch(r"[a-z_]+", active)) and active not in data, "Invalid Hive report marker.")
            data[active] = []
        elif active:
            data[active].append(line)
    return data


def timings(data):
    metrics = {}
    for name, lines in data.items():
        taken = [float(match[1]) for line in lines if (match := re.match(r"^Time taken: ([\d.]+) seconds", line))]
        require(len(taken) >= 2, f"Hive omitted the completion timing for {name}.")
        metrics[name] = {
            "hive_reported_seconds": taken[-1],
            "query_ids": list(dict.fromkeys(re.findall(r"(?m)^Query ID = (\S+)", "\n".join(lines)))),
            "mapreduce_job_ids": re.findall(rf"(?m)^Starting Job = ({JOB_ID})", "\n".join(lines)),
            "yarn_application_ids": list(dict.fromkeys(re.findall(r"/proxy/(application_\d+_\d+)/", "\n".join(lines)))),
        }
    return metrics


def fingerprint(runtime):
    targets = [RAW, f"{PROCESSED}/year=*/month=*/part-*.parquet", f"{CSV}/part-*.csv",
               *(f"{MAPREDUCE}/{name}/part-*" for name in MR_OUTPUTS)]
    checksum_lines = sorted(line.strip() for line in runtime.fs("-checksum", *targets).splitlines() if line.strip())
    require(checksum_lines and all(re.fullmatch(r"\S+\s+\S+\s+[0-9a-fA-F]+", line) for line in checksum_lines),
            "HDFS input fingerprint could not be captured.")
    counts = {name: sum(line.split()[0].startswith(prefix) or
                        re.search(rf"//[^/]*{re.escape(prefix)}", line.split()[0]) is not None
                        for line in checksum_lines)
              for name, prefix in {"raw": RAW, "processed_parquet": PROCESSED + "/", "processed_csv": CSV + "/",
                                   "mapreduce": MAPREDUCE + "/"}.items()}
    require(counts == {"raw": 1, "processed_parquet": 114, "processed_csv": 8, "mapreduce": 4},
            "Unexpected protected HDFS input file counts.")
    return {"checksum_catalog_sha256": sha256("\n".join(checksum_lines).encode()).hexdigest(),
            "files_by_dataset": counts}


def table_metadata(lines, expected_schema):
    parsed = {}
    for line in lines:
        cells = [cell.strip() for cell in line.split("\t")]
        if len(cells) >= 2:
            if cells[0] in expected_schema:
                parsed[cells[0]] = cells[1].lower()
    require(parsed == expected_schema, "Hive DESCRIBE column names or types differ from the verified Parquet contract.")
    actual_headers = []
    for line in lines:
        cells = line.split("\t")
        if len(cells) >= 2 and re.fullmatch(r"[a-z][a-z_0-9]*", cells[0].strip()):
            if not line.startswith("\t") and re.fullmatch(r"\s*(?:string|bigint|int|date|timestamp|boolean|decimal\(\d+,\d+\))\s*", cells[1]):
                actual_headers.append(cells[0].strip())
    require(set(actual_headers) == set(expected_schema), "Hive table contains unexpected data columns.")
    raw = "\n".join(lines)
    location = re.search(r"(?m)^Location:\s+(\S+)", raw)
    require(location and location[1].startswith("hdfs://") and location[1].endswith(PROCESSED)
            and re.search(r"(?m)^Table Type:\s+EXTERNAL_TABLE", raw)
            and re.search(r"(?m)^\s*external\.table\.purge\s+false\s*$", raw)
            and re.search(r"(?m)^# Partition Information", raw)
            and "ParquetHiveSerDe" in raw, "Hive external table location, purge protection or storage differs.")
    return {"database": "chargeiq", "table": "charging_sessions", "table_type": "EXTERNAL_TABLE",
            "location": location[1], "purge_enabled": False, "schema": parsed, "partition_columns": ["year", "month"]}


def metadata_queries():
    scan = "SELECT COUNT(*), SUM(energy_kwh) FROM chargeiq.charging_sessions"
    where = f"WHERE year={PROBE_YEAR} AND month={PROBE_MONTH}"
    return "".join(marked(name, statement) for name, statement in {
        "repair": "MSCK REPAIR TABLE chargeiq.charging_sessions ADD PARTITIONS;",
        "partitions": "SHOW PARTITIONS chargeiq.charging_sessions;",
        "explain_all": f"EXPLAIN {scan};",
        "explain_filtered": f"EXPLAIN {scan} {where};",
        "dependencies_all": f"EXPLAIN DEPENDENCY {scan};",
        "dependencies_filtered": f"EXPLAIN DEPENDENCY {scan} {where};",
        "type_probe": type_probe_sql(),
    }.items())


def restore_outputs(runtime, installed, backups):
    for staged, published in reversed(installed):
        runtime.fs("-mv", published, staged)
    for backup, published in reversed(backups):
        runtime.fs("-mv", backup, published)


def publish(runtime, staging, validated):
    runtime.fs("-mkdir", "-p", PUBLISHED)
    installed, backups = [], []
    try:
        for name in OUTPUTS:
            staged, published = output_path(staging, name), output_path(PUBLISHED, name)
            old = runtime.fs("-ls", "-d", published, allow_missing=True)
            if old:
                require(old.startswith("d"), f"Existing Hive output is not a directory at {published}.")
                backup = f"{staging}/previous-{name}"
                runtime.fs("-mv", published, backup)
                backups.append((backup, published))
            runtime.fs("-mv", staged, published)
            installed.append((staged, published))
        published_sizes = storage(runtime, [output_path(PUBLISHED, name) for name in OUTPUTS])
        for name in OUTPUTS:
            require(published_sizes[output_path(PUBLISHED, name)] == validated[name],
                    "Published Hive output storage does not match the validated staging data.")
    except Exception:
        try:
            restore_outputs(runtime, installed, backups)
        except Exception as error:
            raise RecoveryRequired(f"Hive rollback failed. Inspect private recovery data at {staging}.") from error
        raise


class RecoveryRequired(RuntimeError):
    pass


def storage(runtime, paths):
    sizes = {}
    for row in runtime.fs("-du", "-s", *paths).splitlines():
        match = re.fullmatch(r"\s*(\d+)\s+(\d+)\s+(\S+)\s*", row)
        if match:
            sizes[match[3]] = {"logical_bytes": int(match[1]), "hdfs_storage_bytes": int(match[2])}
    require(set(sizes) == set(paths), "HDFS storage output did not match the requested Hive destinations.")
    return sizes


def report_files(report):
    def summary(obj, depth=0):
        for name, value in obj.items():
            if name == "physical_plans":
                continue
            label = "  " * depth + name.replace("_", " ")
            if isinstance(value, dict):
                yield label
                yield from summary(value, depth + 1)
            else:
                yield f"{label}: {value}"

    OUT.mkdir(exist_ok=True)
    files = {
        "hive_report.json": json.dumps(report, indent=2, default=str) + "\n",
        "hive_report.txt": "ChargeIQ Hive warehouse report\n\n" + "\n".join(summary(report)) + "\n",
    }
    for name, text in files.items():
        temp = OUT / f".{name}.{uuid4().hex}"
        try:
            temp.write_text(text, encoding="utf-8")
            temp.replace(OUT / name)
        finally:
            temp.unlink(missing_ok=True)


def run(args, scratch):
    started = perf_counter()
    conf_dir, metastore = config(args.hive_home)
    runtime = Runtime(args.java, args.hadoop_classpath, args.hive_home, conf_dir, scratch, metastore)
    phase4 = read_report("preprocessing_report.json")
    profile = read_report("data_quality_report.json")
    require(phase4["records"]["input"] == profile["dataset"]["records"]
            and phase4["records"]["rejected"] == 0 and phase4["input"]["matched_phase3_sha256"],
            "Cannot apply the raw-profile station-name count to the processed data.")
    station_names = profile["stations_and_ports"]["station_names"]["distinct"]
    expected = {name: ("timestamp" if dtype == "timestamp_ntz" else dtype)
                for name, dtype in phase4["processed_schema"].items()}
    require(runtime.fs("-ls", "-d", ANALYTICS).startswith("drwx------"),
            "The ChargeIQ analytics parent must have owner-only HDFS permissions.")
    before = fingerprint(runtime)
    lock = ANALYTICS + "/.phase6-lock"
    staging = ANALYTICS + f"/.phase6-{uuid4().hex}"
    runtime.fs("-mkdir", lock)
    recovery = False
    try:
        runtime.fs("-mkdir", staging)
        runtime.fs("-chmod", "700", staging)
        setup = runtime.hive("schema", """SET hive.execution.engine;
SET hive.metastore.uris;
SET mapreduce.framework.name;
SELECT version();
SELECT 6 * 7;
""" + (HERE / "schema.hql").read_text(encoding="utf-8"))
        require("42" in setup and "hive.execution.engine=mr" in setup and "mapreduce.framework.name=yarn" in setup,
                "Hive did not report the expected runtime mode and smoke result.")
        version = next((line for line in setup if re.fullmatch(r"4\.0\.1(?:\s+\S+)?", line)), None)
        require(version, "Hive runtime version could not be verified.")
        table = table_metadata(setup, expected)
        meta = sections(runtime.hive("partition_checks", metadata_queries()))
        from validation import validate_metadata, validate_run
        metadata_validation = validate_metadata(runtime, meta, phase4)
        print("Hive partition plans and Parquet types match Phase 4.", flush=True)
        runtime.hive("views", (HERE / "views.hql").read_text(encoding="utf-8"))
        analytic = sections(runtime.hive("analytics", compile_queries(staging, station_names)))
        stage_storage = storage(runtime, [output_path(staging, name) for name in OUTPUTS])
        stage_storage = {name: stage_storage[output_path(staging, name)] for name in OUTPUTS}
        results = validate_run(runtime, staging, metadata_validation, phase4, read_report("mapreduce_report.json"), station_names)
        after = fingerprint(runtime)
        require(before == after, "A raw, processed or MapReduce file changed during the Hive run.")
        publish(runtime, staging, stage_storage)
        report = {
            "status": "verified", "hive_version": version, "execution_engine": "Hive on MapReduce via YARN",
            "metastore": metastore, "table": table, "execution_batches": runtime.hive_runs,
            "queries": timings({**meta, **analytic}), "pipeline_wall_seconds": round(perf_counter() - started, 3),
            "protected_input_integrity": {**before, "checksums_match_before_after": True},
            "outputs": {name: {"path": output_path(PUBLISHED, name), **stage_storage[name],
                               **results["datasets"][name]} for name in OUTPUTS},
            **{key: value for key, value in results.items() if key != "datasets"},
        }
        report_files(report)
    except RecoveryRequired:
        recovery = True
        raise
    finally:
        if not recovery:
            try:
                runtime.fs("-rm", "-r", "-f", "-skipTrash", staging)
            finally:
                runtime.fs("-rmdir", lock)
    print("Published all validated Hive analytics and wrote both reports.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--java", required=True)
    parser.add_argument("--hadoop-classpath", required=True)
    parser.add_argument("--hive-home", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="chargeiq-hive-") as dirname:
        run(args, Path(dirname))


if __name__ == "__main__":
    main()