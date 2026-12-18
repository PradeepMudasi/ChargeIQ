import { useState } from 'react';
import { Chart, Metric, Panel, Status, Table } from '../intelligence/components';
import { numberLabel, useArchive, type Schema } from '../intelligence/data';
import { benchmarkEvidence, mb, optimization, three } from './data';
import { runtime, servingTimes } from './evidence';
import performance from './http-performance.json';

const engines = {
  mapreduce: { label: 'Hadoop Streaming', color: '#8d482e' },
  hive: { label: 'Hive MapReduce', color: '#675a32' },
  rdd: { label: 'Spark RDD', color: '#594a7b' },
  dataframe: { label: 'Spark DataFrame', color: '#246256' },
} as const;
type Engine = keyof typeof engines;
type Trial = Schema['BenchmarkTrialsRow'];
const engineKeys = Object.keys(engines) as Engine[];
const name = (key: string | null) => engines[key as Engine]?.label ?? key ?? '—';
const engineColor = (key: string | null) => engines[key as Engine]?.color ?? '#655c51';
const ms = (seconds?: number | null) => seconds == null ? '—' : three(seconds * 1000);
const sizesKey = (row: Trial) => [row.dataset_size, row.engine, row.trial, row.warmup].join('/');

function SparkExperiments() {
  const evidence = useArchive(['engineering-optimization'], optimization);
  const [mode, setMode] = useState<'format' | 'cache' | 'prune'>('format');
  const result = evidence.data;
  const experiments = result && {
    format: {
      labels: ['CSV scan', 'Parquet scan'],
      workloads: [result.format_comparison.csv, result.format_comparison.parquet],
      fact: 'CSV read ' + numberLabel(result.format_comparison.csv.files) + ' files (' + mb(result.format_comparison.csv.logical_bytes) +
        '). Parquet read ' + numberLabel(result.format_comparison.parquet.files) + ' files (' + mb(result.format_comparison.parquet.logical_bytes) + ').',
    },
    cache: {
      labels: ['Uncached query', 'Cached query', 'Cache setup'],
      workloads: [result.cache_comparison.uncached, result.cache_comparison.cached],
      setup: result.cache_comparison.setup.seconds,
      fact: numberLabel(result.cache_comparison.materialized_sessions) + ' sessions materialized. Registering the cache is lazy. The counted action materializes the cache and its setup time is separate from repeated queries.',
    },
    prune: {
      labels: ['Partition columns', 'Date expression'],
      workloads: [result.partition_pruning.queries.partition_columns, result.partition_pruning.queries.date_expression],
      fact: result.partition_pruning.month + ' matched ' + numberLabel(result.partition_pruning.matching_sessions) +
        ' sessions and ' + numberLabel(result.partition_pruning.matching_energy_kwh) + ' kWh. The partition-column predicate selected ' +
        numberLabel(result.partition_pruning.matching_partition_files) + ' of ' + numberLabel(result.partition_pruning.source_partition_files) + ' source partition files.',
    },
  }[mode];
  return <Panel title="Spark optimization experiments" note="Reused Spark session. Each workload measures its own action and timing scope." className="en-wide">
    <div className="iq-switch en-subtoolbar" role="group" aria-label="Spark experiment">
      <button type="button" aria-pressed={mode === 'format'} onClick={() => setMode('format')}>CSV vs. Parquet</button>
      <button type="button" aria-pressed={mode === 'cache'} onClick={() => setMode('cache')}>Caching</button>
      <button type="button" aria-pressed={mode === 'prune'} onClick={() => setMode('prune')}>Partition pruning</button>
    </div>
    {evidence.isPending || evidence.isError ? <div className="en-reserved"><Status loading={evidence.isPending} error={evidence.error} retry={() => evidence.refetch()} /></div>
      : experiments && <div className="en-result" key={mode}>
        <Chart label="Spark experiment" kind="bar" unit="ms" labels={experiments.labels}
          series={[{ name: 'Median query time', color: '#256256', sparse: true,
            values: experiments.labels.map((_, index) => experiments.workloads[index] ? experiments.workloads[index].median_seconds * 1000 : null) },
          ...(mode === 'cache' && 'setup' in experiments ? [{
            name: 'One-time materialization', color: '#914b31', sparse: true, values: [null, null, Number(experiments.setup) * 1000],
          }] : [])]} />
        <p className="en-note">{experiments.fact}</p>
        <Table label="Spark experiment timings" columns={['Operation', 'Median ms', 'Individual timings (ms)']}>
          {experiments.workloads.map((row, index) => <tr key={experiments.labels[index]}><th scope="row">{experiments.labels[index]}</th>
            <td>{ms(row.median_seconds)}</td><td>{row.trials.map(trial => ms(trial.seconds)).join(' · ')}</td></tr>)}
          {mode === 'cache' && 'setup' in experiments && <tr><th scope="row">Cache materialization</th><td>—</td><td>{ms(experiments.setup)}</td></tr>}
        </Table>
      </div>}
    <details className="iq-details"><summary>Execution configuration and lazy evaluation</summary>
      <p>{runtime.analytics}. Transformations build logical plans until an action requires execution. Scan tests materialize the same aggregate. Cache setup is timed separately from query reads. A predicate on stored partition columns lets Spark skip other source partitions.</p>
      <p>Source · {result?.source ?? 'Phase 7 Spark analytics publication'}</p>
    </details>
  </Panel>;
}

function ServingPerformance() {
  const [workload, chooseWorkload] = useState('overview');
  const [clients, chooseClients] = useState(20);
  const picked = performance.rows.find(row => row.workload === workload && row.clients === clients);
  return <Panel title="Serving and HTTP admission" note="Published Phase 10A and 10C measurements. Query timing and loopback HTTP timing have different boundaries.">
    <div className="en-http-lead">
      <div><strong>{performance.workers}</strong><span>concurrent worker slots</span></div>
      <div><strong>{performance.waitingSlots}</strong><span>waiting requests</span></div>
      <div><strong>{performance.admissionMs} ms</strong><span>maximum admission wait</span></div>
    </div>
    <div className="en-controls en-fields">
      <label>HTTP workload<select value={workload} onChange={event => chooseWorkload(event.target.value)}>
        {[...new Set(performance.rows.map(row => row.workload))].map(key => <option key={key}>{key}</option>)}</select></label>
      <label>Synchronized clients<select value={clients} onChange={event => chooseClients(Number(event.target.value))}>
        {[...new Set(performance.rows.map(row => row.clients))].map(value => <option key={value}>{value}</option>)}</select></label>
    </div>
    {picked && <div className="en-result" key={workload + clients}>
      <Table label="HTTP admission comparison" columns={['Successful response metrics', '10C.1 · immediate rejection', '10C.2 · bounded waiting']}>
        <tr><th scope="row">Median latency (ms)</th><td>{numberLabel(picked.median[0])}</td><td>{numberLabel(picked.median[1])}</td></tr>
        <tr><th scope="row">p95 latency (ms)</th><td>{numberLabel(picked.p95[0])}</td><td>{numberLabel(picked.p95[1])}</td></tr>
        <tr><th scope="row">Successful responses / s</th><td>{numberLabel(picked.throughput[0])}</td><td>{numberLabel(picked.throughput[1])}</td></tr>
        <tr><th scope="row">HTTP errors (% of all responses)</th><td>{numberLabel(picked.error[0])}%</td><td>{numberLabel(picked.error[1])}%</td></tr>
      </Table>
    </div>}
    <p className="en-note">{performance.rounds} rounds per workload and client level, with one request per client each round. Response timing includes reading the body. Waiting reduced rejected requests in the measured bursts and can increase latency for accepted requests. Each phase used the same loopback harness.</p>
    <details className="iq-details">
      <summary>DuckDB fresh and reused service measurements</summary>
      <p>Phase 10A recorded five fresh-service samples and 25 reused-service samples per workload. Fresh service includes validation and can include first import. Filesystem caches remained intact.</p>
      <Table label="Serving latency measurements" columns={['DuckDB workload', 'Fresh median ms', 'Fresh p95 ms', 'Reused median ms', 'Reused p95 ms']}>
        {servingTimes.map(([label, ...times]) => <tr key={label}><th scope="row">{label}</th>{times.map((value, index) => <td key={index}>{three(value)}</td>)}</tr>)}
      </Table>
    </details>
    <p className="en-note">Sources · Phase 10A serving verification and {performance.source}</p>
  </Panel>;
}

export default function Benchmarks() {
  const query = useArchive(['engineering-benchmarks'], benchmarkEvidence);
  const [size, setSize] = useState<number>();
  const [metric, setMetric] = useState<'time' | 'rate'>('time');
  const [included, include] = useState<Engine[]>(engineKeys);
  const [reference, setReference] = useState<Engine>('dataframe');
  const [trialEngine, chooseTrialEngine] = useState('all');
  const [warmups, showWarmups] = useState(false);
  const [inspection, inspect] = useState('');
  const summary = query.data?.summary.rows ?? [];
  const trials = query.data?.trials.rows ?? [];
  const sizes = [...new Set(summary.flatMap(row => row.dataset_size === null ? [] : [row.dataset_size]))].sort((a, b) => a - b);
  const datasetSize = size ?? sizes.at(-1);
  const rows = engineKeys.flatMap(key => summary.filter(row => row.engine === key && row.dataset_size === datasetSize && included.includes(key)));
  const comparator = summary.find(row => row.dataset_size === datasetSize && row.engine === reference)?.median_seconds;
  const selectedTrials = trials.filter(row => row.dataset_size === datasetSize && (trialEngine === 'all' || row.engine === trialEngine) &&
    (warmups || row.warmup === false));
  const selected = selectedTrials.find(row => sizesKey(row) === inspection) ?? selectedTrials[0];

  return <>
    {query.isPending || query.isError ? <div className="en-reserved"><Status loading={query.isPending} error={query.error} retry={() => query.refetch()} /></div>
      : !summary.length ? <Status>No published benchmark groups are available.</Status> : <>
        <dl className="iq-metrics en-benchmark-counts">
          <Metric label="Measured trials" value={numberLabel(trials.filter(row => row.warmup === false).length)} />
          <Metric label="Warm-up trials" value={numberLabel(trials.filter(row => row.warmup === true).length)} />
          <Metric label="Published comparison groups" value={numberLabel(summary.length)} />
        </dl>
        <Panel title="Engine comparison" note="One station aggregation on identical inputs. Wall time covers fresh-client startup through validated HDFS read-back.">
          <div className="en-controls en-fields">
            <label>Dataset size<select value={datasetSize} onChange={event => { setSize(Number(event.target.value)); inspect(''); }}>
              {sizes.map(value => <option value={value} key={value}>{numberLabel(value)} records</option>)}</select></label>
            <label>Speedup reference engine<select value={reference} onChange={event => setReference(event.target.value as Engine)}>
              {engineKeys.map(key => <option value={key} key={key}>{engines[key].label}</option>)}</select></label>
            <div className="iq-switch" role="group" aria-label="Benchmark measure">
              <button type="button" aria-pressed={metric === 'time'} onClick={() => setMetric('time')}>Wall time</button>
              <button type="button" aria-pressed={metric === 'rate'} onClick={() => setMetric('rate')}>Records per second</button>
            </div>
          </div>
          <div className="en-engine-filters" role="group" aria-label="Engines to compare">
            {engineKeys.map(key => <label key={key}><input type="checkbox" checked={included.includes(key)} onChange={() =>
              include(items => items.includes(key) ? items.filter(item => item !== key) : [...items, key])} />{engines[key].label}</label>)}
          </div>
          <div className="en-result en-engine-chart" key={datasetSize + ':' + metric}>
            <Chart label="Engine comparison" kind="bar" unit={metric === 'time' ? 's' : 'records/s'} labels={rows.map(row => name(row.engine))}
              axisLabels={rows.map(row => row.engine === 'mapreduce' ? 'Streaming' : row.engine === 'hive' ? 'Hive MR' : name(row.engine))}
              series={rows.map((row, index) => ({
                name: name(row.engine), color: engineColor(row.engine), sparse: true,
                values: rows.map((_, i) => i !== index ? null : metric === 'time' ? row.median_seconds : row.median_records_per_second),
              }))} />
          </div>
          {rows.length > 0 && <Table label="Benchmark medians" columns={['Engine', 'Median wall s', 'Median records/s', 'Reference speedup', 'Measured trials']}>
            {rows.map(row => <tr key={row.engine}><th scope="row">{name(row.engine)}</th><td>{three(row.median_seconds)}</td>
              <td>{numberLabel(row.median_records_per_second)}</td><td>{row.median_seconds && comparator ? (row.median_seconds / comparator).toFixed(2) + '×' : '—'}</td>
              <td>{numberLabel(row.measured_trials)}</td></tr>)}
          </Table>}
          <p className="en-note">Reference speedup divides each engine’s median seconds by the selected reference engine’s median. Throughput is the median of per-trial rates.</p>
        </Panel>
        <Panel title="Individual benchmark trials" note="Compare client-only elapsed time with end-to-end wall time for the selected dataset." className="en-wide">
          <div className="en-controls en-fields">
            <label>Trial engine<select value={trialEngine} onChange={event => { chooseTrialEngine(event.target.value); inspect(''); }}>
              <option value="all">All engines</option>{engineKeys.map(key => <option key={key} value={key}>{name(key)}</option>)}
            </select></label>
            <label className="en-check"><input type="checkbox" checked={warmups} onChange={event => showWarmups(event.target.checked)} />Include warm-ups</label>
          </div>
          {selectedTrials.length ? <Table label="Published benchmark trials" columns={['Trial', 'Status', 'Client time (s)', 'Wall time (s)', 'Records/s']}>
            {selectedTrials.map(row => <tr key={sizesKey(row)} className={selected === row ? 'iq-selected' : ''}>
              <th scope="row"><button type="button" className="en-text-button" aria-pressed={selected === row} onClick={() => inspect(sizesKey(row))}>
                {name(row.engine)} · {row.warmup ? 'warm-up' : 'trial ' + row.trial}</button></th>
              <td>{row.status ?? '—'}</td><td>{three(row.client_seconds)}</td><td>{three(row.wall_seconds)}</td><td>{numberLabel(row.records_per_second)}</td>
            </tr>)}
          </Table> : <Status>No trials match these filters.</Status>}
          {selected && <p className="en-note en-result" key={sizesKey(selected)}><strong>Selected trial</strong> · {name(selected.engine)} · {numberLabel(selected.input_records)} input records,
            {' '}{numberLabel(selected.input_bytes)} input bytes, {numberLabel(selected.output_records)} station groups.
            {selected.map_tasks !== null && selected.reduce_tasks !== null && ' ' + selected.map_tasks + ' map tasks and ' + selected.reduce_tasks + ' reduce tasks.'}</p>}
          <details className="iq-details"><summary>Benchmark methodology</summary>
            <p>All engines read the same two-column CSV and group by deterministic station ID. The coordinator verifies every output station, count and fixed-point energy sum. It rotates engine order and runs trials sequentially. Warm-ups are excluded from measured medians.</p>
            <p>The client-only timer still includes client startup and execution. Primary wall time also includes the coordinator’s read-back and validation. Hadoop and Hive run on one YARN node. Spark runs in local mode. These timings describe a single-machine workload.</p>
          </details>
        </Panel>
      </>}
    <SparkExperiments />
    <div className="en-wide"><ServingPerformance /></div>
  </>;
}
