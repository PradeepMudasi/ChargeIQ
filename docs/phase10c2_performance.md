# Phase 10C.2 HTTP performance comparison

The same loopback harness used 25 synchronized rounds per workload at each client count. Each client sent one request per round over a persistent connection. Each workload received an untimed warm-up request. All times include reading the response body. Median and nearest-rank p95 below refer to successful responses. Throughput is successful requests per second over each complete workload. The RSS column is the largest sampled server working set for the workload.

Each paired cell shows Phase 10C.1 → Phase 10C.2. The server still has four workers. Phase 10C.2 adds up to 16 waiters and a 750 ms admission deadline. The client and server ran on one Windows workstation. The results describe short synchronized bursts on this system.

| Workload | Clients | HTTP error % | Median OK ms | p95 OK ms | OK/s | RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| overview | 1 | 0.0 → 0.0 | 4.38 → 4.68 | 5.39 → 5.95 | 217.46 → 207.97 | 78.56 → 78.00 |
| overview | 5 | 20.0 → 0.0 | 12.48 → 14.03 | 19.19 → 22.28 | 218.45 → 226.48 | 79.70 → 79.28 |
| overview | 10 | 60.0 → 0.0 | 14.77 → 25.73 | 20.38 → 42.38 | 198.88 → 234.35 | 80.34 → 80.80 |
| overview | 20 | 80.0 → 0.0 | 20.47 → 48.31 | 28.23 → 84.25 | 147.82 → 229.13 | 81.88 → 82.61 |
| occupancy | 1 | 0.0 → 0.0 | 18.14 → 12.31 | 25.56 → 12.88 | 53.23 → 80.51 | 84.21 → 86.11 |
| occupancy | 5 | 20.0 → 0.0 | 31.96 → 35.67 | 49.39 → 58.45 | 82.14 → 85.52 | 87.93 → 88.95 |
| occupancy | 10 | 60.0 → 0.0 | 32.96 → 64.12 | 49.98 → 114.38 | 80.08 → 87.51 | 88.01 → 89.64 |
| occupancy | 20 | 80.0 → 0.0 | 40.37 → 123.25 | 56.56 → 221.01 | 70.78 → 87.76 | 91.01 → 91.77 |
| forecasts | 1 | 0.0 → 0.0 | 6.55 → 6.39 | 7.60 → 7.32 | 147.23 → 150.83 | 89.50 → 87.47 |
| forecasts | 5 | 20.0 → 0.0 | 17.70 → 20.21 | 27.37 → 32.38 | 149.22 → 156.50 | 88.73 → 87.30 |
| forecasts | 10 | 60.0 → 0.0 | 20.37 → 38.56 | 29.45 → 63.24 | 136.11 → 156.23 | 89.32 → 88.32 |
| forecasts | 20 | 80.0 → 0.0 | 27.48 → 70.83 | 37.51 → 122.96 | 109.59 → 157.18 | 91.05 → 90.36 |
| rankings | 1 | 0.0 → 0.0 | 14.71 → 14.36 | 16.67 → 15.31 | 63.35 → 66.06 | 85.04 → 88.26 |
| rankings | 5 | 20.0 → 0.0 | 54.06 → 54.33 | 72.51 → 76.64 | 68.13 → 69.02 | 96.95 → 91.06 |
| rankings | 10 | 60.0 → 0.0 | 56.02 → 106.01 | 81.42 → 151.39 | 65.28 → 68.95 | 97.64 → 95.57 |
| rankings | 20 | 65.6 → 0.0 | 83.93 → 175.24 | 132.30 → 285.24 | 64.23 → 69.84 | 99.90 → 96.59 |
| simulations | 1 | 0.0 → 0.0 | 7.32 → 5.69 | 11.47 → 6.40 | 123.62 → 169.52 | 87.96 → 88.64 |
| simulations | 5 | 20.0 → 0.0 | 25.54 → 18.32 | 38.49 → 23.36 | 150.75 → 215.30 | 87.98 → 92.64 |
| simulations | 10 | 60.0 → 0.0 | 21.55 → 35.91 | 22.59 → 45.90 | 181.41 → 215.63 | 91.71 → 92.53 |
| simulations | 20 | 78.8 → 0.0 | 26.82 → 57.04 | 31.11 → 88.33 | 148.74 → 223.28 | 103.64 → 99.23 |
| benchmarks | 1 | 0.0 → 0.0 | 5.08 → 4.69 | 5.89 → 5.41 | 190.53 → 182.16 | 86.61 → 89.67 |
| benchmarks | 5 | 20.0 → 0.0 | 14.14 → 14.72 | 19.83 → 22.98 | 203.26 → 218.66 | 86.61 → 87.07 |
| benchmarks | 10 | 60.0 → 0.0 | 16.54 → 27.82 | 23.92 → 47.07 | 174.97 → 210.66 | 87.02 → 87.93 |
| benchmarks | 20 | 80.0 → 0.0 | 21.81 → 50.83 | 28.00 → 86.61 | 144.79 → 223.21 | 87.84 → 89.82 |
| battery | 1 | 0.0 → 0.0 | 0.52 → 0.60 | 0.65 → 0.94 | 1740.73 → 1542.11 | 87.88 → 88.27 |
| battery | 5 | 0.0 → 0.0 | 2.12 → 2.09 | 2.47 → 2.36 | 2054.69 → 2088.41 | 88.17 → 88.57 |
| battery | 10 | 0.0 → 0.0 | 3.93 → 3.74 | 4.91 → 4.38 | 2179.01 → 2229.60 | 88.67 → 89.07 |
| battery | 20 | 0.0 → 0.0 | 7.22 → 7.34 | 8.28 → 8.40 | 2359.79 → 2324.28 | 89.41 → 89.91 |

Launch-to-health measured 1061.5 → 1048.3 ms. First readiness measured 162.1 → 156.3 ms. Windows peak server working set measured 105.29 → 105.53 MiB. The filesystem cache stayed intact. The workload still returns structured `server_busy` if admission runs out. Accepted requests can take longer because they wait their turn.

The [Phase 10C.1 methodology](phase10c1_performance.md) describes the workloads and how to rerun the unchanged harness.
