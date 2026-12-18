import { api, ApiError } from '../../api/client';
import type { components } from '../../api/schema';

type Schema = components['schemas'];
export type RegistrySearch = Schema['NearbyRequest'];
export type ArchiveStation = Schema['StationsRow'];
export type RegistryStation = Awaited<ReturnType<typeof searchRegistry>>['data']['stations'][number];
export type Source = Schema['Source'];
export type Coordinates = [longitude: number, latitude: number];
export type Station =
  | { key: string; name: string; point: Coordinates | null; mode: 'archive'; row: ArchiveStation }
  | { key: string; name: string; point: Coordinates | null; mode: 'registry'; row: RegistryStation };

export const registryConnectors = {
  J1772: 'J1772',
  J1772COMBO: 'CCS (J1772 Combo)',
  TESLA: 'NACS (Tesla)',
  CHADEMO: 'CHAdeMO',
  NEMA1450: 'NEMA 14-50',
  NEMA515: 'NEMA 5-15',
  NEMA520: 'NEMA 5-20',
  J3271: 'J3271',
} as const;

export function connectorName(code: string) {
  return registryConnectors[code as keyof typeof registryConnectors] ?? code;
}

function point(longitude: number | null, latitude: number | null): Coordinates | null {
  return longitude !== null && latitude !== null && Number.isFinite(longitude)
    && Number.isFinite(latitude) && Math.abs(longitude) <= 180 && Math.abs(latitude) <= 90
    ? [longitude, latitude]
    : null;
}

export function parseCoordinates(value: string) {
  const match = /^([+-]?(?:\d+\.?\d*|\.\d+))\s*[, ]\s*([+-]?(?:\d+\.?\d*|\.\d+))$/.exec(value);
  return match ? point(Number(match[1]), Number(match[2])) : null;
}

export function looksLikeCoordinates(value: string) {
  return /^[+\-\d.,\s]+$/.test(value) && /[,\s]/.test(value);
}

export function registryStation(row: RegistryStation): Station {
  return {
    key: `registry-${row.station_id}`, name: row.name ?? `Registry station ${row.station_id}`,
    point: point(row.longitude, row.latitude), mode: 'registry', row,
  };
}

export function archiveStation(row: ArchiveStation): Station[] {
  return row.station_id && row.geo_eligible
    ? [{ key: row.station_id, name: row.station_name ?? 'Archived station',
        point: point(row.longitude, row.latitude), mode: 'archive', row }]
    : [];
}

export function distanceMiles(a: Coordinates, b: Coordinates) {
  const radians = Math.PI / 180;
  const lat = (b[1] - a[1]) * radians;
  const lon = (b[0] - a[0]) * radians;
  const chord = Math.sin(lat / 2) ** 2 +
    Math.cos(a[1] * radians) * Math.cos(b[1] * radians) * Math.sin(lon / 2) ** 2;
  return 3958.8 * 2 * Math.asin(Math.sqrt(Math.min(1, chord)));
}

function requireData<T>(data: T | undefined): T {
  if (data === undefined) {
    throw new ApiError(0, { code: 'invalid_response', message: 'ChargeIQ received an unexpected response.' });
  }
  return data;
}

export async function getArchive(signal: AbortSignal) {
  const rows: ArchiveStation[] = [];
  let offset = 0;
  let contentId: string | undefined;
  let coverage: Record<string, unknown> = {};
  while (true) {
    const response = await api.GET('/intelligence/stations', {
      signal, params: { query: { filter: ['geo_eligible=true'], limit: 500, offset } },
    });
    const page = requireData(response.data);
    if (contentId && contentId !== page.content_id) {
      throw new ApiError(409, { code: 'snapshot_changed', message: 'The archive changed during loading. Try again.' });
    }
    contentId = page.content_id;
    coverage = page.coverage;
    rows.push(...page.rows);
    if (page.next_offset === null || page.next_offset <= offset) return { rows, coverage, contentId };
    offset = page.next_offset;
  }
}

export async function getArchiveProfile(stationId: string, contentId: string | undefined, signal: AbortSignal) {
  const response = await api.GET('/intelligence/occupancy/profiles', {
    signal, params: { query: { filter: ['scope=station', `station_id=${stationId}`, 'season=all'], limit: 200 } },
  });
  const page = requireData(response.data);
  if (contentId && page.content_id !== contentId) {
    throw new ApiError(409, { code: 'snapshot_changed', message: 'The archive changed. Reload Station Explorer to compare the same snapshot.' });
  }
  return page;
}

export async function searchRegistry(body: RegistrySearch, signal: AbortSignal) {
  const response = await api.POST('/drive/stations/nearby', { body, signal });
  return requireData(response.data);
}

export async function getRegistryDetails(stationId: number, signal: AbortSignal) {
  const response = await api.GET('/drive/stations/{station_id}', {
    signal, params: { path: { station_id: stationId } },
  });
  return requireData(response.data);
}
