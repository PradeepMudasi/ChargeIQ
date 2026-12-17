# Phase 10C.1 local HTTP measurements

The local API completed **2,928 of 6,300** timed requests with HTTP 200. All **3,372** other requests returned the structured 503 `server_busy` response. Every single-client request succeeded. At 20 synchronized clients, 80% of overview, occupancy, forecast and benchmark requests encountered the four-worker limit. The same burst produced 65.6% busy responses for rankings and 78.8% for simulations. Battery calculations run directly in the API and succeeded at every tested concurrency.

## Cold startup and memory

One new Windows Python 3.10.11 process took **1,061.455 ms** from launch through the first successful health response, including loopback connection polling. Its first readiness check verified the 20 datasets in **162.072 ms** on a new connection. The server working set measured **56.48 MiB** at health, **77.04 MiB** after readiness, and **89.41 MiB** at completion. The Windows process peak was **105.29 MiB**. Cold refers to process and application state. The filesystem cache was left intact.

## Warm requests

One local Uvicorn process served persistent HTTP/1.1 connections over loopback. Each workload received one untimed warm-up. Each concurrency level used 25 synchronized rounds, one request per client per round, with no retries. Timing starts before sending each request and ends after reading the response body. The table shows median and nearest-rank p95 in milliseconds for successful requests and for all responses. Rates use the elapsed wall time from the first timed send through the last completed read, including synchronization between rounds. RSS is the highest sampled server working set in MiB for that cell. The load generator ran on the same machine.

| Workload | Clients | OK / total | OK median | OK p95 | All median | All p95 | OK/s | Total/s | Error | RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| overview | 1 | 25/25 | 4.378 | 5.393 | 4.378 | 5.393 | 217.46 | 217.46 | 0.0% | 78.56 |
| overview | 5 | 100/125 | 12.482 | 19.192 | 10.048 | 18.608 | 218.45 | 273.07 | 20.0% | 79.70 |
| overview | 10 | 100/250 | 14.772 | 20.382 | 4.728 | 19.438 | 198.88 | 497.21 | 60.0% | 80.34 |
| overview | 20 | 100/500 | 20.467 | 28.225 | 9.660 | 25.893 | 147.82 | 739.11 | 80.0% | 81.88 |
| occupancy | 1 | 25/25 | 18.139 | 25.559 | 18.139 | 25.559 | 53.23 | 53.23 | 0.0% | 84.21 |
| occupancy | 5 | 100/125 | 31.961 | 49.394 | 25.519 | 49.369 | 82.14 | 102.68 | 20.0% | 87.93 |
| occupancy | 10 | 100/250 | 32.961 | 49.975 | 5.168 | 49.671 | 80.08 | 200.19 | 60.0% | 88.01 |
| occupancy | 20 | 100/500 | 40.373 | 56.561 | 10.338 | 51.727 | 70.78 | 353.91 | 80.0% | 91.01 |
| forecasts | 1 | 25/25 | 6.547 | 7.600 | 6.547 | 7.600 | 147.23 | 147.23 | 0.0% | 89.50 |
| forecasts | 5 | 100/125 | 17.697 | 27.374 | 14.568 | 27.317 | 149.22 | 186.52 | 20.0% | 88.73 |
| forecasts | 10 | 100/250 | 20.373 | 29.451 | 5.068 | 29.156 | 136.11 | 340.27 | 60.0% | 89.32 |
| forecasts | 20 | 100/500 | 27.479 | 37.506 | 10.846 | 33.313 | 109.59 | 547.94 | 80.0% | 91.05 |
| rankings | 1 | 25/25 | 14.710 | 16.670 | 14.710 | 16.670 | 63.35 | 63.35 | 0.0% | 85.04 |
| rankings | 5 | 100/125 | 54.056 | 72.514 | 52.995 | 72.317 | 68.13 | 85.16 | 20.0% | 96.95 |
| rankings | 10 | 100/250 | 56.020 | 81.418 | 5.103 | 72.086 | 65.28 | 163.21 | 60.0% | 97.64 |
| rankings | 20 | 172/500 | 83.934 | 132.300 | 56.110 | 114.972 | 64.23 | 186.71 | 65.6% | 99.90 |
| simulations | 1 | 25/25 | 7.321 | 11.470 | 7.321 | 11.470 | 123.62 | 123.62 | 0.0% | 87.96 |
| simulations | 5 | 100/125 | 25.538 | 38.495 | 19.758 | 38.486 | 150.75 | 188.44 | 20.0% | 87.98 |
| simulations | 10 | 100/250 | 21.548 | 22.588 | 6.944 | 22.302 | 181.41 | 453.52 | 60.0% | 91.71 |
| simulations | 20 | 106/500 | 26.824 | 31.106 | 17.634 | 27.551 | 148.74 | 701.61 | 78.8% | 103.64 |
| benchmarks | 1 | 25/25 | 5.080 | 5.895 | 5.080 | 5.895 | 190.53 | 190.53 | 0.0% | 86.61 |
| benchmarks | 5 | 100/125 | 14.139 | 19.831 | 10.993 | 19.675 | 203.26 | 254.07 | 20.0% | 86.61 |
| benchmarks | 10 | 100/250 | 16.542 | 23.919 | 5.618 | 22.477 | 174.97 | 437.42 | 60.0% | 87.02 |
| benchmarks | 20 | 100/500 | 21.808 | 27.998 | 10.559 | 25.580 | 144.79 | 723.97 | 80.0% | 87.84 |
| battery | 1 | 25/25 | 0.521 | 0.648 | 0.521 | 0.648 | 1740.73 | 1740.73 | 0.0% | 87.88 |
| battery | 5 | 125/125 | 2.119 | 2.474 | 2.119 | 2.474 | 2054.69 | 2054.69 | 0.0% | 88.17 |
| battery | 10 | 250/250 | 3.929 | 4.912 | 3.929 | 4.912 | 2179.01 | 2179.01 | 0.0% | 88.67 |
| battery | 20 | 500/500 | 7.225 | 8.278 | 7.225 | 8.278 | 2359.79 | 2359.79 | 0.0% | 89.41 |

The table's overview workload reads network totals. Occupancy requests network hours for 2019-10-01 through 2019-10-07 with a 168-row cap. Forecasts reads the first 50 recommended holdout rows. Rankings requests ten candidates. Simulations submits the four-scenario Phase 9C example. Benchmarks reads the engine summary. Battery calculates a 125 km trip with the compact preset.

The worker pool rejects excess submissions immediately. Fast rejections can reduce overall median latency even when accepted work takes longer. Use the successful-request columns to assess responsiveness. Parallel request arrivals and worker completions can overlap inside a round. This explains why some bursts completed more than four requests. These bounded laptop measurements do not establish production capacity, long-term memory stability or internet latency.

## Reproduce

Install the backend pins using the [Windows setup](fastapi_backend.md). The optional benchmark dependency measures the server PID's working set. Run these commands from the repository root.

```powershell
.\.venv\Scripts\python.exe -m pip install psutil==7.2.2
.\.venv\Scripts\python.exe -B benchmarks\backend_http.py
```

The harness starts a private server on an ephemeral loopback port, disables providers, clears distributed-engine settings, prints JSON measurements and stops the server. It uses the local snapshot and the example study.
