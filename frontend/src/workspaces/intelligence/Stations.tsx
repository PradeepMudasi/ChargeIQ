import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Chart, Coverage, MetricSwitch, Panel, Status, Table } from './components';
import { dateLabel, durationLabel, measurement, metricName, numberLabel, read, sameSnapshot, stationKey, stationName, useArchive, useDirectory,
  type DemandMetric, type Schema, type Station } from './data';

function meanDuration(rows: Schema['ActivityProfilesRow'][], kind: 'connection' | 'charging') {
  let samples = 0;
  let seconds = 0;
  for (const row of rows) {
    const count = row[`valid_${kind}_count`];
    const mean = row[`average_${kind}_seconds`];
    if (count && mean !== null) {
      samples += count;
      seconds += count * Number(mean);
    }
  }
  return samples ? seconds / samples : null;
}

function Identity({ row }: { row: Station }) {
  return <><strong>{stationName(row)}</strong><small>{[row.city, row.state].filter(Boolean).join(', ')}</small>
    <small title={row.station_id ?? undefined}>Device {stationKey(row)}</small></>;
}

function RecordLink({ row }: { row: Station }) {
  return row.geo_eligible && row.station_id
    ? <Link to={'/drive/stations?' + new URLSearchParams({ archive: row.station_id })}>Open in Explorer</Link>
    : <small>No mapped record</small>;
}

function StationComparison({ selection, rows, contentId, metric }: {
  selection: string[]; rows: Station[]; contentId: string; metric: DemandMetric;
}) {
  const details = useArchive(['compare', selection, contentId], async signal => {
    const comparison = selection.length > 1 ? await read.compare(selection, signal) : null;
    if (comparison) sameSnapshot({ content_id: contentId }, comparison);
    const stations = comparison?.stations ?? rows;
    const profiles = new Map<string, Awaited<ReturnType<typeof read.profile>>>();
    for (const id of selection) {
      if (comparison?.missing_station_ids.includes(id)) continue;
      const profile = await read.profile(id, 'all', signal);
      sameSnapshot({ content_id: contentId }, profile);
      profiles.set(id, profile);
    }
    return { stations, profiles, missing: comparison?.missing_station_ids ?? [] };
  });
  const items = details.data?.stations ?? rows;
  return <Panel title="Compare device records" note="All observed dates per record. Differences in coverage affect comparisons." className="iq-comparison">
    <Chart label="Selected device records" kind="bar" unit={metric === 'sessions' ? 'sessions' : 'kWh'}
      labels={items.map(stationKey)} series={[{ name: metricName(metric), color: '#534879', values: items.map(row => measurement(row, metric)) }]} />
    {details.isPending && <Status loading />}
    {details.isError && <Status error={details.error} retry={() => details.refetch()} />}
    {details.data?.missing.map(id => <p key={id} role="status">Comparison has no record for {id}.</p>)}
    <Table label="Selected records" columns={['Device record', 'Observation dates', 'Sessions', 'Delivered kWh', 'kWh / session', 'Connection', 'Charging', 'Observed ports', 'Explorer']}>
      {items.map(row => {
        const profile = details.data?.profiles.get(row.station_id ?? '');
        return <tr key={row.station_id}><th scope="row"><Identity row={row} /></th>
          <td>{dateLabel(row.first_observed_date)}<small>through {dateLabel(row.last_observed_date)}</small></td>
          <td>{numberLabel(row.sessions)}</td><td>{numberLabel(row.total_energy_kwh)}</td>
          <td>{numberLabel(row.sessions && row.total_energy_kwh !== null ? Number(row.total_energy_kwh) / row.sessions : null)}</td>
          <td>{durationLabel(meanDuration(profile?.rows ?? [], 'connection'))}</td>
          <td>{durationLabel(meanDuration(profile?.rows ?? [], 'charging'))}</td>
          <td>{numberLabel(row.observed_ports)}</td><td><RecordLink row={row} /></td></tr>;
      })}
    </Table>
    <details className="iq-details"><summary>Duration methodology</summary>
      <p>Connection and charging means use their own counts of valid observations. The published profiles do not include paired idle durations.</p>
    </details>
  </Panel>;
}

export default function Stations() {
  const [term, setTerm] = useState('');
  const [metric, setMetric] = useState<DemandMetric>('sessions');
  const [selection, setSelection] = useState<string[]>([]);
  const [limit, setLimit] = useState(12);
  const directory = useDirectory();
  const ranked = (directory.data?.rows ?? []).filter(row =>
    [row.station_name, row.city, row.state, row.station_id, row.first_observed_date, row.last_observed_date]
      .some(value => value?.toLowerCase().includes(term.trim().toLowerCase())))
    .sort((a, b) => (measurement(b, metric) ?? -1) - (measurement(a, metric) ?? -1) || (a.station_id ?? '').localeCompare(b.station_id ?? ''));
  const selected = selection.flatMap(id => directory.data?.rows.find(row => row.station_id === id) ?? []);
  return <>
    <div className="iq-filters iq-directory-controls">
      <label>Search the directory<input type="search" value={term} placeholder="Device name, city, date or ID"
        onChange={event => { setTerm(event.target.value); setLimit(12); }} /></label>
      <div><p className="iq-kicker">Rank by</p><MetricSwitch value={metric} change={setMetric} /></div>
    </div>
    {directory.isPending || directory.isError ? <Status loading={directory.isPending} error={directory.error} retry={() => directory.refetch()} /> :
      directory.data && <>
        {selected.length > 0 && <StationComparison selection={selection} rows={selected} contentId={directory.data.content_id} metric={metric} />}
        <Panel title="Historical station directory" note={ranked.length + ' matching device records · Select up to four to compare.'}>
          {selected.length > 0 && <div className="iq-selection" aria-label="Selected devices">
            <button type="button" onClick={() => setSelection([])}>Clear selection</button>
            {selected.map(row => <button type="button" key={row.station_id} onClick={() => setSelection(current => current.filter(id => id !== row.station_id))}>
              Remove {stationName(row)} · {stationKey(row)}</button>)}
          </div>}
          {ranked.length === 0 ? <Status>No device records match this search.</Status> :
            <Table label="Ranked device directory" columns={['Rank', 'Device record', 'Observation dates', 'Sessions', 'Delivered kWh', 'Observed ports', 'Compare', 'Explorer']}>
              {ranked.slice(0, limit).map((row, index) => {
                const id = row.station_id;
                const checked = id !== null && selection.includes(id);
                return <tr key={id ?? index} className={checked ? 'iq-selected' : ''}>
                  <td>{index + 1}</td><th scope="row"><Identity row={row} /></th>
                  <td>{dateLabel(row.first_observed_date)}<small>through {dateLabel(row.last_observed_date)}</small></td>
                  <td>{numberLabel(row.sessions)}</td><td>{numberLabel(row.total_energy_kwh)}</td><td>{numberLabel(row.observed_ports)}</td>
                  <td>{id && <input type="checkbox" checked={checked} disabled={!checked && selection.length >= 4}
                    aria-label={'Compare ' + stationName(row) + ' · ' + stationKey(row)}
                    onChange={() => setSelection(current => checked ? current.filter(item => item !== id) : [...current, id])} />}</td>
                  <td><RecordLink row={row} /></td>
                </tr>;
              })}
            </Table>}
          {limit < ranked.length && <button className="iq-action iq-more" type="button" onClick={() => setLimit(count => count + 12)}>Show more records</button>}
        </Panel>
        <Coverage pages={[directory.data]}><p>Each row represents one stable archived device record. Shared station names do not identify the same device.</p></Coverage>
      </>}
  </>;
}
