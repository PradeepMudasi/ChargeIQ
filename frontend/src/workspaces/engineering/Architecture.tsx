import { useId, useState } from 'react';
import { Panel, Status } from '../intelligence/components';
import { dateLabel, numberLabel, useArchive, useProvenance } from '../intelligence/data';
import { mb, readiness } from './data';
import { preprocessing, runtime } from './evidence';

type Node = { id: string; title: string; tag: string; at: [number, number]; detail: string; format: string; path?: string; datasets?: string[] };
type Edge = readonly [from: string, to: string, evidence?: 'validation' | 'external'];
type Graph = { groups: { title: string; nodes: Node[] }[]; edges: Edge[] };

const historical: Graph = {
  groups: [
    { title: 'Source and preparation', nodes: [
      { id: 'raw', title: 'Raw charging data', tag: 'Source CSV', at: [95, 65], detail: 'The original EV charging session export covers July 2011 through December 2020. Profiling checks field widths, timestamps, numeric values and duplicate records.', format: 'UTF-8 CSV · 33 source fields', path: 'EVChargingStationUsage.csv' },
      { id: 'hdfs', title: 'HDFS ingestion', tag: 'Verified copy', at: [95, 190], detail: 'The ingestion job checks the raw file’s byte length and SHA-256 against the HDFS copy. The development setup is pseudo-distributed on one machine.', format: 'Original CSV bytes in HDFS', path: 'hdfs:///chargeiq/raw/EVChargingStationUsage.csv' },
      { id: 'prep', title: 'Spark preprocessing', tag: 'Clean session facts', at: [95, 315], detail: 'Spark removes exact duplicates, normalizes timestamps, retains quality flags, creates deterministic equipment and session keys, and excludes personal identifiers from processed outputs.', format: 'Year/month-partitioned Parquet and a matching CSV publication', path: 'hdfs:///chargeiq/processed/sessions_parquet' },
    ] },
    { title: 'Parallel analytical engines', nodes: [
      { id: 'mapreduce', title: 'Hadoop MapReduce', tag: 'Streaming · YARN', at: [300, 65], detail: 'Python Streaming tasks aggregate station, daily and hourly data from the processed CSV. The independent rollups validate the published demand series.', format: 'Processed CSV → fixed-point TSV rollups', path: 'hdfs:///chargeiq/analytics/mapreduce/' },
      { id: 'hive', title: 'Hive analytics', tag: 'External tables', at: [300, 190], detail: 'Hive queries the same cleaned sessions through a partitioned Parquet external table. It publishes independent reconciled demand totals, environmental estimates, and comparable fee groups by currency.', format: 'External Parquet → Hive aggregate results', datasets: ['sustainability', 'revenue'] },
      { id: 'spark', title: 'Spark analytics', tag: 'RDD · DataFrame · SQL', at: [300, 315], detail: 'Spark independently aggregates the cleaned facts with RDD, DataFrame and Spark SQL operations. The published DataFrame daily demand series supplies forecast targets.', format: 'CSV / Parquet → analytical Parquet', path: 'hdfs:///chargeiq/analytics/spark/', datasets: ['overview', 'daily_demand', 'hourly_arrivals'] },
    ] },
    { title: 'Historical models and decisions', nodes: [
      { id: 'advanced', title: 'Historical analytics', tag: 'Phase 9A', at: [505, 65], detail: 'Uses cleaned sessions and restricted raw station metadata, checked against prior rollups. It builds the device directory, site groups, historical occupancy, activity profiles, anomalies, and expansion evidence.', format: 'Archived analytical Parquet and curated site evidence', datasets: ['stations', 'sites', 'occupancy_hourly', 'activity_profiles', 'network_evolution', 'anomalies', 'station_monthly'] },
      { id: 'forecast', title: 'Spark MLlib forecasting', tag: 'Phase 8', at: [505, 315], detail: 'Uses Spark daily targets and reconstructed completed-session history from cleaned facts. Hadoop, Hive and Spark rollups corroborate the targets. The pipeline uses chronological validation, a locked 2020 test, and a historical cutoff forecast.', format: 'Spark pipelines and published Parquet forecasts', datasets: ['forecast_metrics', 'forecast_predictions', 'forecast_cutoff'] },
      { id: 'decisions', title: 'Decision support', tag: 'Phase 9C', at: [700, 65], detail: 'Ranks cells and builds hypothetical capacity scenarios from Phase 9A candidate evidence and annual baselines. Reports also include forecast evaluation, historical sites and Hive environmental evidence.', format: 'Curated JSON inputs → scenario results and analytical reports', datasets: ['decision_inputs'] },
      { id: 'checks', title: 'Cross-engine checks', tag: 'Validation boundary', at: [700, 315], detail: 'Demand counts, fixed-point kWh, and grouped keys are reconciled against independently produced Hadoop MapReduce, Hive and Spark publications. Serving reconciliation also verifies selected historical, forecast and benchmark artifacts.', format: 'Published result comparisons and validation reports', datasets: ['benchmark_trials', 'benchmark_summary', 'data_quality'] },
    ] },
    { title: 'Validated publication', nodes: [
      { id: 'snapshot', title: 'Serving snapshot', tag: 'Verified generation', at: [895, 190], detail: 'The allowlisted export combines previously validated analytical outputs and curated JSON. The manifest records physical schemas, row counts, coverage and SHA-256 checksums for a content-addressed generation.', format: 'Zstandard Parquet · curated JSON · manifest', path: 'outputs/serving/manifest.json' },
    ] },
    { title: 'Application runtime', nodes: [
      { id: 'duckdb', title: 'DuckDB', tag: 'Local query engine', at: [1095, 65], detail: 'DuckDB reads allowlisted, verified local tables inside the active generation. A serialized connection serves bounded selections, aggregations and pagination.', format: 'Local Parquet / JSON → typed query rows' },
      { id: 'fastapi', title: 'FastAPI', tag: 'HTTP serving', at: [1095, 190], detail: 'FastAPI validates inputs, serves structured results and report downloads, and bounds the queue for worker-backed requests. Analytical routes use local files. Transportation providers are called only by applicable Drive operations.', format: 'OpenAPI · JSON · downloadable PDF and CSV' },
      { id: 'react', title: 'React frontend', tag: 'Drive · Intelligence · Engineering', at: [1095, 315], detail: 'The React application uses the typed OpenAPI client. Analytical workspaces run against local FastAPI and its serving snapshot. The Drive vehicle calculator uses local backend estimates.', format: 'Typed HTTP results → application views' },
    ] },
  ],
  edges: [
    ['raw', 'hdfs'], ['hdfs', 'prep'], ['prep', 'mapreduce'], ['prep', 'hive'], ['prep', 'spark'],
    ['hdfs', 'advanced'], ['prep', 'advanced'], ['prep', 'forecast'], ['spark', 'forecast'],
    ['mapreduce', 'checks', 'validation'], ['hive', 'checks', 'validation'], ['spark', 'checks', 'validation'],
    ['checks', 'forecast', 'validation'], ['checks', 'snapshot', 'validation'],
    ['advanced', 'decisions'], ['advanced', 'snapshot'], ['decisions', 'snapshot'], ['hive', 'snapshot'],
    ['spark', 'snapshot'], ['forecast', 'snapshot'], ['snapshot', 'duckdb'], ['duckdb', 'fastapi'], ['fastapi', 'react'],
  ],
};

const transport: Graph = {
  groups: [
    { title: 'Separate sources', nodes: [
      { id: 'nlr', title: 'AFDC station registry', tag: 'External · NLR', at: [95, 65], detail: 'The AFDC registry supplies station records, connectors, access, and listing status. These provider results do not describe live port availability.', format: 'Provider JSON station listings' },
      { id: 'ors', title: 'OpenRouteService', tag: 'External · HeiGIT', at: [95, 190], detail: 'OpenRouteService supplies geocoding, driving directions and directed distance/time matrices when enabled and requested.', format: 'Provider JSON · GeoJSON road routes' },
      { id: 'catalog', title: 'Historical site catalog', tag: 'Local archive', at: [95, 315], detail: 'Phase 9B.3 exports validated geographical site observations. The serving snapshot makes them available offline for local archive lookup and historical matching.', format: 'Curated historical JSON', datasets: ['transport_history', 'sites'] },
    ] },
    { title: 'Transport integration', nodes: [
      { id: 'transport', title: 'Transportation services', tag: 'Bounded provider reads', at: [355, 116], detail: 'Server-side clients validate and limit station discovery, geocoding, routing and matrix requests. Responses preserve source and cache metadata. Provider access is optional.', format: 'Normalized provider results' },
    ] },
    { title: 'Matching and planning', nodes: [
      { id: 'matching', title: 'Historical matching', tag: 'Archived context', at: [610, 280], detail: 'An external or supplied station record can match a historical site by identity and coordinates. Ambiguous matches retain that uncertainty. Archived activity describes the historical site.', format: 'Station object + archived site catalog → match evidence' },
      { id: 'routing', title: 'Charging-stop planner', tag: 'Road-validated alternatives', at: [610, 65], detail: 'The planner screens corridor stations, searches feasible battery and charging sequences, and validates finalists against provider road distances under a request budget. A recorded demonstration is available offline.', format: 'Road routes / matrix + compatible registry stations → itinerary' },
    ] },
    { title: 'Drive interface', nodes: [
      { id: 'drive-api', title: 'FastAPI Drive', tag: 'Explicit operations', at: [855, 180], detail: 'Drive APIs return provider-dependent itineraries and registry results, and local historical lookups and battery calculations. Disabled providers do not prevent local analytical reads.', format: 'Typed Drive results and source labels' },
      { id: 'drive-ui', title: 'React Drive', tag: 'Station explorer · Trip planner', at: [1095, 180], detail: 'Drive distinguishes archived evidence, external listing status, and scenario estimates. The historical map and recorded trip diagram can be explored without a live provider call.', format: 'Interactive Drive workflows' },
    ] },
  ],
  edges: [
    ['nlr', 'transport', 'external'], ['ors', 'transport', 'external'], ['transport', 'routing', 'external'],
    ['transport', 'matching', 'external'], ['catalog', 'matching'], ['matching', 'drive-api'], ['catalog', 'drive-api'],
    ['routing', 'drive-api', 'external'], ['transport', 'drive-api', 'external'], ['drive-api', 'drive-ui'],
  ],
};

const routes: Record<string, Node['at'][]> = {
  'hdfs:advanced': [[190, 190], [190, 123], [413, 123], [413, 65]],
  'prep:advanced': [[202, 315], [202, 255], [396, 255], [396, 65]],
  'prep:forecast': [[201, 315], [201, 364], [402, 364], [402, 315]],
  'mapreduce:checks': [[406, 65], [406, 102], [606, 102], [606, 315]],
  'hive:checks': [[402, 190], [600, 190], [600, 315]],
  'spark:checks': [[403, 315], [403, 273], [610, 273], [610, 315]],
  'spark:snapshot': [[410, 315], [410, 239], [792, 239], [792, 190]],
  'forecast:snapshot': [[599, 315], [599, 253], [800, 253], [800, 190]],
};

function curve(from: Node, to: Node) {
  const [x1, y1] = from.at;
  const [x2, y2] = to.at;
  if (x1 === x2) {
    const sign = Math.sign(y2 - y1);
    return 'M ' + x1 + ' ' + (y1 + 34 * sign) + ' V ' + (y2 - 36 * sign);
  }
  const sign = Math.sign(x2 - x1);
  const a = x1 + 85 * sign;
  const b = x2 - 88 * sign;
  const waypoints = routes[from.id + ':' + to.id];
  if (waypoints) return 'M ' + a + ' ' + y1 + ' ' + [...waypoints, [b, y2]].map(([x, y]) => 'L ' + x + ' ' + y).join(' ');
  const mid = (a + b) / 2;
  return 'M ' + a + ' ' + y1 + ' C ' + mid + ' ' + y1 + ' ' + mid + ' ' + y2 + ' ' + b + ' ' + y2;
}

export default function Architecture() {
  const [mode, setMode] = useState<'archive' | 'transport'>('archive');
  const [active, select] = useState('prep');
  const diagramId = useId();
  const snapshot = useProvenance();
  const health = useArchive(['engineering-readiness'], readiness, mode === 'transport');
  const graph = mode === 'archive' ? historical : transport;
  const nodes = graph.groups.flatMap(group => group.nodes);
  const byId = new Map(nodes.map(node => [node.id, node]));
  const picked = byId.get(active) ?? nodes[0]!;
  const incoming = graph.edges.filter(([, to]) => to === picked.id);
  const outgoing = graph.edges.filter(([from]) => from === picked.id);
  const markers = ['archive', 'validation', 'external', 'active'] as const;
  const descriptions = { archive: 'Archive flow', validation: 'Validation check', external: 'External-data flow' };
  const version = ({ hdfs: runtime.hadoop, mapreduce: runtime.hadoop, hive: runtime.hive,
    prep: runtime.spark, spark: runtime.analytics, forecast: runtime.spark, duckdb: runtime.duckdb,
    fastapi: runtime.api, 'drive-api': runtime.api, react: runtime.frontend, 'drive-ui': runtime.frontend } as Record<string, string>)[picked.id];

  function show(next: typeof mode) {
    setMode(next);
    select(next === 'archive' ? 'prep' : 'transport');
  }

  return <>
    <div className="en-controls">
      <div className="iq-switch" role="group" aria-label="Architecture flow">
        <button type="button" aria-pressed={mode === 'archive'} onClick={() => show('archive')}>Historical pipeline</button>
        <button type="button" aria-pressed={mode === 'transport'} onClick={() => show('transport')}>Transportation integration</button>
      </div>
      <p>{mode === 'archive' ? 'Single-node pseudo-distributed Hadoop · Spark local execution' : 'External registry and routing services · local historical context'}</p>
    </div>
    <section className="en-blueprint" aria-label="Interactive architecture diagram">
      <div className="en-blueprint-head"><h2>{mode === 'archive' ? 'From source records to application views' : 'How provider results reach Drive'}</h2>
        <div className="en-flow-key">{Object.entries(descriptions).map(([kind, label]) =>
          <span key={kind}><i data-kind={kind} />{label}</span>)}</div>
      </div>
      <div className="en-graph" key={mode}>
        <svg viewBox="0 0 1200 380" preserveAspectRatio="none" aria-hidden="true">
          <defs>{markers.map(kind => <marker key={kind} id={diagramId + kind} viewBox="0 0 8 8" refX="6" refY="4" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 0 L 8 4 L 0 8 z" className={'en-marker-' + kind} />
          </marker>)}</defs>
          {graph.edges.map(([from, to, type]) => {
            const highlighted = from === active || to === active;
            return <path key={from + to} d={curve(byId.get(from)!, byId.get(to)!)}
              data-flow={type ?? 'archive'} className={highlighted ? 'en-connection-active' : ''}
              markerEnd={'url(#' + diagramId + (highlighted ? 'active' : type ?? 'archive') + ')'} />;
          })}
        </svg>
        {graph.groups.map(group => <div className="en-node-group" key={group.title}>
          <p>{group.title}</p>
          {group.nodes.map(node => <button className="en-node" type="button" key={node.id} aria-pressed={active === node.id}
            style={{ left: node.at[0] / 12 + '%', top: node.at[1] / 3.8 + '%' }} onClick={() => select(node.id)}>
            <strong>{node.title}</strong><small>{node.tag}</small>
          </button>)}
        </div>)}
      </div>
    </section>
    <div className="en-architecture-evidence en-result" key={picked.id}>
      <Panel title={picked.title} note={picked.tag}>
        <p>{picked.detail}</p>
        <dl className="en-facts">
          <div><dt>Formats</dt><dd>{picked.format}</dd></div>
          {version && <div><dt>Documented configuration</dt><dd>{version}</dd></div>}
          {picked.path && <div><dt>Publication path</dt><dd><code>{picked.path}</code></dd></div>}
          {picked.id === 'prep' && <div><dt>Published partitions</dt><dd>{preprocessing.partitions} year/month partitions</dd></div>}
          {picked.id === 'snapshot' && snapshot.data && <div><dt>Snapshot payload</dt><dd>{Object.keys(snapshot.data.datasets).length} datasets · {mb(snapshot.data.payload_bytes)} · {dateLabel(snapshot.data.archive.end)}</dd></div>}
          {picked.datasets && snapshot.data && <div><dt>Published dataset rows</dt><dd>{picked.datasets.flatMap(key => {
            const dataset = snapshot.data.datasets[key];
            return dataset ? [key.replaceAll('_', ' ') + ' ' + numberLabel(dataset.rows)] : [];
          }).join(' · ')}</dd></div>}
          {mode === 'transport' && health.data && <div><dt>Local provider status</dt><dd>AFDC {health.data.providers.nlr?.enabled ? 'enabled' : 'disabled'} · ORS {health.data.providers.ors?.enabled ? 'enabled' : 'disabled'}</dd></div>}
        </dl>
        {(picked.datasets || picked.id === 'snapshot') && (snapshot.isPending || snapshot.isError) &&
          <Status loading={snapshot.isPending} error={snapshot.error} retry={() => snapshot.refetch()} />}
        {mode === 'transport' && health.isError && <Status error={health.error} retry={() => health.refetch()} />}
      </Panel>
      <Panel title="Direct connections" note="Select a connected component to follow its inputs or outputs.">
        <div className="en-connections">
          <div><h3>Inputs</h3>{incoming.length ? incoming.map(([id, , type]) =>
            <button key={id} type="button" onClick={() => select(id)}>{byId.get(id)?.title}<small>{descriptions[type ?? 'archive']}</small></button>) : <p>Source boundary</p>}</div>
          <div><h3>Outputs</h3>{outgoing.length ? outgoing.map(([, id, type]) =>
            <button key={id} type="button" onClick={() => select(id)}>{byId.get(id)?.title}<small>{descriptions[type ?? 'archive']}</small></button>) : <p>Application view</p>}</div>
        </div>
      </Panel>
    </div>
  </>;
}
