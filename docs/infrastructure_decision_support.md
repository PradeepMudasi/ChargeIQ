# ChargeIQ Phase 9C infrastructure decision support

## Run locally

Generate the compact input snapshot once as the owner of the validated local HDFS publications. Simulation and reporting then read local files. They do not start Spark or construct provider clients.

```powershell
spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false advanced/export_phase9c_inputs.py
python -B -m decision_support simulate decision_support/example_study.json
python -B -m decision_support report decision_support/example_study.json --output outputs/phase9c_analysis.json
python -B -m decision_support report decision_support/example_study.json --output outputs/phase9c_analysis.csv
python -B -m decision_support report decision_support/example_study.json --output output/pdf/phase9c_analysis.pdf
python -B tests/test_decision_support.py
```

JSON, CSV and simulations require only the Python standard library. PDF requires the optional package in `decision_support/requirements-pdf.txt`. With local wheels available, install using `python -m pip install --no-index --find-links <local-wheel-directory> -r decision_support/requirements-pdf.txt`. The PDF test is skipped when that dependency is absent. The repository example uses hypothetical engineering, cost and emissions inputs solely to illustrate the calculations.

## Data and interfaces

The snapshot reuses Phase 9A annual network sessions and kWh, valid connection-duration totals, observed network occupancy days and port-seconds, and existing coverage-grid indicators. The exporter checks annual counts and kWh against the published Phase 9A daily fact. The analytical report also reuses the validated Hive environmental estimates, Phase 8 validation and held-out scorecard, and the Phase 9B.3 historical site export. The report includes provenance and SHA-256 hashes for every local input file.

`decision_support.model.simulate` returns an observed baseline, modeled historical-demand reference, scenario estimate, and optional economics, emissions and stress results. `decision_support.ranking.assess_candidates` exposes components, evidence and sensitivity results. `decision_support.reports.Study.load`, `build_report` and `write_report` provide local, structured interfaces for future service use. Validation failures raise exceptions. The CLI reports failures with a nonzero exit code. JSON contains the full structured report, CSV represents it as section/record/metric/value/unit rows, and PDF summarizes the leading cells and forecast benchmarks with the scenario comparisons.

## Candidate ranking

Phase 9C keeps the normalized Phase 9A components for demand, connection occupancy, distance to nearest archived site, infrastructure scarcity, positive matched-device trend and evidence coverage. It divides each supplied weight by the sum and multiplies that fraction by the published component. The sum of the six contributions is the score. For each scored cell, the largest contributions explain its rank. Cell IDs break exact score ties consistently.

The evidence policy can require minimum nearby device-days, sessions and sites, plus matched 2018–2019 trend evidence. A missing component with positive weight leaves a cell unscored. To allow an absent trend, disable the separate matched-trend requirement and set its weight to zero. Weight sensitivity changes one positive weight at a time and renormalizes the whole vector. The report gives the best and worst rank, top-k count and ranks by case. Coverage areas overlap. These rankings support exploration of archived evidence and require present-day due diligence for a construction decision.

## What-if model

Choose an annual network baseline between 2011 and 2020. The horizon is the recorded calendar span for that year. 2011 is partial, and archive boundary days can be incomplete. The mean session duration uses the count of valid recorded connection durations. Distinct historical ports represent equipment observed sometime in that year. Capacity instead uses the explicitly assumed installed ports, opening hours, delivered power and utilization target.

| Quantity | Formula |
| --- | --- |
| Requested sessions | Historical sessions × demand multiplier |
| Required connection hours | Requested sessions × historical mean connection hours × duration multiplier |
| Requested energy | Requested sessions × historical mean delivered kWh per session × energy multiplier |
| Theoretical open port-hours | Modeled ports × open hours per day × days |
| Theoretical nameplate energy | Theoretical open port-hours × delivered kW per port |
| Ports required at target | Divide max(requested connection hours, requested kWh ÷ delivered kW) by (one port's open hours × target), then round up |
| Served sessions | The lower of requested sessions and aggregate capacity at the target, constrained by both connection hours and energy |
| Modeled utilization | Served connection hours ÷ theoretical open port-hours |
| Grid electricity | Modeled delivered kWh ÷ grid-to-vehicle efficiency |

Requested utilization may exceed 100%. Utilization is undefined when there are no open port-hours. A positive-energy session whose energy cannot fit within its assumed connection time at the modeled power has no finite port requirement under those assumptions. A zero-session case has zero required ports. Unserved sessions and kWh measure the gap at the configured planning target. They are not a queue or waiting-time forecast.

Stress cases apply user-supplied low and high multipliers around the central demand, duration and energy estimates. Reported ranges cover the evaluated corners and central estimate, with counts of unavailable cases. They have no assigned probability. The model assumes homogeneous ports and constant power and does not model arrival peaks, individual scheduling, outages, equipment taper, site grid limits or demand changes from tariffs.

## Economics and emissions

Supply a common currency and explicit installation, tariff, electricity and maintenance amounts. Revenue is delivered kWh × tariff. Electricity cost uses grid input kWh. Maintenance is the assumed annual per-port expense plus annual fixed maintenance, prorated by the horizon over 365 days. Operating margin subtracts electricity and maintenance from revenue. Operating break-even tariff divides those costs by delivered kWh. The rate and margin percentage remain unavailable when their denominators are zero.

The simple payback calculation divides the installation outlay by the annualized operating margin increase compared with the same demand and session assumptions and zero added ports. An absent installation outlay or nonpositive incremental margin produces no payback value. The model omits financing, taxes, depreciation, demand charges and replacement costs.

Net avoided emissions equal delivered kWh × displacement fraction × displaced kg CO2e per delivered kWh, minus grid input kWh × grid kg CO2e per input kWh. A negative result is possible. The historical Hive GHG and gasoline estimates are reported alongside this calculation with their coverage counts. They remain source-reported estimates under the archive's original methodology. The example factors are hypothetical and make no claim about a current grid or fleet.
