import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Metric, Panel, Status, Table } from '../intelligence/components';
import { dateLabel, numberLabel, useArchive, useProvenance, type Schema } from '../intelligence/data';
import { mb, modelEvidence, qualityEvidence, three, titleCase } from './data';
import { availability, historicalChecks, preprocessing, publication, runtime } from './evidence';

const lifecycle = [
  { id: 'raw', name: 'Raw records', metric: 'input', description: 'Profile the 33-field CSV and verify the byte-identical HDFS copy. Field-width checks run before records enter the canonical session publication.' },
  { id: 'deduplicate', name: 'Exact deduplication', metric: 'exact_duplicates_removed', description: 'Remove exact duplicate rows. Reused event IDs can represent distinct charging observations and remain when the records differ.' },
  { id: 'normalize', name: 'Timestamp validation', metric: 'retained_with_issues_other_than_event_id_reuse', description: 'Normalize Pacific wall time and verified UTC instants separately. Ambiguous offsets and uncorroborated numeric timestamps can remain unresolved. Preserve findings in quality flags.' },
  { id: 'identify', name: 'Asset keys and privacy', metric: 'processed', description: 'Deterministic hashed device keys and device-port pairs support archive grouping. The processed publication excludes personal identifiers. Geographical sites group eligible devices and have a different grain.' },
  { id: 'publish', name: 'Partitioned publication', metric: 'processed', description: 'Publish Parquet by year and month and check the matching CSV. Read-back verifies row counts, unique session IDs, retained energy, and the published schema.' },
] as const;

function QualityAudit({ snapshot }: { snapshot?: Schema['SnapshotStatus'] }) {
  const [stage, selectStage] = useState<typeof lifecycle[number]['id']>('raw');
  const query = useArchive(['engineering-quality'], qualityEvidence);
  const metrics = new Map(query.data?.quality.rows.map(row => [row.metric, row.value]));
  const facts = query.data?.reconciliation;
  const overview = query.data?.overview.rows[0];
  const current = lifecycle.find(item => item.id === stage)!;
  const same = !snapshot || !facts || snapshot.content_id === facts.content_id;
  const sourced = [
    ['Retained sessions with reused event IDs', preprocessing.reusedEventRows],
    ['Repeated event IDs after deduplication', preprocessing.repeatedEventIds],
    ['Unverified start-zone offsets', preprocessing.startZoneUnverified],
    ['Unverified end instants', preprocessing.endInstantUnverified],
    ['Elapsed duration mismatches', preprocessing.elapsedMismatch],
    ['Charging time greater than connection time', preprocessing.chargeExceedsConnection],
    ['Missing currency labels', preprocessing.missingCurrency],
  ] as const;
  return <>
    <Panel title="Dataset lifecycle" note="From source records to the published session facts. Select a transformation to inspect its checks.">
      <div className="en-steps" role="group" aria-label="Dataset transformation">
        {lifecycle.map(item => <button key={item.id} type="button" aria-pressed={stage === item.id} onClick={() => selectStage(item.id)}>
          {item.name}</button>)}
      </div>
      <div className="en-transform en-result" key={stage}>
        <div><h3>{current.name}</h3><p>{current.description}</p></div>
        {query.data && same && <strong>{stage === 'publish' ? numberLabel(preprocessing.partitions) : numberLabel(metrics.get(current.metric))}
          <small>{({ raw: 'original CSV records', deduplicate: 'exact duplicates removed', normalize: 'retained with issues beyond ID reuse',
            identify: 'retained sessions with deterministic session keys', publish: 'year/month partitions · Phase 4' })[stage]}</small></strong>}
      </div>
      {query.isPending || query.isError ? <div className="en-reserved-small"><Status loading={query.isPending} error={query.error} retry={() => query.refetch()} /></div>
        : !same ? <Status error={new Error('The quality evidence and provenance describe different serving generations. Refresh to compare them.')} />
        : !query.data?.quality.rows.length || !overview ? <Status>No published quality observations are available.</Status>
        : <dl className="iq-metrics en-audit-metrics">
          <Metric label="Original CSV records" value={numberLabel(metrics.get('input'))} />
          <Metric label="Exact duplicates removed" value={numberLabel(metrics.get('exact_duplicates_removed'))} />
          <Metric label="Retained sessions" value={numberLabel(metrics.get('processed'))} />
          <Metric label="Rejected sessions" value={numberLabel(metrics.get('rejected'))} />
          <Metric label="Historical device records" value={numberLabel(facts?.stations)} />
          <Metric label="Observed device-port pairs" value={numberLabel(overview.distinct_ports)} />
          <Metric label="Historical geographical sites" value={numberLabel(facts?.sites)} />
          <Metric label="Retained delivered energy" value={facts?.total_energy_kwh == null ? '—' :
            <data className="en-exact-energy" value={String(facts.total_energy_kwh)}>
              {new Intl.NumberFormat('en-US', { maximumFractionDigits: 6 }).format(Number(facts.total_energy_kwh))}</data>} note="kWh" />
        </dl>}
      <details className="iq-details">
        <summary>Retained quality issues</summary>
        <p>Quality flags can overlap on the same row. A session can pass the inclusion rules while carrying a data-quality issue.</p>
        <Table label="Published quality observations" columns={['Issue', 'Count']}>
          {metrics.has('retained_with_quality_issues') && <tr><th scope="row">Retained sessions with any quality flag</th>
            <td>{numberLabel(metrics.get('retained_with_quality_issues'))}</td></tr>}
          {sourced.map(([label, value]) => <tr key={label}><th scope="row">{label}</th><td>{numberLabel(value)}</td></tr>)}
        </Table>
        <p>Source · {preprocessing.source} · outputs/preprocessing_report.txt</p>
      </details>
    </Panel>
    <Panel title="Cross-engine reconciliation" note="Independent Hadoop MapReduce, Hive and Spark outputs corroborate the archived demand series." className="en-wide">
      {query.isError ? <Status error={query.error} retry={() => query.refetch()} />
        : query.isPending ? <Status loading />
        : facts && same ? <>
          <p className="en-confirm" role="status">Reconciled · serving snapshot agrees with published evidence</p>
          <Table label="Reconciled artifacts" columns={['Evidence', 'Compared or confirmed']}>
            <tr><th scope="row">Daily demand groups</th><td>{numberLabel(facts.daily_rows)}</td></tr>
            <tr><th scope="row">Benchmark trial rows / summary groups</th><td>{numberLabel(facts.benchmark_trials_compared)} / {numberLabel(facts.benchmark_summary_groups_compared)}</td></tr>
            <tr><th scope="row">Forecast metrics / held-out predictions</th><td>{numberLabel(facts.forecast_metric_rows_compared)} / {numberLabel(facts.holdout_forecast_rows)}</td></tr>
            <tr><th scope="row">Cutoff predictions</th><td>{numberLabel(facts.cutoff_rows_compared)}</td></tr>
            <tr><th scope="row">Sustainability rows / fee groups</th><td>{numberLabel(facts.sustainability_rows_compared)} / {numberLabel(facts.revenue_groups_compared)}</td></tr>
          </Table>
        </> : <Status>Reconciliation is unavailable for the displayed snapshot.</Status>}
    </Panel>
  </>;
}

const periods = [
  { id: 'train', heading: 'Initial training', date: 'Eligible days through 2017', text: 'Fit the first model configurations using complete training labels available at the first validation origin. The first 28 archive days establish history for lags and rolling features.' },
  { id: 'validation-1', heading: 'Validation fold 1', date: '2018 calendar year', text: 'Fit through 2017 and score daily 2018 origins with time-gated features. Complete labels contribute to the pooled model selection.' },
  { id: 'validation-2', heading: 'Validation fold 2', date: '2019 calendar year', text: 'Expand training through 2018 and score 2019. Choose the lowest pooled validation MAE. December 31, 2019 was withheld because the label remained incomplete at the selection origin.' },
  { id: 'test', heading: 'Held-out evaluation', date: '2020 calendar year', text: 'Lock the selected configurations, refit through 2019 using complete labels, and score rolling one-day-ahead forecasts across 2020. Earlier observations become features only after their allowed release.' },
  { id: 'cutoff', heading: 'Historical cutoff', date: 'January 1, 2021 target', text: 'Refit selected models on complete labels available at the close of December 31, 2020. Publish two historical point forecasts. Published actuals end at the archive boundary.' },
] as const;

function LeakageAudit() {
  const [view, setView] = useState<'final' | 'origin'>('origin');
  const withheld = availability.cutoff;
  const [validationOpen, validationOrigins, testOpen, testOrigins] = availability.overlappingOrigins;
  const originWidth = 100 * withheld.availableKwh / withheld.finalizedKwh;
  return <Panel title="What was visible at midnight?" note="January 1, 2021 forecast origin · Pacific calendar · documented Phase 8 audit">
    <div className="iq-switch en-subtoolbar" role="group" aria-label="Observation availability">
      <button type="button" aria-pressed={view === 'origin'} onClick={() => setView('origin')}>At forecast origin</button>
      <button type="button" aria-pressed={view === 'final'} onClick={() => setView('final')}>Finalized label later</button>
    </div>
    <div className="en-leakage-figure">
      <p>December 31 start-date energy</p>
      <strong>{three(view === 'origin' ? withheld.availableKwh : withheld.finalizedKwh)} <small>kWh</small></strong>
      <div className="en-release-track" aria-hidden="true"><span style={{ width: view === 'origin' ? originWidth + '%' : '100%' }} /></div>
      <p>{view === 'origin'
        ? '23 completed sessions were available. Three sessions were still open, withholding 82.784 kWh from the one-day lag.'
        : 'The retrospective label contains 26 sessions. It includes deliveries whose sessions were still open at the forecast origin.'}</p>
    </div>
    <p className="en-note">In the original one-day lag, earlier start-date totals included open-session energy at {validationOpen} of {validationOrigins} validation origins and {testOpen} of {testOrigins} test origins. The audit identified {numberLabel(availability.sessionsCrossingMidnight)} sessions crossing Pacific midnight.</p>
    <details className="iq-details"><summary>How the corrected forecast prevents leakage</summary>
      <p>The archive has recorded completions and some later transaction times. The corrected workflow uses them as release proxies because verified real-time ingestion timestamps are unavailable. At each origin, only completed records released strictly before that origin contribute count and energy. A later transaction delays release. Records without verified completion remain excluded from the reconstructed feed.</p>
      <p>Features rebuild prior start-date subtotals before forecasting. Finalized labels are attached retrospectively for test scoring and must already be complete when used for training and model selection. Validating availability at each origin matters because a session can remain open for more than one day.</p>
      <p>Source · {availability.source} · forecasting_pipeline.md</p>
    </details>
  </Panel>;
}

function ForecastAudit() {
  const [period, select] = useState('train');
  const [target, setTarget] = useState<'sessions' | 'energy_kwh'>('sessions');
  const model = useArchive(['engineering-model-evidence'], modelEvidence);
  const selected = periods.find(item => item.id === period)!;
  const score = (method: 'recommended' | 'seasonal', split: 'test' | 'validation') =>
    model.data?.scores.rows.find(row => row.prediction_target === target && row.evaluation === split &&
      (method === 'recommended' ? row.recommended : row.model === 'seasonal_naive'))?.mae;
  const chosen = target === 'sessions' ? 'Random Forest' : 'Ridge Linear Regression';
  const unit = target === 'sessions' ? 'sessions/day' : 'kWh/day';
  return <>
    <Panel title="Forecast evaluation timeline" note="Chronological fitting and selection on the corrected Phase 8 publication." className="en-wide">
      <div className="en-steps en-ml-timeline" role="group" aria-label="Forecast timeline">
        {periods.map(item => <button key={item.id} type="button" aria-pressed={period === item.id} onClick={() => select(item.id)}>
          {item.heading}<small>{item.date}</small></button>)}
      </div>
      <div className="en-transform en-result" key={period}>
        <div><h3>{selected.heading}</h3><p>{selected.text}</p></div>
        {period === 'cutoff' && model.data && <dl className="en-cutoff-facts">{model.data.cutoff.rows.map(row => <div key={row.prediction_target}>
          <dt>{row.prediction_target === 'sessions' ? 'Sessions' : 'Delivered energy (kWh)'}</dt><dd>{three(row.predicted_value)}</dd></div>)}</dl>}
      </div>
      <details className="iq-details"><summary>Feature construction and evaluated methods</summary>
        <p>Both targets use 32 features: six historical lags for each signal, rolling mean and population standard deviation over three windows for each signal, and known calendar attributes. Each historical aggregate is rebuilt using only records available at the forecast origin.</p>
        <p>Forecast baselines use persistence, seasonal naïve, and a seven-day mean. The Spark MLlib candidates are Ridge Linear Regression, Random Forest, and Gradient-Boosted Trees. Configuration selection uses the lowest pooled validation MAE.</p>
      </details>
    </Panel>
    <div className="en-audit-columns en-wide">
      <LeakageAudit />
      <Panel title="Why validation selected the model" note="Mean absolute error from the published scorecard. Lower values indicate smaller errors.">
        <div className="iq-switch en-subtoolbar" role="group" aria-label="Model evidence target">
          <button type="button" aria-pressed={target === 'sessions'} onClick={() => setTarget('sessions')}>Sessions</button>
          <button type="button" aria-pressed={target === 'energy_kwh'} onClick={() => setTarget('energy_kwh')}>Energy</button>
        </div>
        {model.isPending || model.isError ? <Status loading={model.isPending} error={model.error} retry={() => model.refetch()} />
          : model.data?.scores.rows.length ? <div className="en-result" key={target}>
            <Table label="Validation and held-out comparison" columns={['Method', 'Validation MAE', 'Held-out 2020 MAE']}>
              <tr><th scope="row">{chosen}</th><td>{three(score('recommended', 'validation'))}</td><td>{three(score('recommended', 'test'))}</td></tr>
              <tr><th scope="row">Seasonal naïve</th><td>{three(score('seasonal', 'validation'))}</td><td>{three(score('seasonal', 'test'))}</td></tr>
            </Table>
            <p className="en-note">MAE unit · {unit}</p>
            <p>{target === 'sessions'
              ? 'Random Forest had the lowest pooled validation MAE and was selected before the 2020 test. Its held-out error was higher than the seasonal baseline’s error.'
              : 'Ridge had the lowest pooled validation MAE and also beat the seasonal baseline on the held-out year.'}</p>
          </div> : <Status>No published forecast evaluation rows are available.</Status>}
        <Link className="en-text-button" to="/intelligence/forecasting">Open Forecasting for predictions and full scorecards</Link>
      </Panel>
    </div>
  </>;
}

function Provenance({ snapshot }: { snapshot: Schema['SnapshotStatus'] }) {
  const [term, search] = useState('');
  const [chosen, choose] = useState('');
  const keys = Object.keys(snapshot.datasets).sort();
  const matching = keys.filter(key => titleCase(key).includes(term.trim().toLowerCase()) || key.includes(term.trim().toLowerCase()));
  const selected = matching.includes(chosen) ? chosen : matching[0];
  const dataset = selected ? snapshot.datasets[selected] : undefined;
  const exact = snapshot.content_id === publication.contentId;
  const coverage = dataset?.coverage;
  const archive = snapshot.archive;
  const source = dataset?.source;
  const publicSource = source && /^(?:hdfs:\/\/\/chargeiq\/|outputs\/)/.test(source) ? source : undefined;

  return <Panel title="Serving snapshot provenance" note="Inspect the active generation, published datasets, checksums, source locations and physical schemas.">
    <dl className="iq-metrics en-audit-metrics">
      <Metric label="Published datasets" value={keys.length} />
      <Metric label="Payload size" value={mb(snapshot.payload_bytes)} note={numberLabel(snapshot.payload_bytes) + ' bytes'} />
      {exact && <Metric label="Publication incl. manifest" value={mb(snapshot.payload_bytes + publication.manifestBytes)}
        note={numberLabel(snapshot.payload_bytes + publication.manifestBytes) + ' bytes · ' + publication.source} />}
    </dl>
    <p className="en-note">{dateLabel(archive.start)} – {dateLabel(archive.end)} · {archive.timezone} · Exported {snapshot.exported_at.slice(0, 10)} UTC</p>
    <p className="en-hash"><strong>Content ID</strong> <code>{snapshot.content_id}</code></p>
    <div className="en-provenance-grid">
      <div>
        <label className="en-fields">Find a published dataset<input type="search" value={term} onChange={event => search(event.target.value)} /></label>
        {matching.length ? <Table label="Snapshot datasets" columns={['Dataset', 'Status', 'Rows', 'Bytes']}>
          {matching.map(key => {
            const item = snapshot.datasets[key]!;
            return <tr key={key} className={key === selected ? 'iq-selected' : ''}>
              <th scope="row"><button type="button" className="en-text-button" aria-pressed={key === selected} onClick={() => choose(key)}>{titleCase(key)}</button></th>
              <td>{titleCase(item.status)}</td><td>{numberLabel(item.rows)}</td><td>{numberLabel(item.bytes)}</td>
            </tr>;
          })}
        </Table> : <Status>No datasets match this search.</Status>}
      </div>
      {dataset && <div className="en-dataset-detail en-result" key={selected} aria-label="Selected dataset details">
        <h3>{titleCase(selected ?? '')}</h3>
        <p>{dataset.format} · {titleCase(dataset.kind)} · {titleCase(dataset.status)}</p>
        {publicSource && <p className="en-hash"><strong>Published source</strong> <code>{publicSource}</code></p>}
        <p className="en-hash"><strong>SHA-256</strong> <code>{dataset.sha256 || 'Unavailable'}</code></p>
        {coverage && <p className="en-note">{typeof coverage.start === 'string' ? dateLabel(coverage.start) : '—'} – {typeof coverage.end === 'string' ? dateLabel(coverage.end) : '—'}
          {typeof coverage.basis === 'string' && ' · ' + titleCase(coverage.basis)}</p>}
        <details className="iq-details"><summary>Physical schema</summary>
          <Table label="Dataset physical schema" columns={['Field', 'Type']}>
            {Object.entries(dataset.schema).map(([field, type]) => <tr key={field}><th scope="row">{field}</th><td>{type}</td></tr>)}
          </Table>
        </details>
      </div>}
    </div>
  </Panel>;
}

export default function DataModels() {
  const snapshot = useProvenance();
  const [page, selectPage] = useState<'quality' | 'models' | 'provenance'>('quality');
  return <>
    <div className="en-controls">
      <div className="iq-switch" role="group" aria-label="Engineering evidence">
        <button type="button" aria-pressed={page === 'quality'} onClick={() => selectPage('quality')}>Data quality</button>
        <button type="button" aria-pressed={page === 'models'} onClick={() => selectPage('models')}>ML methodology</button>
        <button type="button" aria-pressed={page === 'provenance'} onClick={() => selectPage('provenance')}>Provenance</button>
      </div>
    </div>
    <div className="en-result" key={page}>
      {page === 'quality' && <QualityAudit snapshot={snapshot.data} />}
      {page === 'models' && <ForecastAudit />}
      {page === 'provenance' && (snapshot.isPending || snapshot.isError
        ? <div className="en-reserved"><Status loading={snapshot.isPending} error={snapshot.error} retry={() => snapshot.refetch()} /></div>
        : snapshot.data && <>
          <Provenance snapshot={snapshot.data} />
          <Panel title="Verification milestones" note="Historical test runs recorded at the named project phases." className="en-wide">
            <Table label="Historical verification milestones" columns={['Published milestone', 'Tests passed', 'Scope']}>
              {historicalChecks.map(item => <tr key={item.phase}><th scope="row">{item.phase}</th><td>{item.count}</td><td>{item.scope}</td></tr>)}
            </Table>
            <details className="iq-details"><summary>Technology versions and known limits</summary>
              <p>{runtime.hadoop}. {runtime.hive}. {runtime.spark}. {runtime.duckdb}. FastAPI reads the local snapshot and serves the React client.</p>
              <p>Local tests verified checksums, reconciliation, bounded admission, and provider-disabled operation. Benchmarks reflect the single-node environment. Historical observations end in 2020, and external station listings carry their own retrieval and access limits.</p>
              <p>Evidence · Phase 10A serving verification · Phase 10C.2 backend verification and performance comparison.</p>
            </details>
          </Panel>
        </>)}
    </div>
  </>;
}
