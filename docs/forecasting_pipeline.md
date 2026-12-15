# ChargeIQ Phase 8 forecasting

## Run

From the project root in Windows PowerShell, use the account that owns the private ChargeIQ HDFS directories.

```powershell
.\forecasting\run_forecasting.ps1
spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false tests/test_phase8.py
spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false tests/test_phase7.py
spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false tests/test_preprocessing.py
python -B tests/test_mapreduce.py
python -B tests/test_hive_warehouse.py
```

The pipeline uses Spark 3.5.9 in `local[4]` mode with a 3 GiB driver heap, eight SQL shuffle partitions, Java 8, and Python 3.10.11. Spark connects to the existing single-node Hadoop 3.3.6 HDFS installation.

## Data and forecast origin

Phase 8 reads `hdfs:///chargeiq/analytics/spark/dataframe/daily_demand` and checks its published Parquet schema. The source fields are `start_date DATE`, `sessions BIGINT`, `total_energy_kwh DECIMAL(34,12)`, and `average_energy_kwh DECIMAL(30,12)`. The pipeline validates every date against the existing Spark RDD, Spark SQL, Hive, and MapReduce daily rollups. This yields 3,444 consecutive Pacific dates from July 29, 2011 through December 31, 2020, 259,411 sessions, and 2,216,493.714656 kWh. Energy measures the full delivered energy of sessions that started on the date. A session may continue past midnight.

For target date D, the forecast origin is immediately before midnight Pacific at the start of D. Energy and session count remain separate finalized start-date targets. The original Phase 8 model used finalized start-date values in earlier-day features. The availability audit found that those features could include energy from sessions still open at the origin. The corrected model receives only historical contributions released before the origin and calendar attributes for D. The feature table includes finalized actuals and label readiness for auditing. Inference explicitly selects the historical and calendar columns, then attaches the finalized labels for scoring by date.

## Observation availability

- Both counts and final kWh are assumed visible through a completed-session feed. A session releases one count and its full delivered energy at its verified end, or at a later standardized transaction time when present. A separately verified live arrivals feed could make counts available earlier. The archive supplies neither that feed nor ingestion timestamps, so the correction makes no assumption about instantaneous starts or measurable partial-session energy. Recorded completion and transaction times serve as availability proxies. An operational deployment needs the actual arrival timestamps or a measured ingestion watermark.
- A completion or transaction exactly at midnight is outside that forecast's observation window. UTC instants are mapped to Pacific calendar dates with historical daylight-saving rules. A parseable wall end without a verified instant is reported separately and the record is withheld from the operational snapshot. The same record stays in its retrospective start-date label.
- Each origin rebuilds the preceding 28 start days from records released by that origin. A recent day's count or energy may be a subtotal, including zero visible records. Dates outside known archive coverage or with missing history remain null. The archive's calendar coverage is assumed known. A finalized daily label can enter fitting or validation-based selection only after every recorded session from that start day is available.
- Evaluation compares the time-gated predictions with retrospectively finalized actuals on the original target definition. The results estimate next-day forecasting with a reconstructed completed-record feed. Live ingestion delays, backfills, or corrections could change what is actually visible at midnight.

### Audit findings

Verified timestamps show that **9,936 sessions** crossed Pacific midnight across 2,754 start dates. This was 3.83% of the 259,411 sessions and carried **194,843.852471 kWh**, or 8.79% of delivered energy. This is the sessions' full associated energy. Verified completion lag reached 82 calendar days, so a fixed one-day delay would leave some records exposed. Another 274 sessions carrying 2,456.990624 kWh lacked verified completion instants across eight dates. Recorded wall times suggest 15 possible crossings within that unresolved group, carrying 387.272173 kWh. A later transaction day delayed 1,353 otherwise verifiable records under the corrected policy.

| Original feature | Validation origins with energy from open sessions | 2020 origins with energy from open sessions |
| --- | ---: | ---: |
| 1-day lag | 641 of 730 | 210 of 366 |
| 2-day lag | 5 of 730 | 4 of 366 |
| 3-day lag | 1 of 730 | 2 of 366 |
| 7-day lag | 0 of 730 | 1 of 366 |
| 14-day lag | 0 of 730 | 1 of 366 |
| 28-day lag | 0 of 730 | 0 of 366 |
| 7-day rolling history | 642 of 730 | 215 of 366 |
| 14-day rolling history | 642 of 730 | 220 of 366 |
| 28-day rolling history | 642 of 730 | 222 of 366 |

The test 1-day lag alone included 10,794.296 kWh associated with sessions still open at prediction time. The report contains counts and energy for each lag and rolling window, including values blocked by later transaction dates or unresolved completion. Window totals count a session again when it is present at another origin.

| Pacific forecast origin | Open prior-start sessions | Associated kWh | Complete training labels | Withheld labels |
| --- | ---: | ---: | ---: | ---: |
| January 1, 2018 | 1 | 47.392 | 2,311 | 9 |
| January 1, 2019 | 5 | 131.626 | 2,676 | 9 |
| January 1, 2020 | 3 | 85.682 | 3,041 | 9 |
| January 1, 2021 | 3 | 82.784 | 3,407 | 9 |

At the first boundary, a later transaction held back one more record carrying 13.412 kWh. At the January 1, 2021 origin, all three open sessions started December 31. Their energy was 26.25% of the original 315.425 kWh one-day lag. The corrected one-day features contain 232.641 kWh and 23 completed sessions. The original daily label remains 315.425 kWh and 26 sessions, and the cutoff fit excluded it. All rolling windows at the cutoff omit the same three open records.

The calendar spine preserves absent dates with null observations. An eligible forecast requires calendar coverage over the 28 preceding days. The first and last observed dates are flagged as potentially partial coverage. The first has no eligible target row and contributes to the beginning of the lag history. The last is scored using the recorded actual, and its available subtotal contributes to the January 1, 2021 cutoff forecast. A test sensitivity table in the JSON report recomputes every method's metrics without the last date. The pipeline preserves the full 2020 scoring period.

## Features and evaluation

| Feature group | Fields |
| --- | --- |
| Historical lags | 1, 2, 3, 7, 14 and 28 calendar days for both energy and sessions |
| Historical rolling statistics | Mean and population standard deviation for 7, 14 and 28 preceding days, independently for both signals |
| Known calendar | ISO weekday, month, weekend indicator, days since the series began, and sine and cosine encodings of weekday and month |

Both targets use the same 32 input features. Rolling aggregations use start dates D−N through D−1 with the observation cutoff applied independently at each origin. Incomplete calendar windows remain null. The first 28 observations are ineligible as labels.

| Period | Dates | Use |
| --- | --- | --- |
| Initial training | Eligible dates through December 31, 2017 | Fit for 2018 validation |
| Validation fold 1 | January through December 2018 | Score parameters fit through 2017 |
| Validation fold 2 | January through December 2019 | Score parameters fit through 2018 |
| Held-out test | January through December 2020 | Score locked configurations refit through 2019 |

Calendar eligibility yielded 2,320 initial training rows, 730 validation candidates, and 366 test rows. The 2018 fold trained on 2,311 rows and scored 365 dates. The 2019 fold trained on 2,676 rows and scored 364 dates. December 31, 2019 was withheld from selection because its label was still incomplete at the 2020 origin. The locked refits used 3,041 complete labels and the cutoff refits used 3,407. Each fit excluded eight dates with unresolved completions and one additional date that had open sessions or a later transaction at that boundary.

Validation pools the date-level errors from both expanding folds for labels that were complete by the January 1, 2020 selection origin. Each fold's model fit uses only labels that were complete before its own origin. The lowest pooled MAE selects each algorithm's configuration and the recommended method for each target. LinearRegression tests ridge regularization at 0.01 and 0.15, with training-local Spark standardization and a 60-iteration cap. RandomForestRegressor tests depths 4 and 7 with 32 trees. GBTRegressor tests depths 2 and 4 with 25 iterations and step size 0.1. Both tree estimators use seed 42. Each Spark ML pipeline contains a VectorAssembler and the regressor. [Spark ML regression](https://spark.apache.org/docs/3.5.9/ml-classification-regression.html) · [Spark ML pipelines and persistence](https://spark.apache.org/docs/3.5.9/ml-pipeline.html)

The baselines forecast with D−1, D−7, or the mean of D−7 through D−1. They use the same eligible dates as the learned models. Every method clips negative predictions to zero and uses continuous predicted counts when computing metrics. The scorecard includes MAE, RMSE, R², WAPE as a percentage, mean bias, and MAE improvement relative to the weekly seasonal-naive baseline. Bias and row-level error are prediction minus actual. WAPE is undefined when actual demand sums to zero. R² is undefined for a constant actual series. Improvement is undefined when the baseline MAE is zero.

The held-out evaluation is rolling one-day-ahead. Earlier 2020 session records can become history after they are available, while the fitted parameters stay fixed through the test. The separate historical-cutoff forecast uses an origin at the close of December 31, 2020. A selected ML pipeline is refit with complete labels available at that cutoff. The prediction uses the same availability rule for its lag and rolling inputs. A selected baseline uses the available history directly. The January 1, 2021 forecast has no actual.

## Observed demand and forecast performance

Daily energy rose from 117.42 kWh in the first full calendar year, 2012, to 1,156.83 kWh in 2017. It dipped to 987.04 kWh in 2018 and increased 21.49% to 1,199.15 kWh in 2019. Sessions rose from 18.04 per day in 2012 to 130.77 in 2019. Across the full series, weekdays averaged 698.52 kWh and 80.29 sessions, compared with 506.23 kWh and 62.90 sessions on weekends. Wednesday had the highest pooled daily means at 710.23 kWh and 82.29 sessions. Pooled February daily averages reached 750.39 kWh and 86.62 sessions. August had the lowest pooled energy mean at 577.84 kWh, and December the lowest session mean at 66.98. These pooled comparisons span changes in the charging network and year-to-year demand.

Mean daily energy fell **54.97%** from 2019 to 2020 and mean daily sessions fell **58.01%**. Energy per recorded session increased from 9.17 to 9.83 kWh. January and February 2020 each exceeded their 2019 monthly rates for both targets. March fell 46.44% in energy and 50.35% in sessions, and April fell 85.59% and 87.13% respectively. The daily standard deviations rose from 295.29 to 444.26 kWh and from 24.74 to 44.82 sessions. This abrupt change during the COVID-19 period coincided with the highest monthly 2020 MAE for both recommended methods in March, 246.42 kWh and 33.48 sessions. These are descriptive comparisons of the charging series.

Positive gain means lower MAE than corrected seasonal naive. Both test columns use the same 366 finalized daily targets.

| Target | Method | Corrected validation MAE | Original test MAE | Corrected test MAE | Corrected test gain |
| --- | --- | ---: | ---: | ---: | ---: |
| Energy | Persistence | 224.719 | 128.209 | 126.828 | 3.12% |
| Energy | Seasonal naive | 170.111 | 130.855 | 130.913 | 0.00% |
| Energy | Seven-day mean | 220.043 | 121.590 | 121.327 | 7.32% |
| Energy | LinearRegression | 138.251 | 123.057 | 113.391 | 13.38% |
| Energy | RandomForestRegressor | 151.259 | 150.998 | 141.762 | -8.29% |
| Energy | GBTRegressor | 156.134 | 352.122 | 415.303 | -217.24% |
| Sessions | Persistence | 19.051 | 10.883 | 10.746 | 3.74% |
| Sessions | Seasonal naive | 16.110 | 11.164 | 11.164 | 0.00% |
| Sessions | Seven-day mean | 19.138 | 9.769 | 9.772 | 12.46% |
| Sessions | LinearRegression | 12.300 | 11.699 | 10.870 | 2.63% |
| Sessions | RandomForestRegressor | 11.880 | 14.564 | 16.934 | -51.68% |
| Sessions | GBTRegressor | 13.174 | 12.502 | 12.949 | -15.99% |

Corrected validation selected ridge LinearRegression at 0.15 for energy and a 32-tree depth-7 RandomForestRegressor for sessions. They improved validation MAE by 18.73% and 26.26% over the corrected seasonal naive. LinearRegression had the lowest held-out energy MAE and the seven-day mean had the lowest held-out session MAE. The recommendations follow validation. The January 1, 2021 cutoff forecasts changed from 327.304 to 303.507 kWh and from 27.009 to 29.141 sessions.

The corrected run took 163.29 seconds. Validation included 24 ML fits totaling 56.85 seconds, with 6.06 seconds spent transforming and collecting their predictions. Locked refits took 0.47 to 7.42 seconds per pipeline and individual 366-date forecasts took 0.19 to 0.30 seconds. The report stores all fold, refit, reload, and cutoff timings.

## Outputs and safeguards

| HDFS path below `/chargeiq/forecasts/phase8/` | Contents |
| --- | --- |
| `features` | Typed Parquet calendar with dates, observations, coverage flags, model eligibility, and features |
| `validation_predictions` | Typed Parquet predictions from selected configurations and all baselines on the two validation folds |
| `test_predictions` | Typed Parquet for all six methods per target, with date, origin, actual, prediction, all baseline predictions, error, and recommended-method flag |
| `metrics` | Typed Parquet validation and test scorecard with one row per target, method, and evaluation period |
| `historical_cutoff` | Typed Parquet with two January 1, 2021 predictions, target names, forecast origins, and methods |
| `models/<target>/<model>` | Six locked Spark PipelineModels fitted through 2019 and reloaded against every 2020 prediction date |
| `cutoff_models/<target>/<model>` | Spark PipelineModel for each recommended ML method refit through 2020 |

A private HDFS lock serializes runs and staging keeps writes inside the forecasts directory. Publication follows Parquet read-back, reload verification, and protected-input checksum comparison. The audit covers raw, processed CSV and Parquet, rejected, MapReduce, Hive, all 23 Phase 7 Spark analytical datasets, and the benchmark inputs. The raw file also has a content SHA-256 check. A failed publication attempts to restore the previous Phase 8 output.

An independent read-back recomputed all 24 historical features directly from session timestamps at each of the four fit origins and matched the published values and complete-label counts. It also reloaded all eight published pipelines and reproduced their stored predictions.

The local dashboard-ready exports are `outputs/forecast_model_comparison.csv` and `outputs/forecast_test_predictions.csv`. The JSON and text reports include metrics, validation fold details, runtime, and model verification. The data ends in 2020 and represents the recorded ChargeIQ stations. The 2020 analysis is descriptive. Station coverage changes, service changes, travel patterns and other factors can affect the series, and charging logs alone cannot isolate their effects. The forecasts describe arrivals and energy assigned to their start dates rather than interval grid load.
