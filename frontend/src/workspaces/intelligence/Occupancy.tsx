import { useState, type KeyboardEvent } from 'react';
import { Chart, Coverage, DateFilter, Metric, Panel, StationFilter, Status } from './components';
import { dateLabel, hourLabel, numberLabel, read, sameSnapshot, useArchive, useDirectory, weekdays, type Dates, type Schema } from './data';

type Cell = Schema['ActivityProfilesRow'];
const seasons = ['all', 'winter', 'spring', 'summer', 'autumn'];
const hours = Array.from({ length: 24 }, (_, hour) => hour);
const dayMs = 86400000;

function Heatmap({ cells }: { cells: Cell[] }) {
  const [active, setActive] = useState(12);
  const indexed = new Map(cells.map(row => [(row.weekday! - 1) * 24 + row.hour!, row]));
  const chosen = indexed.get(active);
  const sufficient = (row?: Cell) => row?.sufficient_coverage === true && row.average_observed_occupied_ports != null && (row.occupancy_sample_hours ?? 0) > 0;
  const max = Math.max(0, ...cells.map(row => sufficient(row) ? row.average_observed_occupied_ports! : 0));
  const describe = (row?: Cell) => !row ? 'Missing observation' : !sufficient(row) ? 'Insufficient evidence'
    : numberLabel(row.average_observed_occupied_ports) + ' average occupied ports';
  function move(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const offsets: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -24, ArrowDown: 24 };
    const offset = offsets[event.key];
    if (offset === undefined) return;
    event.preventDefault();
    const next = Math.max(0, Math.min(167, index + offset));
    setActive(next);
    event.currentTarget.closest('.iq-heat-scroll')?.querySelector<HTMLButtonElement>('[data-cell="' + next + '"]')?.focus();
  }
  return <>
    <div className="iq-heat-scroll" role="region" aria-label="Occupancy heatmap. Use arrow keys to move between hours and days.">
      <div className="iq-heat">
        <span />
        {hours.map(hour => <span key={hour}>{hour % 3 === 0 ? hourLabel(hour) : ''}</span>)}
        {weekdays.flatMap((day, dayIndex) => [<strong key={day}>{day}</strong>, ...hours.map(hour => {
          const index = dayIndex * 24 + hour;
          const row = indexed.get(index);
          const mean = row?.average_observed_occupied_ports ?? 0;
          const band = sufficient(row) ? row?.activity_band : undefined;
          const label = day + ' ' + hourLabel(hour) + ' · ' + describe(row) + (band ? ' · ' + band.replaceAll('_', ' ') : '');
          return <button key={index} type="button" data-cell={index} tabIndex={index === active ? 0 : -1}
            aria-label={label} aria-pressed={index === active} title={label}
            className={sufficient(row) ? 'iq-heat-observed' : row ? 'iq-heat-sparse' : 'iq-heat-missing'}
            style={sufficient(row) ? { background: 'color-mix(in srgb, #265e56 ' + (max ? mean / max * 100 : 0) + '%, #e7eee9)' } : undefined}
            onClick={() => setActive(index)} onKeyDown={event => move(event, index)} />;
        })])}
      </div>
    </div>
    <div className="iq-heat-key"><span><i />0–{numberLabel(max)} average occupied ports</span><span><i className="iq-heat-sparse" />Insufficient evidence</span><span><i className="iq-heat-missing" />Missing</span></div>
    <div className="iq-cell-detail" aria-live="polite">
      <strong>{weekdays[Math.floor(active / 24)]} · {hourLabel(active % 24)} Pacific</strong>
      <span>{describe(chosen)}</span>
      {chosen && <span>{numberLabel(chosen.occupancy_sample_days)} occupancy sample days · {numberLabel(chosen.occupancy_sample_hours)} sample hours · {numberLabel(chosen.arrival_sample_days)} arrival sample days</span>}
      {sufficient(chosen) && chosen?.activity_band && <span>Published activity band · {chosen.activity_band.replaceAll('_', ' ')}</span>}
    </div>
  </>;
}

function activityLabel(row: Cell | undefined) {
  return row?.weekday && row.hour !== null ? weekdays[row.weekday - 1] + ' ' + hourLabel(row.hour) : 'Insufficient evidence';
}

function localHour(row: Schema['OccupancyHourlyRow']) {
  const offset = row.utc_offset_minutes;
  const utc = offset === null ? '' : ' (UTC' + (offset < 0 ? '−' : '+') + String(Math.floor(Math.abs(offset) / 60)).padStart(2, '0') + ':' + String(Math.abs(offset) % 60).padStart(2, '0') + ')';
  return row.local_date + ' ' + hourLabel(row.local_hour ?? 0) + utc;
}

export default function Occupancy() {
  const [station, setStation] = useState('');
  const [filters, setFilters] = useState<Dates>({});
  const [season, setSeason] = useState('all');
  const directory = useDirectory();
  const selected = directory.data?.rows.find(row => row.station_id === station);
  const peak = useArchive(['occupancy-peak', station], async signal => {
    const page = await read.peak(station, signal);
    if (directory.data) sameSnapshot(directory.data, page);
    return page;
  });
  const publishedEnd = peak.data?.coverage.end;
  const end = selected?.last_observed_date ?? (typeof publishedEnd === 'string' ? publishedEnd : undefined);
  const latest = end ? { date_to: end, date_from: new Date(Date.parse(end) - 13 * dayMs).toISOString().slice(0, 10) } : {};
  const dates = filters.date_from ? filters : latest;
  const timeline = useArchive(['occupancy', station, dates], async signal => {
    const page = await read.occupancy(station, dates, signal);
    if (peak.data) sameSnapshot(peak.data, page);
    return page;
  }, Boolean(dates.date_from && peak.data));
  const profile = useArchive(['occupancy-profile', station, season], async signal => {
    const page = await read.profile(station, season, signal);
    if (peak.data) sameSnapshot(peak.data, page);
    return page;
  }, Boolean(peak.data));
  const observed = timeline.data?.rows ?? [];
  const cells = profile.data?.rows ?? [];
  const quieter = cells.filter(row => row.sufficient_coverage && row.activity_band === 'quieter').sort((a, b) => (a.activity_percentile ?? 1) - (b.activity_percentile ?? 1));
  const busier = cells.filter(row => row.sufficient_coverage && row.activity_band === 'busier').sort((a, b) => (b.activity_percentile ?? 0) - (a.activity_percentile ?? 0));
  const rangePeak = observed.reduce<number | null>((high, row) => row.peak_occupied_ports === null ? high : Math.max(high ?? 0, row.peak_occupied_ports), null);
  return <>
    <div className="iq-filters">
      <StationFilter value={station} stations={directory.data?.rows ?? []} disabled={!directory.data} change={id => { setStation(id); setFilters({}); }} />
      {end && <DateFilter key={station + end} value={latest} apply={setFilters} maxDays={93} hint="The timeline supports windows of up to 93 days. Seasonal profiles use the full archive for the selected device or network." />}
      {directory.isError && <Status error={directory.error} retry={() => directory.refetch()} />}
    </div>
    <dl className="iq-metrics iq-occupancy-metrics">
      <Metric label="Archive peak" value={numberLabel(peak.data?.rows[0]?.peak_occupied_ports)} note="simultaneously occupied ports" />
      <Metric label="Window peak" value={numberLabel(rangePeak)} note="simultaneously occupied ports" />
      <Metric label="Positive occupancy hours" value={timeline.data ? numberLabel(observed.length) : '—'} note="archived UTC-hour observations in the window" />
      {selected && <Metric label="Observed device ports" value={numberLabel(selected.observed_ports)} note="distinct ports across device history" />}
    </dl>
    <Panel title="Connected-port timeline" note={dates.date_from ? dateLabel(dates.date_from) + ' – ' + dateLabel(dates.date_to) + ' · Pacific time' : undefined}>
      {peak.isPending || peak.isError ? <Status loading={peak.isPending} error={peak.error} retry={() => peak.refetch()} />
        : timeline.isPending || timeline.isError ? <Status loading={timeline.isPending && Boolean(end)} error={timeline.error} retry={() => timeline.refetch()} />
        : <div className="iq-result" key={station + dates.date_from + dates.date_to}>
          <Chart label="Recorded occupancy hour" unit="ports" zoom labels={observed.map(localHour)}
            axisLabels={observed.map(row => (row.local_date?.slice(5) ?? '—') + ' ' + hourLabel(row.local_hour ?? 0))}
            times={observed.map(row => row.hour_epoch ?? 0)} gap={3600}
            series={[
              { name: 'Peak occupied', color: '#534879', values: observed.map(row => row.peak_occupied_ports) },
              { name: 'Mean occupied', color: '#2b6158', values: observed.map(row => row.average_observed_occupied_ports) },
            ]} />
        </div>}
      <p className="iq-method">Connected time includes idle time. The hourly archive publishes positive occupancy. Gaps represent hours without a published positive observation. UTC offsets distinguish repeated Pacific clock hours.</p>
    </Panel>
    <div className="iq-occupancy-layout">
      <Panel title="The weekly rhythm" note="Mean occupied ports by weekday and local hour · select a cell to inspect its sample">
        <label className="iq-season">Season<select value={season} onChange={event => setSeason(event.target.value)}>
          {seasons.map(value => <option key={value} value={value}>{value === 'all' ? 'All seasons' : value[0]!.toUpperCase() + value.slice(1)}</option>)}
        </select></label>
        {peak.isError ? <Status error={peak.error} retry={() => peak.refetch()} />
          : profile.isPending || profile.isError ? <Status loading={profile.isPending} error={profile.error} retry={() => profile.refetch()} /> :
            cells.length ? <div className="iq-result" key={station + season}><Heatmap cells={cells} /></div> : <Status>Insufficient evidence. No profile observations are available.</Status>}
      </Panel>
      <aside className="iq-findings">
        <p className="iq-kicker">Historical activity bands</p>
        <p><strong>{activityLabel(quieter[0])}</strong> Quieter period</p>
        <p><strong>{activityLabel(busier[0])}</strong> Busier period</p>
        <p>{cells.filter(cell => cell.sufficient_coverage).length} of {weekdays.length * hours.length} weekday/hour buckets meet the published sample threshold.</p>
      </aside>
    </div>
    <details className="iq-details"><summary>Interpreting occupancy and evidence</summary>
      <p>Occupied ports count simultaneous connections. Observed ports count distinct device-port pairs identified over the record’s history. Utilization would require verified capacity for each time bucket. Archived patterns describe historical activity only.</p>
      <p>The backend ranks recurring periods using observed occupancy and arrivals. A ranking requires at least 12 observed days for each metric, at least eight adequately sampled buckets and variation within the selected scope and season.</p>
    </details>
    {peak.data && <Coverage pages={[timeline.data ?? peak.data, ...(profile.data ? [profile.data] : [])]} />}
  </>;
}
