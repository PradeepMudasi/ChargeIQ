/** Allowlisted historical evidence for measurements with no serving API field. */
export const publication = {
  source: 'Phase 10A serving verification',
  contentId: 'cee5505392db786152e944aeb7297d0796c50cf9255904bdf0fbbe1d3de998c2',
  manifestBytes: 13477,
};

export const preprocessing = {
  source: 'Phase 4 preprocessing report',
  partitions: 114,
  repeatedEventIds: 13711,
  reusedEventRows: 236284,
  startZoneUnverified: 283,
  endInstantUnverified: 274,
  elapsedMismatch: 431,
  chargeExceedsConnection: 45,
  missingCurrency: 1788,
};

export const availability = {
  source: 'Corrected Phase 8 forecasting publication',
  sessionsCrossingMidnight: 9936,
  overlappingOrigins: [641, 730, 210, 366],
  cutoff: { openSessions: 3, withheldKwh: 82.784, finalizedKwh: 315.425, availableKwh: 232.641, finalizedSessions: 26, availableSessions: 23 },
};

export const runtime = {
  spark: 'Spark 3.5.9 · Java 8',
  hadoop: 'Hadoop 3.3.6 · one DataNode and one NodeManager',
  hive: 'Hive 4.0.1 · MapReduce on YARN',
  duckdb: 'DuckDB 1.4.4',
  api: 'FastAPI 0.162.0 · Uvicorn 0.47.0',
  frontend: 'React 19.3.1',
  analytics: 'Spark local[4] · 3 GiB driver · eight SQL shuffle partitions · adaptive execution',
};

export const servingTimes = [
  ['Overview', 16.302, 589.621, 2.157, 2.973],
  ['One month of demand', 15.799, 16.453, 2.737, 3.301],
  ['One week of network occupancy', 20.064, 22.314, 4.734, 7.036],
  ['Forecast scorecard', 15.490, 15.824, 2.796, 3.298],
  ['Ranked candidates', 14.373, 50.441, 12.336, 13.297],
] as const;

export const historicalChecks = [
  { phase: 'Phase 10A · Serving publication', count: 16, scope: 'Serving-specific regression cases, including checksums, pagination and offline use.' },
  { phase: 'Phase 10C.2 · Backend-only run', count: 47, scope: 'API regression cases including bounded admission, expiry and cancellation.' },
  { phase: 'Phase 10C.2 · Complete Python run', count: 213, scope: 'Repository unittest discovery at the Phase 10C.2 milestone.' },
];
