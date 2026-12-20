import { useQuery } from '@tanstack/react-query';
import { api, ApiError } from '../../api/client';
import type { components } from '../../api/schema';

export type Schema = components['schemas'];
export type Station = Schema['StationsRow'];
export type ArchivePage = { dataset: string; content_id: string; coverage: Record<string, unknown> };
export type Dates = { date_from?: string; date_to?: string };
export type ForecastTarget = 'energy_kwh' | 'sessions';
type Params = Dates & { filter?: string[]; sort?: string; descending?: boolean };
type Page<T> = ArchivePage & { rows: T[]; next_offset: number | null };
type Request<T> = (query: Params & { limit: number; offset: number }, signal: AbortSignal) => Promise<{ data?: Page<T> }>;

const invalidArchive = () => new ApiError(0, {
  code: 'invalid_response', message: 'The archive returned an unexpected response.',
});

export function required<T>(data: T | undefined): T {
  if (data !== undefined) return data;
  throw invalidArchive();
}

export function sameSnapshot(first: { content_id: string }, other: { content_id: string }) {
  if (first.content_id !== other.content_id) {
    throw new ApiError(409, { code: 'snapshot_changed', message: 'The archive changed during loading. Refresh to use a single snapshot.' });
  }
}

async function pages<T>(request: Request<T>, query: Params, signal: AbortSignal, limit = 500, firstOnly = false) {
  const readPage = async (offset: number) => {
    const reply = await request({ ...query, limit, offset }, signal).catch((error: unknown) => {
      if (error instanceof SyntaxError) throw invalidArchive();
      throw error;
    });
    const page = required(reply.data);
    if (!page || typeof page.dataset !== 'string' || typeof page.content_id !== 'string'
      || !page.coverage || typeof page.coverage !== 'object' || Array.isArray(page.coverage)
      || !Array.isArray(page.rows) || page.rows.some(row => !row || typeof row !== 'object' || Array.isArray(row))
      || (page.next_offset !== null && !Number.isSafeInteger(page.next_offset))) throw invalidArchive();
    return page;
  };
  const first = await readPage(0);
  const rows = [...first.rows];
  let previous = 0;
  let offset = first.next_offset;
  while (!firstOnly && offset !== null) {
    if (offset <= previous) throw invalidArchive();
    const next = await readPage(offset);
    sameSnapshot(first, next);
    rows.push(...next.rows);
    previous = offset;
    offset = next.next_offset;
  }
  return { ...first, rows };
}

export const read = {
  overview: (signal: AbortSignal) => pages((query, signal) => api.GET('/intelligence/overview', { params: { query }, signal }), {}, signal),
  daily: (dates: Dates, signal: AbortSignal) => pages((query, signal) => api.GET('/intelligence/demand/daily', { params: { query }, signal }), { ...dates, sort: 'start_date' }, signal),
  hourly: (signal: AbortSignal) => pages((query, signal) => api.GET('/intelligence/demand/hourly', { params: { query }, signal }), { sort: 'start_hour' }, signal),
  stations: (signal: AbortSignal) => pages((query, signal) => api.GET('/intelligence/stations', { params: { query }, signal }), {}, signal),
  sites: (signal: AbortSignal) => pages((query, signal) => api.GET('/intelligence/geography/sites', { params: { query }, signal }), {}, signal),
  network: (grain: string, signal: AbortSignal, dates: Dates = {}) => pages((query, signal) => api.GET('/intelligence/network/evolution', { params: { query }, signal }), { ...dates, filter: ['period_grain=' + grain], sort: 'period_start' }, signal),
  monthly: (station: string, dates: Dates, signal: AbortSignal) => pages((query, signal) => api.GET('/intelligence/stations/monthly', { params: { query }, signal }), { ...dates, filter: ['station_id=' + station], sort: 'period_start' }, signal),
  occupancy: (station: string, dates: Dates, signal: AbortSignal) => pages((query, signal) => api.GET('/intelligence/occupancy/hourly', { params: { query }, signal }), { ...dates, filter: scope(station), sort: 'hour_epoch' }, signal),
  peak: (station: string, signal: AbortSignal) => pages((query, signal) => api.GET('/intelligence/occupancy/hourly', { params: { query }, signal }), { filter: scope(station), sort: 'peak_occupied_ports', descending: true }, signal, 1, true),
  profile: (station: string, season: string, signal: AbortSignal) => pages((query, signal) => api.GET('/intelligence/occupancy/profiles', { params: { query }, signal }), { filter: [...scope(station), 'season=' + season] }, signal),
  compare: async (station_id: string[], signal: AbortSignal) => required((await api.GET('/intelligence/stations/compare', { params: { query: { station_id } }, signal })).data),
  provenance: async (signal: AbortSignal) => required((await api.GET('/engineering/provenance', { signal })).data),
  forecastMetrics: (signal: AbortSignal) => pages((query, signal) => api.GET('/engineering/ml-evaluation', { params: { query }, signal }), {}, signal),
  forecastHoldout: (target: ForecastTarget, model: string, signal: AbortSignal) => pages((query, signal) => api.GET('/intelligence/forecasts/holdout', { params: { query }, signal }), { filter: ['prediction_target=' + target, 'model=' + model], sort: 'target_date' }, signal),
  forecastCutoff: (signal: AbortSignal) => pages((query, signal) => api.GET('/intelligence/forecasts/cutoff', { params: { query }, signal }), {}, signal),
  anomalies: (target: ForecastTarget, dates: Dates, signal: AbortSignal) => pages((query, signal) => api.GET('/intelligence/anomalies', { params: { query }, signal }), { ...dates, filter: ['metric=' + target], sort: 'start_date' }, signal),
  sustainability: (signal: AbortSignal) => pages((query, signal) => api.GET('/intelligence/sustainability', { params: { query }, signal }), {}, signal),
  recordedFees: (signal: AbortSignal) => pages((query, signal) => api.GET('/intelligence/revenue', { params: { query }, signal }), {}, signal),
};

function scope(station: string) {
  return station ? ['scope=station', 'station_id=' + station] : ['scope=network'];
}

export function useArchive<T>(key: unknown[], loader: (signal: AbortSignal) => Promise<T>, enabled = true) {
  return useQuery({ queryKey: ['intelligence', ...key], queryFn: ({ signal }) => loader(signal), enabled, staleTime: 5 * 60_000 });
}

export const useDirectory = () => useArchive(['stations'], read.stations);
export const useProvenance = (enabled = true) => useArchive(['provenance'], read.provenance, enabled);

export const count = new Intl.NumberFormat('en-US');
export const decimal = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 });
const detail = new Intl.NumberFormat('en-US', { maximumFractionDigits: 3 });
export const precise = new Intl.NumberFormat('en-US', { maximumFractionDigits: 6 });
const calendar = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' });
export const dateLabel = (date?: string | null) => date ? calendar.format(new Date(date + 'T00:00:00Z')) : '—';
export const numberLabel = (value?: number | string | null) => value == null ? '—' : decimal.format(Number(value));
export const detailLabel = (value?: number | string | null) => value == null ? '—' : detail.format(Number(value));
export const hourLabel = (hour: number) => String(hour).padStart(2, '0') + ':00';
export const weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
export const weekday = (date: string) => (new Date(date + 'T00:00:00Z').getUTCDay() + 6) % 7;
export const stationName = (row: Station) => row.station_name || 'Unnamed device';
export const stationKey = (row: Station) => row.station_id?.slice(0, 12) ?? 'No identifier';

export function durationLabel(seconds: number | null) {
  if (seconds === null) return '—';
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return minutes + ' min';
  return Math.floor(minutes / 60) + ' h ' + minutes % 60 + ' min';
}

export type DemandMetric = 'sessions' | 'energy';
export type DemandAmount = { sessions: number | null; total_energy_kwh: string | null };
export const metricName = (metric: DemandMetric) => metric === 'sessions' ? 'Sessions' : 'Energy (kWh)';
export function measurement(row: DemandAmount, metric: DemandMetric) {
  return metric === 'sessions' ? row.sessions : row.total_energy_kwh === null ? null : Number(row.total_energy_kwh);
}

// The serving contract publishes fixed-point energy with up to 12 decimal places.
export function groupDemand<T extends DemandAmount>(rows: T[], key: (row: T) => string | null) {
  const totals = new Map<string, { sessions: number | null; energy: bigint | null }>();
  for (const row of rows) {
    const label = key(row);
    if (label === null) continue;
    const total = totals.get(label) ?? { sessions: null, energy: null };
    if (row.sessions !== null) total.sessions = (total.sessions ?? 0) + row.sessions;
    if (row.total_energy_kwh !== null) {
      total.energy = (total.energy ?? 0n) + parseFixedPoint(row.total_energy_kwh);
    }
    totals.set(label, total);
  }
  return [...totals].map(([label, total]) => ({
    label, sessions: total.sessions,
    total_energy_kwh: total.energy === null ? null : fixedPointLabel(total.energy),
  }));
}

function parseFixedPoint(value: string): bigint {
  const match = /^([+-]?)(\d+)(?:\.(\d+))?(?:[eE]([+-]?\d+))?$/.exec(value);

  if (!match) throw invalidArchive();

  const [, sign, whole, fraction = '', exponent = '0'] = match;
  const coefficient = BigInt(whole + fraction);

  if (coefficient === 0n) return 0n;

  const shift = 12 + Number(exponent) - fraction.length;

  if (!Number.isSafeInteger(shift) || Math.abs(shift) > 34) {
    throw invalidArchive();
  }

  const signed = sign === '-' ? -coefficient : coefficient;

  if (shift >= 0) {
    return signed * 10n ** BigInt(shift);
  }

  const divisor = 10n ** BigInt(-shift);

  if (signed % divisor !== 0n) throw invalidArchive();

  return signed / divisor;
}

function fixedPointLabel(value: bigint) {
  const digits = (value < 0n ? -value : value).toString().padStart(13, '0');
  return (value < 0n ? '-' : '') + digits.slice(0, -12) + '.' + digits.slice(-12);
}
