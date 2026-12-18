import { lazy, Suspense, useState, type FormEvent, type ReactNode } from 'react';
import { NavLink } from 'react-router-dom';
import { dateLabel, metricName, stationKey, stationName, useProvenance, type ArchivePage, type Dates, type DemandMetric, type Station } from './data';
import type { ChartProps } from './Plot';

const Plot = lazy(() => import('./Plot'));
export const intelligenceTabs = [
  { key: 'overview', label: 'Overview' },
  { key: 'demand', label: 'Demand' },
  { key: 'stations', label: 'Stations' },
  { key: 'occupancy', label: 'Occupancy' },
] as const;
export type Workspace = typeof intelligenceTabs[number]['key'];

export function Navigation() {
  return <nav className="iq-nav" aria-label="Intelligence workspaces">
    {intelligenceTabs.map(tab => <NavLink key={tab.key} to={'/intelligence/' + tab.key}>{tab.label}</NavLink>)}
  </nav>;
}

export function Metric({ label, value, note }: { label: string; value: ReactNode; note?: ReactNode }) {
  return <div className="iq-metric"><dt>{label}</dt><dd key={String(value)}>{value}</dd>{note && <dd className="iq-metric-note">{note}</dd>}</div>;
}

export function Status({ children, error, loading, retry }: {
  children?: ReactNode; error?: Error | null; loading?: boolean; retry?: () => void;
}) {
  if (loading) return <p className="iq-state" role="status"><span className="iq-loading" /> Loading archive observations…</p>;
  if (error) return <div className="iq-state" role="alert"><p>{error.message}</p>{retry && <button type="button" onClick={retry}>Retry</button>}</div>;
  return <p className="iq-state">{children ?? 'No observations in this selection.'}</p>;
}

export function Coverage({ pages, children }: { pages: ArchivePage[]; children?: ReactNode }) {
  const [open, setOpen] = useState(false);
  const provenance = useProvenance(open);
  return <details className="iq-details" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Coverage and provenance</summary>
    {children}
    <ul>{pages.map(page => {
      const source = provenance.data?.content_id === page.content_id ? provenance.data.datasets[page.dataset]?.source : undefined;
      return <li key={page.dataset}>
        <strong>{page.dataset.replaceAll('_', ' ')}</strong> · {dateLabel(typeof page.coverage.start === 'string' ? page.coverage.start : null)} – {dateLabel(typeof page.coverage.end === 'string' ? page.coverage.end : null)}
        {source && <small>Source <code>{source}</code></small>}
        <small>Snapshot <code>{page.content_id}</code></small>
      </li>;
    })}</ul>
    {open && provenance.isPending && <Status loading />}
    {open && provenance.isError && <Status error={provenance.error} retry={() => provenance.refetch()} />}
  </details>;
}

export function Panel({ title, note, children, className = '' }: {
  title: string; note?: ReactNode; children: ReactNode; className?: string;
}) {
  return <section className={'iq-panel ' + className}><h2>{title}</h2>{note && <p className="iq-note">{note}</p>}{children}</section>;
}

export function Chart(props: ChartProps) {
  if (!props.series.some(series => series.values.some(value => value !== null))) return <Status />;
  return <Suspense fallback={<Status loading />}><Plot {...props} /></Suspense>;
}

export function MetricSwitch({ value, change }: { value: DemandMetric; change: (value: DemandMetric) => void }) {
  return <div className="iq-switch" role="group" aria-label="Demand metric">
    {(['sessions', 'energy'] as const).map(metric => <button type="button" key={metric} aria-pressed={value === metric} onClick={() => change(metric)}>{metricName(metric)}</button>)}
  </div>;
}

export function StationFilter({ stations, value, change, disabled }: {
  stations: Station[]; value: string; change: (station: string) => void; disabled?: boolean;
}) {
  return <label>Device record<select value={value} disabled={disabled} onChange={event => change(event.target.value)}>
    <option value="">Entire network</option>
    {stations.flatMap(row => row.station_id ? [<option key={row.station_id} value={row.station_id}>
      {stationName(row)} · {row.first_observed_date ?? 'Unknown date'} · {stationKey(row)}
    </option>] : [])}
  </select></label>;
}

export function DateFilter({ value, apply, month = false, hint, maxDays }: {
  value: Dates; apply: (dates: Dates) => void; month?: boolean; hint?: string; maxDays?: number;
}) {
  const unit = month ? 7 : 10;
  const [from, setFrom] = useState(value.date_from?.slice(0, unit) ?? '');
  const [to, setTo] = useState(value.date_to?.slice(0, unit) ?? '');
  const [error, setError] = useState('');
  function submit(event: FormEvent) {
    event.preventDefault();
    if (from && to && from > to) return setError('The end must be on or after the start.');
    if (maxDays && (!from || !to || (Date.parse(to) - Date.parse(from)) / 86400000 >= maxDays)) {
      return setError('Choose a start and end within ' + maxDays + ' calendar days.');
    }
    setError('');
    apply({ date_from: from ? from + (month ? '-01' : '') : undefined, date_to: to ? to + (month ? '-01' : '') : undefined });
  }
  return <form className="iq-dates" onSubmit={submit}>
    <label>{month ? 'From month' : 'From date'}<input type={month ? 'month' : 'date'} value={from} onChange={event => setFrom(event.target.value)} /></label>
    <label>{month ? 'Through month' : 'Through date'}<input type={month ? 'month' : 'date'} value={to} onChange={event => setTo(event.target.value)} /></label>
    <button className="iq-action">Apply dates</button>
    <button type="button" onClick={() => {
      setError('');
      setFrom(maxDays ? value.date_from ?? '' : '');
      setTo(maxDays ? value.date_to ?? '' : '');
      apply({});
    }}>{maxDays ? 'Latest window' : 'All dates'}</button>
    {hint && <p className="iq-filter-note">{hint}</p>}
    {error && <p className="iq-filter-note" role="alert">{error}</p>}
  </form>;
}

export function Table({ label, columns, children }: { label: string; columns: string[]; children: ReactNode }) {
  return <div className="iq-table-scroll" role="region" aria-label={label} tabIndex={0}>
    <table aria-label={label}><thead><tr>{columns.map(name => <th scope="col" key={name}>{name}</th>)}</tr></thead><tbody>{children}</tbody></table>
  </div>;
}
