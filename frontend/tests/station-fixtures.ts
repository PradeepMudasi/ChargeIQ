import type { ArchiveStation, RegistryStation, Source } from '../src/workspaces/stations/data';

function archiveStation(id: string, name: string, longitude: number, latitude: number,
  connector: string, technology: string): ArchiveStation {
  return {
    station_id: id, station_name: name, city: 'Palo Alto', state: 'California',
    longitude, latitude, site_id: 'fixture-site', geo_eligible: true, location_quality: 'plot_ready',
    observed_ports: 3, connector_types: [connector], charging_technologies: [technology],
    sessions: 120, total_energy_kwh: '636.50', first_observed_date: '2018-02-07',
    last_observed_date: '2020-12-19',
  };
}

export const archivePage = {
  dataset: 'stations', data_kind: 'historical_observations', content_id: 'fixture-snapshot',
  coverage: { basis: 'source_archive', start: '2011-07-29', end: '2020-12-31' },
  rows: [
    archiveStation('fixture-civic', 'Civic Center Archive', -122.144, 37.441, 'J1772', 'Level 2'),
    archiveStation('fixture-library', 'Library Archive', -122.1441, 37.4411, 'J1772', 'Level 2'),
    archiveStation('fixture-depot', 'Depot Archive', -122.081, 37.45, 'NEMA 5-20R', 'Level 1'),
  ],
  limit: 500, offset: 0, next_offset: null,
};

export const registrySource: Source = { provider: 'nlr', fetched_at: '2025-02-10T09:00:00Z', cache_hit: true };

export const registryStation: RegistryStation = {
  station_id: 901001, name: 'Civic Center Registry', address: '100 Example Avenue', city: 'Palo Alto', state: 'CA',
  longitude: -122.144, latitude: 37.441, distance_miles: 0.3, access_code: 'public',
  access_hours: 'Weekdays', restricted_access: true, registry_status_code: 'E',
  connector_types: ['J1772COMBO'], compatibility: 'compatible', pricing: null,
  historical: {
    status: 'available', match: { status: 'matched', confidence: 'high', site_id: 'fixture-site',
      reason: 'fixture_identity', candidates: [] },
    summary: {
      first_arrival_date: '2018-02-07', last_arrival_date: '2020-12-19', observed_devices: 1, observed_ports: 3,
      sessions: 120, total_energy_kwh: 636.5, average_energy_kwh: 5.3, arrival_sample_days: 60,
      valid_connection_count: 120, average_connection_seconds: 3600, valid_charging_count: 120,
      average_charging_seconds: 2700, occupancy_sample_days: 60, occupancy_sample_hours: 300,
      occupied_port_seconds: 432000, average_observed_occupied_ports: 0.4, peak_occupied_ports: 2,
    },
    hourly: [{ weekday: 1, hour: 12, arrivals: 17, arrival_sample_days: 50, average_arrivals_per_observed_day: 0.34,
      occupancy_sample_days: 50, occupancy_sample_hours: 50, occupied_port_seconds: 180000,
      average_observed_occupied_ports: 1, peak_occupied_ports: 2, activity_band: 'busier' }],
    weekday_arrivals: [17, 0, 0, 0, 0, 0, 0], hour_arrivals: [], quieter_periods: [], busier_periods: [[1, 12]],
    data_kind: 'historical_observations',
    archive_start: '2011-07-29', archive_end: '2020-12-31', timezone: 'America/Los_Angeles',
  },
};

export function registryEnvelope<T>(data: T) {
  return {
    status: 'ok', data_kind: 'external_station_registry', data,
    provider_errors: [], requests: { nlr: 0, ors: 0, total: 0 },
  };
}
