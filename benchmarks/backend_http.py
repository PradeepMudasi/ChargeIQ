"""Bounded HTTP measurements against one private, provider-disabled API process."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection, HTTPException
import json
from math import ceil
import os
from pathlib import Path
import socket
from statistics import median
import subprocess
import sys
from threading import Barrier
from time import perf_counter, sleep

import psutil


ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
ROUNDS = 25
WORKLOADS = {
    "overview": ("/intelligence/overview", None),
    "occupancy": ("/intelligence/occupancy/hourly?filter=scope%3Dnetwork&date_from=2019-10-01"
                  "&date_to=2019-10-07&limit=168", None),
    "forecasts": ("/intelligence/forecasts/holdout?filter=recommended%3Dtrue&limit=50", None),
    "rankings": ("/intelligence/infrastructure/rankings?limit=10", None),
    "simulations": ("/intelligence/infrastructure/simulations",
                    (ROOT / "decision_support/example_study.json").read_bytes()),
    "benchmarks": ("/engineering/benchmarks/summary", None),
    "battery": ("/drive/vehicle-calculations", b'{"vehicle":"compact","distance_m":125000}'),
}


def request(connection, path, body=None):
    started = perf_counter()
    try:
        connection.request("POST" if body else "GET", "/api/v1" + path, body,
                           {"Content-Type": "application/json"} if body else {})
        response = connection.getresponse()
        payload = response.read()
        status = str(response.status)
        if response.status == 503 and json.loads(payload).get("error", {}).get("code") == "server_busy":
            status = "503_busy"
    except (OSError, HTTPException):
        connection.close()
        status = "transport_error"
    return status, (perf_counter() - started) * 1000


def latency(values):
    if not values:
        return None
    return {"median_ms": round(median(values), 3),
            "p95_ms": round(sorted(values)[ceil(.95 * len(values)) - 1], 3)}


def memory_mib(process):
    return round(process.memory_info().rss / 2**20, 2)


def measure(process, port, clients, workload):
    # Keep the same concurrency in each burst even when busy responses arrive first.
    gate = Barrier(clients, timeout=30)
    memory = [memory_mib(process)]

    def client(index):
        connection = HTTPConnection(HOST, port, timeout=20)
        try:
            if request(connection, "/health")[0] != "200":
                raise RuntimeError("Could not prime HTTP connection")
            samples = []
            for _ in range(ROUNDS):
                gate.wait()
                start = perf_counter()
                status, elapsed = request(connection, *workload)
                samples.append((start, perf_counter(), status, elapsed))
                if index == 0:
                    memory.append(memory_mib(process))
            return samples
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=clients) as pool:
        records = [row for group in pool.map(client, range(clients)) for row in group]
    seconds = max(row[1] for row in records) - min(row[0] for row in records)
    counts = Counter(row[2] for row in records)
    memory.append(memory_mib(process))
    return {
        "clients": clients, "requests": len(records), "statuses": counts,
        "all": latency([row[3] for row in records]),
        "success": latency([row[3] for row in records if row[2] == "200"]),
        "requests_s": round(len(records) / seconds, 2),
        "success_s": round(counts["200"] / seconds, 2),
        "error_pct": round(100 * (len(records) - counts["200"]) / len(records), 2),
        "max_sampled_rss_mib": max(memory),
    }


def main():
    env = os.environ.copy()
    for name in ("JAVA_HOME", "SPARK_HOME", "HADOOP_HOME", "HADOOP_CONF_DIR", "HIVE_HOME",
                 "PYSPARK_DRIVER_PYTHON", "PYSPARK_PYTHON"):
        env.pop(name, None)
    env.update(CHARGEIQ_ENABLE_PROVIDERS="0", NLR_API_KEY="", ORS_API_KEY="")
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    started = perf_counter()
    # Windows venv launchers can have a different PID from the running interpreter.
    launch = "import os; print(os.getpid(), flush=True); from backend.__main__ import main; main()"
    server = subprocess.Popen([sys.executable, "-B", "-c", launch, "--port", str(port)],
                              cwd=ROOT, env=env, stdout=subprocess.PIPE,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    process = psutil.Process(int(server.stdout.readline()))
    connection = HTTPConnection(HOST, port, timeout=.1)
    try:
        while request(connection, "/health")[0] != "200":
            if server.poll() is not None or perf_counter() - started > 30:
                raise RuntimeError("Local server failed startup")
            sleep(.02)
        cold = {"launch_to_health_ms": round((perf_counter() - started) * 1000, 3),
                "startup_rss_mib": memory_mib(process)}
        connection.close()
        connection = HTTPConnection(HOST, port, timeout=20)
        status, elapsed = request(connection, "/ready")
        if status != "200":
            raise RuntimeError("Snapshot failed readiness")
        cold.update(first_ready_ms=round(elapsed, 3), ready_rss_mib=memory_mib(process))
        results = {}
        for name, workload in WORKLOADS.items():
            connection.close()
            status, _ = request(connection, *workload)
            if status != "200":
                raise RuntimeError(f"Could not warm {name}: {status}")
            results[name] = [measure(process, port, count, workload) for count in (1, 5, 10, 20)]
        peak = getattr(process.memory_info(), "peak_wset", None)
        print(json.dumps({"cold": cold, "warm": results, "final_rss_mib": memory_mib(process),
                          "peak_working_set_mib": round(peak / 2**20, 2) if peak else None}, indent=2))
    finally:
        connection.close()
        if process.is_running():
            process.terminate()
        server.wait(timeout=15)


if __name__ == "__main__":
    main()
