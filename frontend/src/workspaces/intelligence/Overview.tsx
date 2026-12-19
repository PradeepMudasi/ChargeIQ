import { ArrowUpRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Chart, Coverage, Metric, Panel, Status } from './components';
import { count, dateLabel, groupDemand, numberLabel, precise, read, sameSnapshot, useArchive, useProvenance } from './data';

const headlineEnergy = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const links = [
  ['demand', 'Demand analytics', 'Follow charging sessions and energy over time.'],
  ['stations', 'Station analytics', 'Compare individual records in the archive.'],
  ['occupancy', 'Occupancy analytics', 'Inspect connected-port activity by time of week.'],
];

export default function Overview() {
  const totals = useArchive(['overview'], async signal => {
    const overview = await read.overview(signal);
    const sites = await read.sites(signal);
    sameSnapshot(overview, sites);
    return { overview, sites };
  });
  const evidence = useArchive(['overview-evidence'], async signal => {
    const years = await read.network('year', signal);
    const directory = await read.stations(signal);
    const profile = await read.profile('', 'all', signal);
    sameSnapshot(years, directory);
    sameSnapshot(years, profile);
    return { years, directory, profile };
  });
  const provenance = useProvenance();
  const row = totals.data?.overview.rows[0];
  const aligned = !totals.data || !evidence.data || totals.data.overview.content_id === evidence.data.years.content_id;
  const publication = totals.data && provenance.data?.content_id === totals.data.overview.content_id ? provenance.data : undefined;
  const years = evidence.data?.years.rows ?? [];
  const strongest = years.filter(year => year.sessions !== null).reduce<typeof years[number] | undefined>(
    (top, year) => (year.sessions ?? 0) > (top?.sessions ?? 0) ? year : top, undefined);
  const directory = evidence.data?.directory.rows ?? [];
  const technologies = new Map<string, number>();
  for (const device of directory) {
    const observed = device.charging_technologies?.length ? device.charging_technologies : ['Unknown'];
    for (const type of new Set(observed)) technologies.set(type, (technologies.get(type) ?? 0) + 1);
  }
  const tech = [...technologies].sort((a, b) => b[1] - a[1]);
  const week = groupDemand((evidence.data?.profile.rows ?? []).map(cell => ({
    ...cell, sessions: cell.arrivals, total_energy_kwh: cell.arrival_energy_kwh,
  })), cell => cell.weekday == null ? null : cell.weekday < 6 ? 'Weekdays' : 'Weekends');
  week.sort((a, b) => a.label.localeCompare(b.label));

  return <>
    {totals.isPending || totals.isError
      ? <Status loading={totals.isPending} error={totals.error} retry={() => totals.refetch()} />
      : row && totals.data ? <section className="iq-overview-summary" aria-label="Historical network totals">
        <div><p className="iq-kicker">Observed charging sessions</p>
          <strong className="iq-headline-value">{numberLabel(row.sessions)}</strong>
          <p>{dateLabel(row.first_start_date)} – {dateLabel(row.last_start_date)} · Pacific time</p>
        </div>
        <dl className="iq-metrics">
          <Metric label="Delivered energy" value={row.total_energy_kwh == null ? '—' : headlineEnergy.format(Number(row.total_energy_kwh))} note="kWh" />
          <Metric label="Mean energy per session" value={numberLabel(row.average_energy_kwh)} note="kWh / session" />
          <Metric label="Historical device records" value={numberLabel(row.distinct_station_ids)} />
          <Metric label="Observed device-port pairs" value={numberLabel(row.distinct_ports)} />
          <Metric label="Geographical sites" value={count.format(totals.data.sites.rows.length)} />
        </dl>
      </section> : <Status />}
    {evidence.isPending || evidence.isError
      ? <Status loading={evidence.isPending} error={evidence.error} retry={() => evidence.refetch()} />
      : !aligned ? <Status error={new Error('The evidence and totals are from different archive snapshots. Refresh the page.')} />
      : evidence.data && <div className="iq-overview-evidence iq-result">
        <Panel title="Annual charging activity" note="Sessions by start year. Archive boundary years may cover only part of the calendar year.">
          <Chart label="Annual sessions" unit="sessions" kind="bar" labels={years.map(year => year.period_start?.slice(0, 4) ?? '—')}
            series={[{ name: 'Sessions', color: '#2b6158', values: years.map(year => year.sessions) }]} />
        </Panel>
        <aside className="iq-findings">
          <p className="iq-kicker">Archive findings</p>
          {strongest && <p><strong>{strongest.period_start?.slice(0, 4)}</strong> recorded the most sessions of any year in the archive, with {numberLabel(strongest.sessions)}.</p>}
          <p><strong>{count.format(new Set(directory.flatMap(device => device.station_name ? [device.station_name] : [])).size)}</strong> distinct reported names appear in the device directory. Devices can share a name or a grouped geographical site. A device can have multiple observed ports.</p>
          <p>These counts describe the historical archive.</p>
        </aside>
        <Panel title="Observed charging technology" note="Device records reporting each technology. A record can appear in several categories.">
          <Chart label="Technology" kind="bar" unit="records" labels={tech.map(([type]) => type)}
            series={[{ name: 'Device records', color: '#875938', values: tech.map(([, value]) => value) }]} />
        </Panel>
        <Panel title="Weekday and weekend arrivals" note="Total recorded sessions across five weekdays and two weekend days.">
          <Chart label="Day type" kind="bar" unit="sessions" labels={week.map(day => day.label)}
            series={[{ name: 'Arrivals', color: '#534879', values: week.map(day => day.sessions) }]} />
        </Panel>
        <div className="iq-span">
          <Coverage pages={[...(totals.data ? [totals.data.overview, totals.data.sites] : []), evidence.data.years, evidence.data.directory, evidence.data.profile]}>
            {row?.total_energy_kwh != null && <p>Exact delivered energy <data value={String(row.total_energy_kwh)}>{precise.format(Number(row.total_energy_kwh))} kWh</data></p>}
            {publication && <p>{numberLabel(publication.datasets.daily_demand?.rows)} daily groups · {numberLabel(publication.datasets.hourly_arrivals?.rows)} hourly groups · {publication.archive?.timezone}</p>}
            {totals.data && provenance.data && !publication && <p>Publication metadata belongs to a different snapshot.</p>}
          </Coverage>
        </div>
      </div>}
    <div className="iq-next">{links.map(([path, title, note]) => <Link key={path} to={'/intelligence/' + path}>
      <strong>{title}<ArrowUpRight size={17} aria-hidden="true" /></strong><span>{note}</span>
    </Link>)}</div>
  </>;
}
