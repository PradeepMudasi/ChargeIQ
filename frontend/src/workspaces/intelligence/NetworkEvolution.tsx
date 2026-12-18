import { useState } from 'react';
import { Chart, Coverage, DateFilter, Metric, MetricSwitch, Panel, Status, Table } from './components';
import { dateLabel, measurement, metricName, numberLabel, read, sameSnapshot, useArchive,
  type Dates, type DemandMetric, type Schema } from './data';

type Period = Schema['NetworkEvolutionRow'];
type Grain = 'year' | 'month';
const periodName = (date: string | null, grain: Grain) => date?.slice(0, grain === 'year' ? 4 : 7) ?? '—';
const changeLabel = (value: number | null) => value === null ? '—' : (value > 0 ? '+' : '') + numberLabel(value) + '%';
const delta = (left: number | null, right: number | null) => left === null || right === null ? '—' : (right > left ? '+' : '') + numberLabel(right - left);

function PeriodComparison({ rows, grain }: { rows: Period[]; grain: Grain }) {
  const [first, setFirst] = useState(rows.at(-2)?.period_start ?? '');
  const [second, setSecond] = useState(rows.at(-1)?.period_start ?? '');
  const left = rows.find(row => row.period_start === first);
  const right = rows.find(row => row.period_start === second);
  const measures: { label: string; get: (row: Period) => number | null }[] = [
    { label: 'Observed active devices', get: row => row.active_stations },
    { label: 'Observed active ports', get: row => row.active_ports },
    { label: 'Sessions', get: row => row.sessions },
    { label: 'Delivered energy (kWh)', get: row => measurement(row, 'energy') },
    { label: 'First-observed devices', get: row => row.first_observed_stations },
    { label: 'First-observed ports', get: row => row.first_observed_ports },
  ];
  if (!left || !right) return <Status>Choose a range with at least two observed periods.</Status>;
  const options = rows.map(row => <option key={row.period_start} value={row.period_start ?? ''}>{periodName(row.period_start, grain)}{row.archive_boundary_period ? ' · boundary' : ''}</option>);
  return <>
    <div className="iq-filters iq-compact-filters">
      <label>Comparison period A<select value={first} onChange={event => setFirst(event.target.value)}>{options}</select></label>
      <label>Comparison period B<select value={second} onChange={event => setSecond(event.target.value)}>{options}</select></label>
    </div>
    <Table label="Historical period comparison" columns={['Measure', 'Period A · ' + periodName(first, grain), 'Period B · ' + periodName(second, grain), 'B minus A']}>
      {measures.map(({ label, get }) => <tr key={label}><th scope="row">{label}</th><td>{numberLabel(get(left))}</td>
        <td>{numberLabel(get(right))}</td><td>{delta(get(left), get(right))}</td></tr>)}
    </Table>
    {(left.archive_boundary_period || right.archive_boundary_period) && <p className="iq-note">A selected period touches an archive boundary and may have partial source coverage.</p>}
  </>;
}

export default function NetworkEvolution() {
  const [grain, setGrain] = useState<Grain>('year');
  const [dates, setDates] = useState<Dates>({});
  const [metric, setMetric] = useState<DemandMetric>('sessions');
  const trends = useArchive(['network', grain, dates], signal => read.network(grain, signal, dates));
  const geography = useArchive(['evolution-geography'], async signal => {
    const overview = await read.overview(signal);
    const sites = await read.sites(signal);
    sameSnapshot(overview, sites);
    return { overview, sites };
  });
  const rows = trends.data?.rows.filter(row => row.period_start !== null) ?? [];
  const last = rows.at(-1);
  const labels = rows.map(row => periodName(row.period_start, grain));
  const archive = geography.data?.overview.rows[0];
  const compatible = !trends.data || !geography.data || trends.data.content_id === geography.data.overview.content_id;
  const sites = geography.data?.sites.rows ?? [];
  const [expanded, setExpanded] = useState(false);
  return <>
    <div className="iq-filters">
      <div className="iq-switch" role="group" aria-label="Network period">
        {(['year', 'month'] as const).map(value => <button key={value} type="button" aria-pressed={grain === value}
          onClick={() => { setGrain(value); setDates({}); }}>{value === 'year' ? 'Annual' : 'Monthly'}</button>)}
      </div>
      <DateFilter key={grain} value={dates} apply={setDates} month={grain === 'month'} year={grain === 'year'}
        hint="Filters select complete published calendar buckets. Archive boundary periods may have partial source coverage." />
    </div>
    {trends.isPending || trends.isError ? <Status loading={trends.isPending} error={trends.error} retry={() => trends.refetch()} />
      : !rows.length ? <Status /> : <div className="iq-result" key={grain + JSON.stringify(dates)}>
        {last && <dl className="iq-metrics iq-evolution-metrics" aria-label="Latest selected period">
          <Metric label="Latest selected period" value={periodName(last.period_start, grain)} note={last.archive_boundary_period ? 'Archive boundary period' : 'Pacific calendar period'} />
          <Metric label="Observed active devices" value={numberLabel(last.active_stations)} />
          <Metric label="Observed active ports" value={numberLabel(last.active_ports)} />
          <Metric label="Recorded sessions" value={numberLabel(last.sessions)} />
        </dl>}
        <Panel title="Observed infrastructure" note="Devices and ports with recorded activity in each period. First observations mark entry into the archive.">
          <Chart label="Observed network period" unit="records" labels={labels} times={rows.map(row => Date.parse(row.period_start!))} zoom
            series={[
              { name: 'Active devices', color: '#2b6158', values: rows.map(row => row.active_stations) },
              { name: 'Active ports', color: '#534879', values: rows.map(row => row.active_ports) },
              { name: 'First-observed devices', color: '#884422', style: 'points', values: rows.map(row => row.first_observed_stations) },
              { name: 'First-observed ports', color: '#6e681e', style: 'points', values: rows.map(row => row.first_observed_ports) },
            ]} />
          <p className="iq-method">These are observed records. Installation dates, installed capacity and closures require separate evidence.</p>
        </Panel>
        <div className="iq-evolution-lower">
          <Panel title="Charging activity" note="Published activity by session start period.">
            <div className="iq-subtoolbar"><MetricSwitch value={metric} change={setMetric} /></div>
            <Chart label="Activity period" unit={metric === 'sessions' ? 'sessions' : 'kWh'} kind="bar" zoom labels={labels}
              series={[{ name: metricName(metric), color: '#534879', values: rows.map(row => measurement(row, metric)) }]} />
            <details className="iq-details"><summary>Published activity and year-over-year change</summary>
              <Table label="Network activity by period" columns={['Period', 'Sessions', 'Delivered kWh', 'Sessions YoY', 'Energy YoY', 'Arrival days']}>
                {rows.map(row => <tr key={row.period_start}><th scope="row">{periodName(row.period_start, grain)}{row.archive_boundary_period && <small>Archive boundary</small>}</th>
                  <td>{numberLabel(row.sessions)}</td><td>{numberLabel(row.total_energy_kwh)}</td>
                  <td>{changeLabel(row.sessions_yoy_pct)}</td><td>{changeLabel(row.energy_yoy_pct)}</td><td>{numberLabel(row.arrival_days)}</td></tr>)}
              </Table>
            </details>
          </Panel>
          <Panel title="Compare periods" note="Select two observed periods at the same calendar grain.">
            <PeriodComparison rows={rows} grain={grain} />
          </Panel>
        </div>
      </div>}
    <Panel title="Geographical evidence" note="All-archive site records with eligible coordinates. Period filters above apply to network trends." className="iq-spaced">
      {geography.isPending || geography.isError ? <Status loading={geography.isPending} error={geography.error} retry={() => geography.refetch()} />
        : !compatible ? <Status error={new Error('Site evidence and the network trend belong to different snapshots. Refresh to compare.')} />
        : <>
          <dl className="iq-metrics iq-site-metrics">
            <Metric label="First recorded session" value={dateLabel(archive?.first_start_date)} />
            <Metric label="Last recorded session" value={dateLabel(archive?.last_start_date)} />
            <Metric label="Archived geographical sites" value={numberLabel(sites.length)} />
          </dl>
          <div className="iq-disclosure-actions">
            <button type="button" className="iq-action" onClick={() => setExpanded(value => !value)} aria-expanded={expanded}>Site observation dates</button>
          </div>
          {expanded && (sites.length ? <Table label="Archived geographical sites" columns={['Site', 'First observed', 'Last observed', 'Devices', 'Ports', 'Sessions', 'Delivered kWh']}>
            {[...sites].sort((a, b) => (b.sessions ?? 0) - (a.sessions ?? 0)).map(row => <tr key={row.site_id}>
              <th scope="row" title={row.site_id ?? undefined}>{row.site_id?.slice(0, 12) ?? '—'}<small>{numberLabel(row.latitude)}, {numberLabel(row.longitude)}</small></th>
              <td>{dateLabel(row.first_observed_date)}</td><td>{dateLabel(row.last_observed_date)}</td>
              <td>{numberLabel(row.observed_devices)}</td><td>{numberLabel(row.observed_ports)}</td>
              <td>{numberLabel(row.sessions)}</td><td>{numberLabel(row.total_energy_kwh)}</td>
            </tr>)}
          </Table> : <Status />)}
        </>}
    </Panel>
    <Coverage pages={[...(trends.data ? [trends.data] : []),
      ...(compatible && geography.data ? [geography.data.overview, geography.data.sites] : []),
    ]} />
  </>;
}
