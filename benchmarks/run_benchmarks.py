"""Run sequential, startup-inclusive station aggregation trials on Windows."""

import argparse
import csv
from decimal import Decimal
import json
import os
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "hive"), str(ROOT / "spark")]
from phase7_io import BENCHMARK_ROOT, OUT, benchmark_path, fingerprint, new_stage, write_json
from run_warehouse import JOB_ID, Runtime, config
from station_streaming import STATION

SIZES = (50000, 100000, 259411)
INPUTS = BENCHMARK_ROOT + "/phase7_inputs"
ENGINES = ("mapreduce", "hive", "rdd", "dataframe")
TIMING_BOUNDARY = "Fresh client process through successful HDFS output read-back and exact grouped validation"
METHODOLOGY = {
    "command": r".\benchmarks\run_benchmarks.ps1",
    "input_schema": "Headerless UTF-8 CSV, station_id STRING and energy_kwh DECIMAL(24,12), no nulls",
    "output_schema": "Headerless TSV, station_id STRING, session count BIGINT and exact decimal total energy kWh",
    "selection": "First N unique session keys in lexical order, then project station and energy",
    "timing": TIMING_BOUNDARY,
    "warmup": "One unmeasured 50,000-row trial for each engine",
    "validation": "Every group and metric checked exactly. Streaming and Spark also check the HDFS success marker.",
    "protected_input_check": "Per-dataset checksum catalogs from the Hadoop distribution's FsShell -checksum",
    "limitations": "Single host, operating system and HDFS caches may be warm, and client startup contributes to elapsed time",
}
MAPRED_SETTINGS = ("mapreduce.framework.name", "yarn.app.mapreduce.am.resource.mb",
                   "mapreduce.map.memory.mb", "mapreduce.reduce.memory.mb",
                   "mapreduce.map.java.opts", "mapreduce.reduce.java.opts")
YARN_SETTINGS = ("yarn.nodemanager.resource.memory-mb", "yarn.nodemanager.resource.cpu-vcores",
                 "yarn.scheduler.minimum-allocation-mb", "yarn.scheduler.maximum-allocation-mb")
TRIAL_FIELDS = ("engine", "dataset_size", "trial", "warmup", "status", "input_records", "input_bytes",
                "output_records", "client_seconds", "wall_seconds", "records_per_second",
                "map_tasks", "reduce_tasks", "job_ids", "error")


def read_configuration():
    hadoop = Path(os.environ["HADOOP_HOME"])
    conf = Path(os.environ.get("HADOOP_CONF_DIR") or hadoop / "etc/hadoop")
    settings = {}
    for file, keys in (("mapred-site.xml", MAPRED_SETTINGS), ("yarn-site.xml", YARN_SETTINGS)):
        xml = ElementTree.parse(conf / file)
        values = {item.findtext("name"): item.findtext("value") for item in xml.findall("property")}
        settings.update({key: values.get(key, "engine default") for key in keys})
    return settings


def validate_result(text, expected):
    actual = {}
    for line in text.splitlines():
        fields = line.split("\t")
        if (len(fields) != 3 or not STATION.fullmatch(fields[0]) or not re.fullmatch(r"[1-9][0-9]*", fields[1])
                or not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,12})?", fields[2]) or fields[0] in actual):
            raise ValueError("Unexpected, null, or duplicate benchmark output field.")
        actual[fields[0]] = int(fields[1]), Decimal(fields[2])
    wanted = {station: (count, Decimal(energy)) for station, count, energy in expected}
    if wanted != actual:
        raise ValueError("Benchmark output station keys, session counts, or exact energy totals differ.")
    return sum(count for count, energy in actual.values()), len(actual)


def statistics(trials):
    result = {}
    for engine in ENGINES:
        for size in SIZES:
            subset = [row for row in trials if row["engine"] == engine and row["dataset_size"] == size]
            measured = [row for row in subset if not row["warmup"] and row["status"] == "verified"]
            durations = [row["wall_seconds"] for row in measured]
            rates = [row["records_per_second"] for row in measured]
            row = result.setdefault(engine, {})[str(size)] = {
                "measured_trials": len(measured), "failed_trials": sum(item["status"] == "failed" for item in subset),
                "verified_warmups": sum(item["warmup"] and item["status"] == "verified" for item in subset),
            }
            if durations:
                row.update(median_seconds=median(durations), min_seconds=min(durations), max_seconds=max(durations),
                           median_records_per_second=median(rates))
    return result


def schedule(trials):
    yield from ((engine, SIZES[0], 0) for engine in ENGINES)
    for trial in range(1, trials + 1):
        for size in SIZES:
            # Rotate which engine runs first, retaining a single active workload.
            offset = (SIZES.index(size) + trial - 1) % len(ENGINES)
            for engine in ENGINES[offset:] + ENGINES[:offset]:
                yield engine, size, trial


def timed_trial(engine, size, trial, dataset, execute, read_output, clock=perf_counter):
    row = {"engine": engine, "dataset_size": size, "trial": trial, "warmup": trial == 0,
           "input_bytes": dataset["input_bytes"]}
    started = clock()
    try:
        metadata = execute()
        row["client_seconds"] = clock() - started
        row.update(metadata)
        row["input_records"], row["output_records"] = validate_result(read_output(), dataset["expected_groups"])
        if (row["input_records"] != dataset["sessions"] or row["output_records"] != dataset["output_groups"]
                or metadata.get("map_input_records", row["input_records"]) != row["input_records"]):
            raise ValueError("Benchmark trial input/output counts differed from the validated dataset.")
        row["wall_seconds"] = clock() - started
        row["records_per_second"] = row["input_records"] / row["wall_seconds"]
        row["status"] = "verified"
    except Exception as error:
        row.update(status="failed", wall_seconds=clock() - started, error=str(error))
    return row


def hive_table(stage, size):
    if size not in SIZES:
        raise ValueError("Invalid benchmark dataset size.")
    token = stage.rsplit("-", 1)[-1]
    if not re.fullmatch(r"[a-f0-9]{32}", token):
        raise ValueError("Invalid Hive benchmark table token.")
    return f"default.chargeiq_phase7_{token}_{size}"


def hive_setup(stage):
    ddl = []
    for size in SIZES:
        table = hive_table(stage, size)
        ddl.append(f"""
            CREATE EXTERNAL TABLE {table} (station_id STRING, energy_kwh DECIMAL(24,12))
            ROW FORMAT DELIMITED FIELDS TERMINATED BY ',' STORED AS TEXTFILE
            LOCATION '{INPUTS}/{size}' TBLPROPERTIES ('external.table.purge'='false');
            SHOW TBLPROPERTIES {table} ('external.table.purge');
        """)
    return "".join(ddl)


def hive_trial(stage, size, output):
    return rf"""
        SET hive.input.format=org.apache.hadoop.hive.ql.io.HiveInputFormat;
        SET mapreduce.job.reduces=1;
        SET mapreduce.job.ubertask.enable=false;
        INSERT OVERWRITE DIRECTORY '{output}'
        ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
        SELECT station_id, COUNT(*), SUM(energy_kwh)
        FROM {hive_table(stage, size)} GROUP BY station_id;
    """


class Engines:
    def __init__(self, args, scratch):
        self.args = args
        self.scratch = scratch
        self.hive_config, self.metastore = config(args.hive_home)
        if self.metastore["configured_execution_engine"] != "mr":
            raise ValueError("Phase 7 requires the configured Hive MapReduce engine.")
        self.runtime = Runtime(args.java, args.hadoop_classpath, args.hive_home, self.hive_config,
                               scratch, self.metastore)
        self.runtime.cli.extend(("--hiveconf", "hive.exec.reducers.max=1"))
        jars = list((Path(os.environ["HADOOP_HOME"]) / "share/hadoop/tools/lib").glob("hadoop-streaming-*.jar"))
        if len(jars) != 1:
            raise ValueError("Expected one Hadoop Streaming JAR.")
        self.jar = jars[0]
        self.task_python = os.environ.get("PYSPARK_PYTHON", sys.executable).replace("\\", "/")
        if re.search(r"\s", self.task_python) or not Path(self.task_python).is_file():
            raise ValueError("Set PYSPARK_PYTHON to the existing space-free Python executable for Streaming.")

    def spark(self, mode, *arguments):
        command = [self.args.spark_submit, "--master", "local[4]", "--driver-memory", "3g",
                   "--conf", "spark.ui.enabled=false", "benchmarks/spark_workload.py", mode, *arguments]
        return run_process(command)

    def streaming(self, size, label, output):
        script = (HERE / "station_streaming.py").as_uri()
        python = self.task_python
        command = [self.args.java, "-cp", self.args.hadoop_classpath, "org.apache.hadoop.util.RunJar", str(self.jar),
                   "-D", "mapreduce.framework.name=yarn", "-D", f"mapreduce.job.name=ChargeIQ-Phase7-{label}",
                   "-D", "mapreduce.job.reduces=1", "-D", "mapreduce.job.ubertask.enable=false",
                   "-D", "mapreduce.fileoutputcommitter.marksuccessfuljobs=true",
                   "-D", "stream.non.zero.exit.is.failure=true", "-files", script,
                   "-input", f"{INPUTS}/{size}/part-*.csv", "-output", output,
                   "-mapper", f"{python} -u station_streaming.py map",
                   "-combiner", f"{python} -u station_streaming.py combine",
                   "-reducer", f"{python} -u station_streaming.py reduce"]
        console = run_process(command)
        job_ids = re.findall(rf"Job ({JOB_ID}) completed successfully", console)
        keys = {"map_tasks": "Launched map tasks", "reduce_tasks": "Launched reduce tasks",
                "map_input_records": "Map input records"}
        counters = {}
        for key, name in keys.items():
            matches = re.findall(rf"(?m)^\s*{name}=(\d+)", console)
            if len(matches) != 1:
                raise ValueError(f"Streaming counter {name} is missing.")
            counters[key] = int(matches[0])
        if len(job_ids) != 1:
            raise ValueError("Streaming did not confirm a completed MapReduce job.")
        return {"job_ids": job_ids, **counters}

    def execute(self, engine, stage, size, label, output):
        if engine == "mapreduce":
            return self.streaming(size, label, output)
        if engine == "hive":
            console = "\n".join(self.runtime.hive(label, hive_trial(stage, size, output)))
            jobs = re.findall(rf"(?m)^Starting Job = ({JOB_ID})", console)
            tasks = re.findall(r"number of mappers: (\d+); number of reducers: (\d+)", console, re.I)
            if len(jobs) != 1:
                raise ValueError("Hive did not confirm a completed MapReduce job.")
            return {"job_ids": jobs, **({"map_tasks": int(tasks[0][0]), "reduce_tasks": int(tasks[0][1])}
                                       if tasks else {})}
        console = self.spark(engine, "--stage", stage, "--size", str(size), "--label", label)
        if "CHARGEIQ_SPARK_SETTINGS " not in console:
            raise ValueError("Spark did not confirm trial completion.")
        return {}


def run_process(command):
    result = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError(f"Client exit {result.returncode}.\n" + "\n".join(result.stdout.splitlines()[-18:]))
    return result.stdout


def file_checksums(runtime, pattern):
    for line in runtime.fs("-checksum", pattern).splitlines():
        path, algorithm, value = line.split()
        yield f"{re.sub(r'^hdfs://[^/]+', '', path)}\t{algorithm}\t{value.lower()}"


def checksum_inputs(runtime):
    return {str(size): sorted(file_checksums(runtime, f"{INPUTS}/{size}/part-*.csv")) for size in SIZES}


def swap_inputs(runtime, stage):
    backup = stage + "/previous_inputs"
    existed = bool(runtime.fs("-ls", "-d", INPUTS, allow_missing=True))
    if existed:
        runtime.fs("-mv", INPUTS, backup)
    try:
        runtime.fs("-mv", stage + "/inputs", INPUTS)
    except Exception:
        if existed:
            runtime.fs("-mv", backup, INPUTS)
        raise


def write_reports(report):
    report["methodology"] = METHODOLOGY
    report["statistics"] = statistics(report["trials"])
    report["trial_counts"] = {
        "planned_measured": report["requested_trials_per_size_engine"] * len(SIZES) * len(ENGINES),
        "verified_measured": sum(not row["warmup"] and row["status"] == "verified" for row in report["trials"]),
        "verified_warmups": sum(row["warmup"] and row["status"] == "verified" for row in report["trials"]),
        "failed": sum(row["status"] == "failed" for row in report["trials"]),
    }
    write_json(OUT / "benchmark_report.json", report)
    with (OUT / "benchmark_results.csv").open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, TRIAL_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows({**row, "job_ids": " ".join(row.get("job_ids", []))} for row in report["trials"])
    lines = ["ChargeIQ Phase 7 benchmark", "", f"Status {report['status']}", TIMING_BOUNDARY,
             f"Target measured trials per engine and size {report['requested_trials_per_size_engine']}", "",
             "Engine       Records   Measured   Warmups   Failed    Median s     Min s     Max s    Records/s"]
    for engine, sizes in report["statistics"].items():
        for size, row in sizes.items():
            metrics = ["-" if key not in row else f"{row[key]:.3f}" for key in
                       ("median_seconds", "min_seconds", "max_seconds", "median_records_per_second")]
            lines.append(f"{engine:11} {int(size):8,d} {row['measured_trials']:10} {row['verified_warmups']:9} "
                         f"{row['failed_trials']:8} {metrics[0]:>11} {metrics[1]:>9} {metrics[2]:>9} {metrics[3]:>12}")
    for size, dataset in report.get("datasets", {}).items():
        lines.append(f"{size} records, {dataset['input_bytes']} bytes, {dataset['output_groups']} station results")
    for row in report["trials"]:
        if row["status"] == "failed":
            lines.append(f"Failed {row['engine']} {row['dataset_size']} trial {row['trial']}\n{row['error']}")
    lines.extend(report.get("errors", []))
    lines.extend(("", f"Protected input verification {report.get('input_integrity', {}).get('unchanged', 'pending')}",
                  METHODOLOGY["limitations"] + ".",
                  "Settings, checksum evidence and per-trial timings are in the JSON and CSV reports.",
                  "Reproduce with benchmarks/run_benchmarks.ps1. See docs/benchmark_methodology.md."))
    (OUT / "benchmark_report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run(args, scratch, report):
    engines = Engines(args, scratch)
    runtime = engines.runtime
    report["configuration"] = {"hadoop_distribution": engines.jar.stem.removeprefix("hadoop-streaming-"),
                               "hive_distribution": "4.0.1", "hive_engine": "mr", "hive_metastore": "Embedded Derby",
                               "python": sys.version.split()[0], "requested_reducers": 1, **read_configuration()}
    if not runtime.fs("-ls", "-d", BENCHMARK_ROOT).startswith("drwx------"):
        raise PermissionError("The HDFS benchmark parent must have owner-only permissions.")
    before = fingerprint(lambda path: file_checksums(runtime, path))
    report["input_integrity"] = {"before": before}
    stage = new_stage(BENCHMARK_ROOT)
    lock = BENCHMARK_ROOT + "/.phase7-lock"
    runtime.fs("-mkdir", lock)
    setup_attempted = False
    swapped = False
    input_before = None
    try:
        runtime.fs("-mkdir", stage)
        runtime.fs("-chmod", "700", stage)
        # Relative paths keep the Windows batch launcher independent of temporary paths with spaces.
        manifest = OUT / f"{stage.rsplit('/', 1)[-1]}-manifest.json"
        manifest_arg = manifest.relative_to(ROOT).as_posix()
        try:
            engines.spark("prepare", "--stage", stage, "--manifest", manifest_arg)
            prepared = json.loads(manifest.read_text(encoding="utf-8"))
        finally:
            manifest.unlink(missing_ok=True)
        report["configuration"]["spark"] = prepared["spark_preparation_configuration"]
        datasets = prepared["datasets"]
        report["datasets"] = {size: {**{key: value for key, value in dataset.items() if key != "expected_groups"},
                                     "path": f"{INPUTS}/{size}"} for size, dataset in datasets.items()}
        swap_inputs(runtime, stage)
        swapped = True
        input_before = checksum_inputs(runtime)
        setup_attempted = True
        setup = runtime.hive("setup", hive_setup(stage))
        if sum(line.strip() in ("false", "external.table.purge\tfalse") for line in setup) != len(SIZES):
            raise ValueError("Hive did not verify external-table purge was disabled for all benchmark inputs.")
        for engine, size, trial in schedule(args.trials):
            label = f"{engine}_{size}_{trial}"
            output = benchmark_path(stage, "trials", label)
            print(f"{engine} | {size:,} records | {'warm-up' if trial == 0 else f'measured trial {trial}'}", flush=True)
            destination = output + ("/*" if engine == "hive" else "/part-*")
            def read_output():
                if engine != "hive":
                    runtime.fs("-test", "-e", output + "/_SUCCESS")
                return runtime.fs("-cat", destination)

            row = timed_trial(engine, size, trial, datasets[str(size)],
                              lambda: engines.execute(engine, stage, size, label, output), read_output)
            report["trials"].append(row)
            write_reports(report)
            if row["status"] == "failed":
                raise RuntimeError(f"Trial {label} failed. Stopped the sweep after recording the failure.")
            print(f"Verified {row['output_records']} groups in {row['wall_seconds']:.3f} s.", flush=True)
        report["status"] = "verified"
    finally:
        try:
            if setup_attempted:
                runtime.hive("cleanup", "\n".join(f"DROP TABLE IF EXISTS {hive_table(stage, size)};" for size in SIZES))
        finally:
            try:
                after = fingerprint(lambda path: file_checksums(runtime, path))
                report["input_integrity"].update(after=after, unchanged=before == after)
                if input_before is not None:
                    input_after = checksum_inputs(runtime)
                    report["benchmark_input_integrity"] = {"before": input_before, "after": input_after,
                                                           "unchanged": input_before == input_after}
                if before != after or (input_before is not None and input_before != input_after):
                    raise ValueError("HDFS integrity verification failed after the benchmark.")
            finally:
                if swapped or not runtime.fs("-ls", "-d", stage + "/previous_inputs", allow_missing=True):
                    runtime.fs("-rm", "-r", "-f", "-skipTrash", stage)
                runtime.fs("-rmdir", lock)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--java", required=True)
    parser.add_argument("--hadoop-classpath", required=True)
    parser.add_argument("--hive-home", required=True, type=Path)
    parser.add_argument("--spark-submit", required=True)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.trials <= 3:
        parser.error("Choose one, two, or three measured trials per engine and dataset.")
    report = {"status": "in_progress", "requested_trials_per_size_engine": args.trials,
              "timing_boundary": TIMING_BOUNDARY, "trials": []}
    OUT.mkdir(exist_ok=True)
    write_reports(report)
    try:
        with TemporaryDirectory(prefix="chargeiq-phase7-") as directory:
            run(args, Path(directory), report)
    except Exception as error:
        report["status"] = "incomplete"
        report.setdefault("errors", []).append(str(error))
        raise
    finally:
        write_reports(report)


if __name__ == "__main__":
    main()
