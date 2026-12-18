import { useQuery } from '@tanstack/react-query';
import { useId, useState } from 'react';
import type { components } from '../../api/schema';
import { duration, energy } from '../trips/data';
import { getArchiveProfile, type ArchiveStation, type RegistryStation } from './data';
import './station-history.css';

type History = RegistryStation['historical'];
type ProfileRow = components['schemas']['ActivityProfilesRow'];
type Cell = {
  weekday: number; hour: number; arrivals: number | null; rate: number | null;
  occupancy: number | null; sampleHours: number; arrivalDays: number; sufficient: boolean; band: string;
};
type Metric = 'arrivals' | 'occupancy';
const days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const integer = new Intl.NumberFormat('en-US');
const decimal = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 });
const hours = Array.from({ length: 24 }, (_, hour) => hour);
const hourLabel = (hour: number) => `${String(hour).padStart(2, '0')}:00`;

function fromArchive(rows: ProfileRow[]): Cell[] {
  return rows.flatMap((row) => row.weekday == null || row.hour == null ? [] : [{
    weekday: row.weekday, hour: row.hour, arrivals: row.arrivals, rate: row.average_arrivals_per_observed_day,
    occupancy: row.average_observed_occupied_ports, sampleHours: row.occupancy_sample_hours ?? 0,
    arrivalDays: row.arrival_sample_days ?? 0, sufficient: row.sufficient_coverage === true,
    band: row.activity_band ?? '',
  }]);
}

function fromHistory(history: History): Cell[] {
  return history.hourly.map((row) => ({
    weekday: row.weekday, hour: row.hour, arrivals: row.arrivals, rate: row.average_arrivals_per_observed_day,
    occupancy: row.average_observed_occupied_ports, sampleHours: row.occupancy_sample_hours,
    arrivalDays: row.arrival_sample_days, sufficient: row.activity_band !== 'insufficient_coverage',
    band: row.activity_band,
  }));
}

function Stat({ label, value }: { label: string; value: string | number | null | undefined }) {
  return <div><dt>{label}</dt><dd>{value ?? 'Unavailable'}</dd></div>;
}

type Totals = (number | null)[];

function PatternTotals({ weekdays, hourly }: { weekdays: Totals; hourly: Totals }) {
  return <details className="history-disclosure">
    <summary>Weekday and hourly arrivals</summary>
    {[{ name: 'Weekday arrivals', values: weekdays, labels: days },
      { name: 'Hourly arrivals', values: hourly, labels: hours.map(hourLabel) }].map(({ name, values, labels }) => (
      <section className="history-totals" key={name} aria-label={name}>
        <h4>{name}</h4>
        {values.length ? <ul>{values.map((value, index) => <li key={index}>
          <span>{labels[index]}</span><i aria-hidden="true" style={{ width: `${(value ?? 0) / Math.max(1, ...values.map((total) => total ?? 0)) * 100}%` }} />
          <strong>{value == null ? '—' : integer.format(value)}</strong>
        </li>)}</ul> : <p>No recorded arrival totals available.</p>}
      </section>
    ))}
  </details>;
}

function Heatmap({ cells }: { cells: Cell[] }) {
  const [metric, setMetric] = useState<Metric>('occupancy');
  const [day, setDay] = useState(1);
  const [hour, setHour] = useState(12);
  const hatch = useId();
  const indexed = new Map(cells.map((cell) => [cell.weekday * 24 + cell.hour, cell]));
  const title = metric === 'occupancy' ? 'Observed occupancy' : 'Observed arrivals';
  const unit = metric === 'occupancy' ? 'average occupied ports' : 'arrivals per observed day';
  function value(cell?: Cell) {
    if (!cell?.sufficient) return null;
    return metric === 'occupancy' ? (cell.sampleHours > 0 ? cell.occupancy : null)
      : (cell.arrivalDays > 0 ? cell.rate : null);
  }
  const max = Math.max(0, ...cells.map((cell) => value(cell) ?? 0));
  const selected = indexed.get(day * 24 + hour);
  const selectedValue = value(selected);
  return <section className="history-pattern">
    <div className="history-modes" role="group" aria-label="Historical heatmap measure">
      <button type="button" aria-pressed={metric === 'occupancy'} onClick={() => setMetric('occupancy')}>Occupancy</button>
      <button type="button" aria-pressed={metric === 'arrivals'} onClick={() => setMetric('arrivals')}>Arrivals</button>
    </div>
    <svg viewBox="0 0 335 115" role="img" aria-label={`${title} by weekday and hour. Hatched cells have insufficient data. Exact values are available below.`}>
      <defs><pattern id={hatch} width="4" height="4" patternUnits="userSpaceOnUse">
        <rect width="4" height="4" fill="#e3ded4" /><path d="M0 4 4 0" stroke="#b3ab9d" strokeWidth=".7" />
      </pattern></defs>
      {[0, 6, 12, 18, 23].map((tick) => <text key={tick} x={39 + 12 * tick} y="9" textAnchor="middle">{hourLabel(tick).slice(0, 2)}</text>)}
      {days.map((name, index) => <g key={name}>
        <text x="27" y={23 + 13 * index} textAnchor="end">{name}</text>
        {hours.map((clock) => {
          const recorded = value(indexed.get((index + 1) * 24 + clock));
          const fill = recorded === null ? `url(#${hatch})` : recorded === 0 ? '#f0ebe2'
            : `color-mix(in srgb, #9e3616 ${20 + (recorded / max) * 80}%, #f0ebe2)`;
          return <rect className="history-cell" key={clock} x={34 + 12 * clock} y={15 + 13 * index}
            width="11" height="12" fill={fill} stroke={index + 1 === day && clock === hour ? '#171612' : '#d1cbc0'}>
            <title>{name} {hourLabel(clock)} · {recorded == null ? 'Insufficient evidence' : `${decimal.format(recorded)} ${unit}`}</title>
          </rect>;
        })}
      </g>)}
    </svg>
    <p className="history-scale">0–{decimal.format(max)} {unit} <span>Hatched · insufficient evidence</span></p>
    <details className="history-disclosure">
      <summary>Inspect a weekday and hour</summary>
      <div className="history-period-select">
        <label>Day <select value={day} onChange={(event) => setDay(Number(event.target.value))}>
          {days.map((name, index) => <option key={name} value={index + 1}>{name}</option>)}</select></label>
        <label>Hour <select value={hour} onChange={(event) => setHour(Number(event.target.value))}>
          {hours.map((clock) => <option key={clock} value={clock}>{hourLabel(clock)}</option>)}</select></label>
      </div>
      <p>{selectedValue === null ? 'Insufficient evidence for this period.' : `${decimal.format(selectedValue)} ${unit}`}</p>
      {selected && <p>{selected.arrivalDays} arrival sample days · {selected.sampleHours} occupancy sample hours</p>}
    </details>
  </section>;
}

function ArchivePatterns({ cells, weekdays, hourly }: { cells: Cell[]; weekdays: Totals; hourly: Totals }) {
  if (!cells.some((cell) => cell.sufficient)) {
    return <p className="history-note">Insufficient historical evidence for a reliable weekday and hour profile.</p>;
  }
  return <>
    <Heatmap cells={cells} />
    <PatternTotals weekdays={weekdays} hourly={hourly} />
    <div className="history-bands">
      {(['quieter', 'busier'] as const).map((band) => {
        const ranked = cells.filter((cell) => cell.sufficient && cell.band === band);
        return <div key={band}><h4>Historically {band}</h4>
          <p>{ranked.length > 0 ? ranked.slice(0, 3).map(({ weekday, hour }) => `${days[weekday - 1]} ${hourLabel(hour)}`).join(' · ')
            : 'No ranked periods'}</p>
          {ranked.length > 3 && <small>Showing 3 of {ranked.length} archived periods</small>}
        </div>;
      })}
    </div>
  </>;
}

function ArchiveNotice({ start, end, timezone }: { start: string; end: string; timezone: string }) {
  return <footer className="history-footer">
    <p>Archive coverage {start} to {end} · {timezone.replaceAll('_', ' ')}</p>
    <p>Archive observations only. Occupancy includes connected idle time. These observations do not indicate current charger availability or wait times.</p>
  </footer>;
}

export function ArchivedStationHistory({ station, contentId }: { station: ArchiveStation; contentId?: string }) {
  const query = useQuery({
    queryKey: ['station-explorer', 'history-profile', station.station_id, contentId],
    queryFn: ({ signal }) => getArchiveProfile(station.station_id!, contentId, signal),
    enabled: Boolean(station.station_id), staleTime: 5 * 60_000,
  });
  const rows = query.data?.rows ?? [];
  const cells = fromArchive(rows);
  const valid = rows.filter((row) => (row.valid_connection_count ?? 0) > 0 && row.average_connection_seconds != null);
  const sample = valid.reduce((sum, row) => sum + row.valid_connection_count!, 0);
  const connectionSeconds = sample > 0 ? valid.reduce((sum, row) =>
    sum + Number(row.average_connection_seconds) * row.valid_connection_count!, 0) / sample : null;
  const totals = (count: number, filter: (cell: Cell, index: number) => boolean): Totals =>
    rows.length ? Array.from({ length: count }, (_, index) => {
      const observed = cells.filter((cell) => filter(cell, index) && cell.arrivalDays > 0 && cell.arrivals != null);
      return observed.length ? observed.reduce((sum, cell) => sum + cell.arrivals!, 0) : null;
    }) : [];
  return <section className="station-history station-history-brief" aria-label="Historical station intelligence">
    <p className="history-kicker">Direct archive record</p>
    <h3>Historical observations</h3>
    <dl className="history-stats">
      <Stat label="Recorded sessions" value={station.sessions == null ? null : integer.format(station.sessions)} />
      <Stat label="Delivered energy" value={station.total_energy_kwh == null ? null : energy(Number(station.total_energy_kwh))} />
      <Stat label="Average session duration" value={connectionSeconds == null ? null : duration(connectionSeconds)} />
      {sample > 0 && <Stat label="Valid connected sessions" value={integer.format(sample)} />}
    </dl>
    {station.first_observed_date && station.last_observed_date &&
      <p className="history-note">Station observations · {station.first_observed_date} to {station.last_observed_date}</p>}
    {query.isPending && <p role="status">Loading archived activity…</p>}
    {query.isError && <p role="alert">{query.error.message}</p>}
    {query.isSuccess && <ArchivePatterns cells={cells}
      weekdays={totals(7, (cell, index) => cell.weekday === index + 1)}
      hourly={totals(24, (cell, index) => cell.hour === index)} />}
    <ArchiveNotice start="2011-07-29" end="2020-12-31" timezone="America/Los_Angeles" />
  </section>;
}

export function RegistryStationHistory({ history }: { history?: History }) {
  const summary = history?.match.status === 'matched' ? history.summary : null;
  const evidence = history?.match.candidates.find((candidate) => candidate.site_id === history.match.site_id);
  return <section className="station-history station-history-brief" aria-label="Historical station intelligence">
    <p className="history-kicker">Local archive</p>
    <h3>Historical observations</h3>
    {history && summary ? <>
      <dl className="history-stats">
        <Stat label="Match confidence" value={history.match.confidence} />
        <Stat label="Recorded sessions" value={integer.format(summary.sessions)} />
        <Stat label="Delivered energy" value={energy(summary.total_energy_kwh)} />
        <Stat label="Average session duration" value={summary.average_connection_seconds == null ? null : duration(summary.average_connection_seconds)} />
        <Stat label="Observed ports" value={summary.observed_ports} />
        <Stat label="Observation dates" value={`${summary.first_arrival_date} to ${summary.last_arrival_date}`} />
      </dl>
      {evidence && <p className="history-note">
        Match evidence · {Math.round(evidence.distance_m)} m · {[
          evidence.address_agrees && 'matching address', evidence.name_agrees && 'matching name',
          `equipment ${evidence.equipment.replaceAll('_', ' ')}`,
        ].filter(Boolean).join(' · ')}
      </p>}
      <ArchivePatterns cells={history.status === 'available' ? fromHistory(history) : []}
        weekdays={history.weekday_arrivals} hourly={history.hour_arrivals} />
      <ArchiveNotice start={history.archive_start} end={history.archive_end} timezone={history.timezone} />
    </> : <p className="history-note">{history?.status === 'ambiguous'
      ? 'Multiple historical sites matched. No profile is shown.'
      : history?.status === 'catalog_unavailable' ? 'The historical catalog is unavailable.'
        : 'No verified match to the charging archive.'}</p>}
  </section>;
}
