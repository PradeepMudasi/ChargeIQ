# Pending Phase 9B.3 live verification

**Approval required before execution.** This procedure was prepared offline and has not been run.

Use the existing free provider credentials, the generated historical catalog, one shared `RequestBudget(5, nlr=2, ors=3)`, and clients configured with `attempts=1`. Use public coordinate pairs for routing so geocoding consumes no quota. Capture structured outcomes and attempt counts without including credentials or full request logs.

| Step | Expected HTTP attempts | Review |
| --- | ---: | --- |
| Call `TransportationService.details` for AFDC 397996, the existing Rinconada Library evidence ID. | 1 NLR | Compare the returned coordinates and identity evidence with the historical anchors. Record a qualified match, ambiguity or unmatched reason. If matched, verify timezone, date coverage and historical labels. |
| Call `TransportationService.plan` on one preselected public-coordinate trip with the reference route beyond the chosen vehicle's direct reserve range. Use one corridor group, a bounded candidate list, no alternatives, and one final validation. | At most 1 NLR and 3 ORS | Check the one reference route, one corridor lookup, one meter/second matrix and one segmented directions response when reached. Verify numeric leg distances and reserves, charging estimates and null pricing, and ensure historical enrichment added no provider requests. |

For the AFDC detail check, record whether each coordinate field is absent, null, numeric, or invalid in the raw station object. Compare any returned numeric coordinates with the normalized station coordinates. Retain only the station ID and this coordinate evidence in the local verification report. This preserves the distinction even after the in-memory cache expires.

The overall ceiling is **five attempts** (two NLR and three ORS). Cache hits, a feasible direct route, unavailable data or an infeasible journey can lower the actual count. Stop after the configured journey. Any broader validation requires a separately approved budget.
