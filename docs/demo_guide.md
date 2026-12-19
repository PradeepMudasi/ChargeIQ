# ChargeIQ demonstration guide

Use this walkthrough for an academic evaluation, a technical interview, or a portfolio review. The demonstration uses local services, the published Palo Alto archive, and the saved San Francisco–San Jose itinerary. It requires no provider credentials, internet basemaps, or active Hadoop services.

## Pre-demonstration checklist

- Start in a Windows PowerShell terminal at the repository root. Use Python 3.10 and Node.js 24. Install dependencies before presenting, or use the offline wheelhouse and npm cache instructions.
- Place the approved snapshot manifest and its active generation under `outputs/serving/`. Add the nine optional engineering reports under `outputs/` if you plan to show Spark experiments and cross-publication reconciliation.
- Confirm the API reports `ready`, 20 verified datasets, and both providers disabled. Check the offline basemap label in Station Explorer before presenting.
- Use a new browser tab for first-visit playback or **Replay scene** to show the intro. Reduced motion displays the completed still. Keep the page at a comfortable zoom and use the section navigation to return to Home.

[Setup and artifact inventory](setup.md)

## Exact startup

Backend terminal:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe -B -m serving status --verify
$env:CHARGEIQ_ENABLE_PROVIDERS = '0'
.\.venv\Scripts\python.exe -m backend --host 127.0.0.1 --port 8000
```

Frontend terminal, from the repository root:

```powershell
Set-Location frontend
npm.cmd ci
Remove-Item Env:VITE_API_BASE_URL -ErrorAction SilentlyContinue
$env:VITE_MAP_STYLE_URL = '/__chargeiq_offline__.json'
npm.cmd run build
npm.cmd run preview
```

Go to `http://127.0.0.1:4173`. The browser and FastAPI still communicate over loopback during this offline profile. Keep both terminal processes running. Select **Historical archive** in Station Explorer and **Open offline demo** in Trip Planner. The local-only map configuration makes the normal street-style request fail on the same origin so every map uses the bundled atlas.

## Three-minute walkthrough

| Time | Show | Explain |
| --- | --- | --- |
| 0:00–0:25 | Home, then **Trip Planner → Open offline demo** | The saved journey includes an ordered stop and reserve estimates. The schematic is based on recorded evidence. |
| 0:25–0:55 | **Network Overview** | The archive retained 259,411 sessions and 2,216,493.714656 kWh. Point out the difference between devices, device-port pairs, and sites. Expand **Coverage and provenance** for the exact energy total. |
| 0:55–1:35 | **Forecasting** | Read both 2020 held-out cards. Energy beat the weekly baseline. The validation-selected session model underperformed it when 2020 demand shifted. |
| 1:35–2:20 | **Infrastructure Planning → Scenario Simulator** | Select a candidate and say which inputs determine its exploratory rank. Apply a weight change or run the published example scenario. Explain that ports, costs, and emissions are assumptions. |
| 2:20–3:00 | **System Architecture** and **Benchmarks** | Select the serving node and trace it to FastAPI. Show the full-dataset DataFrame median of 11.861 seconds with the correct benchmark boundary. |

## Eight- to ten-minute technical walkthrough

1. **Home and Drive, about 1½ minutes.** Let the navigation reveal during the intro. In Station Explorer, filter the archive by Palo Alto and select a historical device. Use occupancy or arrival inspection and point out the archive and availability labels. In Trip Planner, open the recorded route schematic. It is **77.6 km**, stops at AFDC **236309**, starts at **32%**, and reaches the destination at **10%** reserve. Vehicle Calculator can separately estimate **205.9 km** above reserve for the default Compact EV assumptions.
2. **Archive and processing, about 1½ minutes.** Show Network Overview, then Data and Models. Explain 259,415 raw records, the four exact duplicates, 114 year/month partitions, and the independent engine checks. Follow the path from HDFS and Spark preprocessing to the read-only local snapshot. Use **Provenance** to inspect the active generation and dataset checksum.
3. **Forecast evidence, about 1½ minutes.** Compare the held-out curves and the two MAE cards. On the ML timeline, show the 2018 and 2019 expanding folds and locked 2020 test. Explain why energy from an unfinished connection was unavailable at the forecast origin. Point out the January 1, 2021 historical cutoff and the lack of a subsequent archive actual.
4. **Infrastructure decision support, about 2 minutes.** Select a candidate on the map or table and compare its evidence. Increase **Historical demand** and select **Apply ranking weights**. In **Scenario Simulator**, set assumed existing ports to **56** and run the simulation. In **Reports**, use the latest scenario and ranking, and generate the PDF or CSV. The workflow carries the assumptions between those workspaces in the same browser session.
5. **Architecture and benchmarks, about 2 minutes.** Select the serving snapshot in the historical diagram and switch to **Transportation integration** to show the provider boundary. Compare the four full-dataset medians. The timed job includes fresh client startup, writing to HDFS and validating the output. If the sidecar is available, mention the separate Spark partition-pruning or caching measurements.
6. **Limits and validation, about 30 seconds.** Finish with the 20 serving datasets, 37 versioned operations, 17 workspaces, and passing test counts. Mention the historical sample, hypothetical scenario inputs, and local benchmark scope.

## Common technical questions

| Question | Answer |
| --- | --- |
| Does the web app need Hadoop? | Normal application reads use FastAPI, DuckDB, and the exported local snapshot. Hadoop, Hive, and Spark are used in historical reproduction. |
| Is a fresh clone a complete data demo? | The code, assets, recorded trip, and fixtures are tracked. The analytical snapshot and Engineering reports have to be supplied separately or exported from a matching historical run. |
| Why did you retain the weaker session model in the presentation? | Model selection used chronological validation. The 2020 held-out year tests the choice under a demand shift. Reporting the weekly baseline exposes where the selected model failed to generalize. |
| How did you prevent leakage? | Lag and rolling features are built from contributions observable before each forecast origin. Model training excludes unfinished labels at each fit boundary. Completion and transaction times serve as historical availability proxies. |
| Do a registry listing or occupancy chart show which charger is available now? | Registry status labels a listing. Archive occupancy records past connections and includes connected idle time. Neither can confirm present-day availability or a current wait. |
| What does the 11.861 s benchmark represent? | The median of three full-dataset Spark DataFrame trials for an identical station aggregation. Each trial timed fresh client startup through successful HDFS read-back and validation on one Windows host. |
| Does a top-ranked candidate justify a construction decision? | The score combines archived evidence under user-selected weights. Scenario estimates depend on capacity, demand, cost, and emissions inputs. Site feasibility still requires separate evidence. |

## Recovery during the demonstration

| Symptom | Recovery |
| --- | --- |
| API health works but readiness returns `missing_snapshot` | Verify the approved manifest and active generation are in `outputs/serving/` or set `CHARGEIQ_SNAPSHOT_ROOT`. Run `python -B -m serving status --verify` before restarting FastAPI. The recorded trip is still suitable for a short demo. |
| Benchmarks or Data and Models reports a missing engineering publication | Confirm the exact nine files and `CHARGEIQ_REPORTS_ROOT`. The published medians in the snapshot are separate from the live reconciliation and the local Spark experiment report. |
| Frontend opens but API calls fail | Check port 8000 and the Vite proxy. Clear a stale absolute Vite API override and rebuild, or configure the matching FastAPI CORS origin. Use the workspace retry control after recovery. |
| Street map is unavailable | Wait for the local atlas or select **Offline map**. It provides geographic context and app overlays without roads or external tiles. |
| Live planning or registry access is disabled | Use **Open offline demo** in Trip Planner and **Historical archive** in Station Explorer. This is the intended provider-disabled profile. |
| Intro was skipped or motion is reduced | Use **Replay scene** when permitted by motion preferences, or continue from the static homepage. All navigation remains available. |
| The PDF or CSV does not appear | Confirm the selected assumptions and check the browser downloads panel. Recheck API readiness and use **Generate PDF** or **Download CSV** again. PDF rendering uses the pinned backend dependency. |

[Integration evidence](phase11c2a_verification.md) · [Performance and accessibility audit](phase11c2b_verification.md) · [Final delivery verification](phase11c2c_verification.md)
