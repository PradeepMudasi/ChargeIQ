import { useQuery } from '@tanstack/react-query';
import { ChevronDown, ChevronRight, Crosshair, LocateFixed, Search, SlidersHorizontal, X, Zap } from 'lucide-react';
import { LocationInput } from '../locations/LocationInput';
import { cities, matchesState } from '../locations/cities';
import { useLayoutEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ApiError } from '../../api/client';
import { archiveStation, connectorName, distanceMiles, getArchive, getRegistryDetails, looksLikeCoordinates,
  parseCoordinates, registryConnectors, registryStation, searchRegistry,
  type Coordinates, type RegistrySearch, type Source, type Station } from './data';
import { archiveCenter, StationMap } from './StationMap';
import { ArchivedStationHistory, RegistryStationHistory } from './StationHistory';
import './station-explorer.css';

type Mode = Station['mode'];
type SearchFields = { location: string; radius: string; connector: string; level: string; vehicle: '' | 'compact' | 'touring' };

const initialFields: SearchFields = { location: '', radius: '5', connector: '', level: '', vehicle: '' };
const registryLevels = { '1': 'Level 1', '2': 'Level 2', dc_fast: 'DC fast' };
const registryStatus: Record<string, string> = { E: 'Operational listing', P: 'Planned listing', T: 'Temporarily unavailable listing' };
const explicitQuery = { retry: false, refetchOnMount: false, refetchOnReconnect: false } as const;

function sourceDescription(source: Source) {
  const date = new Date(source.fetched_at);
  const time = Number.isNaN(date.valueOf()) ? source.fetched_at : date.toISOString().replace('T', ' ').replace(/\.\d{3}Z$/, ' UTC');
  return `${source.provider.toUpperCase()} · Retrieved ${time}${source.cache_hit ? ' · Cached' : ''}`;
}

function errorText(error: unknown) {
  if (error instanceof ApiError) {
    switch (error.body.code) {
      case 'providers_disabled': return 'External station registry providers are disabled.';
      case 'provider_unconfigured': return 'The external station registry needs server configuration.';
      case 'no_match': return 'No location matched your search. Try a more specific place or coordinates.';
      default: return error.message;
    }
  }
  return 'ChargeIQ could not complete the request.';
}

function Facts({ items }: { items: [string, string | number | null | undefined][] }) {
  return (
    <dl className="station-facts">{items.map(([label, value]) => value === null || value === undefined || value === ''
      ? null : <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
  );
}

function StationDetails({ station, source, vehicle, contentId, onClose }: {
  station: Station; source?: Source; vehicle: SearchFields['vehicle']; contentId?: string; onClose: () => void;
}) {
  const closeButton = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => { closeButton.current?.focus({ preventScroll: true }); }, []);
  const registry = station.mode === 'registry' ? station.row : undefined;
  const detail = useQuery({
    queryKey: ['station-explorer', 'details', registry?.station_id],
    queryFn: ({ signal }) => getRegistryDetails(registry!.station_id, signal),
    enabled: Boolean(registry), ...explicitQuery,
  });
  const details = detail.data?.data;
  const row = details?.station ?? registry;
  const archive = station.mode === 'archive' ? station.row : undefined;
  const compatibility = registry?.compatibility;

  return (
    <aside className="station-panel station-details" aria-labelledby="station-details-title">
      <div className="station-panel-heading">
        <span className="eyebrow">{archive ? 'Historical station' : 'External registry'}</span>
        <button type="button" ref={closeButton} className="station-icon-button" aria-label="Close station details" onClick={onClose}><X size={18} /></button>
      </div>
      <h2 id="station-details-title">{row?.name ?? station.name}</h2>
      {archive && (
        <>
          <p className="station-note">{[archive.city, archive.state].filter(Boolean).join(', ')}</p>
          <ArchivedStationHistory station={archive} contentId={contentId} />
          <details className="station-archived-equipment">
            <summary>Archived equipment</summary>
            <Facts items={[
              ['Observed connectors', archive.connector_types?.join(', ')],
              ['Observed technology', archive.charging_technologies?.join(', ')],
              ['Observed ports', archive.observed_ports],
            ]} />
            <p className="station-note">Current equipment and availability are unverified.</p>
          </details>
        </>
      )}
      {row && (
        <>
          {detail.isPending && <p className="station-note" role="status">Loading registry details…</p>}
          {detail.isError && (
            <div className="station-detail-error" role="status">
              <p>{errorText(detail.error)} Showing the search listing.</p>
              <button type="button" className="station-text-button" onClick={() => void detail.refetch()}>Retry details</button>
            </div>
          )}
          <Facts items={[
            ['Address', [row.address, row.city, row.state].filter(Boolean).join(', ')],
            ['Registry status', row.registry_status_code ? registryStatus[row.registry_status_code] ?? row.registry_status_code : null],
            ['Listed access', row.access_code],
            ['Access restriction', row.restricted_access === true ? 'Restrictions reported' : null],
            ['Listed hours', row.access_hours],
            ['Listed connectors', row.connector_types?.map(connectorName).join(', ')],
            ['Preset connector match', vehicle ? (compatibility === 'compatible' ? 'Reported connector matches' : 'Unverified') : null],
          ]} />
          <p className="station-note">Registry listing only. Live availability, pricing, and charging speed are unverified.</p>
          {(details?.source ?? source) && <p className="station-note">{sourceDescription((details?.source ?? source)!)}</p>}
          <RegistryStationHistory history={row.historical} />
        </>
      )}
    </aside>
  );
}

export default function StationExplorer() {
  const [searchParams] = useSearchParams();
  const [mode, setMode] = useState<Mode>('archive');
  const [collapsed, setCollapsed] = useState(false);
  const [fields, setFields] = useState<SearchFields>(initialFields);
  const [applied, setApplied] = useState<SearchFields>(initialFields);
  const [request, setRequest] = useState<RegistrySearch | null>(null);
  const [selection, setSelection] = useState<string | null>(() => searchParams.get('archive'));
  const [validation, setValidation] = useState('');
  const centerRef = useRef<Coordinates>(archiveCenter);
  const searchToggle = useRef<HTMLButtonElement>(null);
  const selectionTrigger = useRef<HTMLButtonElement | null>(null);
  const restoreFocus = useRef(false);
  const archive = useQuery({
    queryKey: ['station-explorer', 'archive'],
    queryFn: ({ signal }) => getArchive(signal),
    staleTime: 5 * 60_000,
    enabled: mode === 'archive',
  });
  const registry = useQuery({
    queryKey: ['station-explorer', 'nearby', request],
    queryFn: ({ signal }) => searchRegistry(request!, signal),
    enabled: mode === 'registry' && request !== null,
    ...explicitQuery,
  });

  const archiveConnectors = useMemo(() => [...new Set(archive.data?.rows.flatMap((row) => row.connector_types ?? []))].sort(), [archive.data]);
  const archiveLevels = useMemo(() => [...new Set(archive.data?.rows.flatMap((row) => row.charging_technologies ?? []))].sort(), [archive.data]);
  const archiveNameCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const row of archive.data?.rows ?? []) {
      const name = row.station_name ?? 'Archived station';
      counts.set(name, (counts.get(name) ?? 0) + 1);
    }
    return counts;
  }, [archive.data]);
  const searchCenter = useMemo(() => parseCoordinates(applied.location), [applied.location]);
  const stations = useMemo(() => {
    if (mode === 'registry') return (registry.data?.data.stations ?? [])
      .filter((row) => !applied.vehicle || row.compatibility === 'compatible').map(registryStation);
    const term = applied.location.toLowerCase();
    const indexedCity = cities.find((city) => city.toLowerCase() === term);
    const [city, state] = indexedCity?.toLowerCase().split(', ') ?? [];
    return (archive.data?.rows ?? []).flatMap(archiveStation).filter((station) => {
      if (station.mode !== 'archive') return false;
      const row = station.row;
      const matchesLocation = searchCenter
        ? station.point !== null && distanceMiles(searchCenter, station.point) <= Number(applied.radius)
        : city && state ? row.city?.trim().toLowerCase() === city && matchesState(state, row.state)
          : `${station.name} ${row.city ?? ''} ${row.state ?? ''}`.toLowerCase().includes(term);
      return matchesLocation && (!applied.connector || row.connector_types?.includes(applied.connector))
        && (!applied.level || row.charging_technologies?.includes(applied.level));
    });
  }, [applied, archive.data, mode, registry.data, searchCenter]);
  const selected = stations.find((station) => station.key === selection);
  const activeQuery = mode === 'archive' ? archive : registry;
  const hasSearch = mode === 'archive' || request !== null;
  const disabled = registry.error instanceof ApiError && ['providers_disabled', 'provider_unconfigured'].includes(registry.error.body.code);
  const total = registry.data?.data.total_results;
  const archiveCoverage = archive.data?.coverage;

  useLayoutEffect(() => {
    if (selection !== null || !restoreFocus.current) return;
    restoreFocus.current = false;
    const trigger = selectionTrigger.current;
    (trigger?.isConnected ? trigger : searchToggle.current)?.focus({ preventScroll: true });
    selectionTrigger.current = null;
  }, [selection]);

  function switchMode(next: Mode) {
    if (next === mode) return;
    setMode(next);
    setFields(initialFields);
    setApplied(initialFields);
    setRequest(null);
    setSelection(null);
    setValidation('');
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const location = fields.location.trim();
    const coordinates = parseCoordinates(location);
    const radius = Number(fields.radius);
    if ((mode === 'registry' && !location) || (looksLikeCoordinates(location) && !coordinates)) {
      setValidation(location ? 'Enter longitude from −180 to 180, then latitude from −90 to 90.' : 'Enter a place or longitude, latitude.');
      return;
    }
    if (!fields.radius || !Number.isFinite(radius) || radius < 0 || radius > 500) {
      setValidation('Enter a radius from 0 to 500 miles.');
      return;
    }
    setSelection(null);
    setValidation('');
    setApplied({ ...fields, location });
    if (mode === 'registry') {
      const next: RegistrySearch = {
        location: coordinates ?? location, radius_miles: radius, limit: 50,
        ...(fields.vehicle && { vehicle: fields.vehicle }),
        filters: { access: 'public', status: 'E', connector: fields.connector || 'all', level: fields.level || 'all' },
      };
      if (JSON.stringify(request) === JSON.stringify(next)) void registry.refetch({ cancelRefetch: false });
      else setRequest(next);
    }
  }

  return (
    <main id="main" tabIndex={-1} className="station-explorer">
      <StationMap stations={stations} mode={mode} selected={selection} searchCenter={searchCenter}
        centerRef={centerRef} onSelect={(key) => { selectionTrigger.current = null; setSelection(key); }} />
      <aside className={`station-panel station-search ${selected ? 'station-search-behind-details' : ''}`} aria-labelledby="station-explorer-title">
        <div className="station-panel-heading">
          <div><p className="eyebrow"><Zap size={13} aria-hidden="true" /> Drive</p><h1 id="station-explorer-title">Station explorer</h1></div>
          <button type="button" ref={searchToggle} className="station-icon-button" aria-label={collapsed ? 'Expand search panel' : 'Collapse search panel'}
            aria-expanded={!collapsed} aria-controls="station-search-content" onClick={() => setCollapsed(!collapsed)}>
            <ChevronDown className={collapsed ? '' : 'station-chevron-up'} size={18} />
          </button>
        </div>
        <div id="station-search-content" hidden={collapsed}>
          <div className="station-mode" aria-label="Station data source" role="group">
            <button type="button" aria-pressed={mode === 'archive'} onClick={() => switchMode('archive')}>Historical archive</button>
            <button type="button" aria-pressed={mode === 'registry'} onClick={() => switchMode('registry')}>External registry</button>
          </div>
          <form className="station-form" onSubmit={submit}>
            <label htmlFor="station-location">{mode === 'archive' ? 'Station, city or coordinates' : 'Place or coordinates'}</label>
            <div className="station-location">
              <LocationInput id="station-location" value={fields.location}
                label={mode === 'archive' ? 'Station, city or coordinates' : 'Place or coordinates'}
                aria-describedby="station-location-hint" placeholder={mode === 'archive' ? 'Palo Alto or longitude, latitude' : 'Enter a place or longitude, latitude'}
                onChange={(location) => setFields({ ...fields, location })} />
              <button className="station-icon-button" type="button" aria-label="Use map center" title="Use map center" onClick={() =>
                setFields({ ...fields, location: centerRef.current.map((coordinate) => coordinate.toFixed(5)).join(', ') })}><Crosshair size={17} /></button>
            </div>
            <small id="station-location-hint">Offline U.S. city suggestions</small>
            <div className="station-form-actions">
              <label htmlFor="station-radius">Radius (mi)
                <input id="station-radius" type="number" min={0} max={500} step="any" required value={fields.radius}
                  onChange={(event) => setFields({ ...fields, radius: event.target.value })} />
              </label>
              <button className="station-search-button" type="submit"><Search size={16} aria-hidden="true" /> Search</button>
            </div>
            {validation && <p className="station-note" role="alert">{validation}</p>}
            <details className="station-filters">
              <summary><SlidersHorizontal size={15} aria-hidden="true" /> Filters<ChevronDown size={14} aria-hidden="true" /></summary>
              <div className="station-filter-fields">
                <label>Connector
                  <select value={fields.connector} onChange={(event) => setFields({ ...fields, connector: event.target.value })}>
                    <option value="">Any connector</option>
                    {mode === 'archive' ? archiveConnectors.map((value) => <option key={value}>{value}</option>)
                      : Object.entries(registryConnectors).map(([code, label]) => <option value={code} key={code}>{label}</option>)}
                  </select>
                </label>
                <label>{mode === 'archive' ? 'Observed technology' : 'Charging level'}
                  <select value={fields.level} onChange={(event) => setFields({ ...fields, level: event.target.value })}>
                    <option value="">Any</option>
                    {mode === 'archive' ? archiveLevels.map((value) => <option key={value}>{value}</option>)
                      : Object.entries(registryLevels).map(([code, label]) => <option value={code} key={code}>{label}</option>)}
                  </select>
                </label>
                {mode === 'registry' && <label>Vehicle connector compatibility
                  <select value={fields.vehicle} onChange={(event) => setFields({ ...fields, vehicle: event.target.value as SearchFields['vehicle'] })}>
                    <option value="">Any vehicle</option><option value="compact">Compact preset</option><option value="touring">Touring preset</option>
                  </select>
                </label>}
              </div>
            </details>
          </form>
          <p className="station-note station-coverage">{mode === 'archive'
            ? typeof archiveCoverage?.start === 'string' && typeof archiveCoverage.end === 'string' ? `Archive coverage ${archiveCoverage.start} to ${archiveCoverage.end}. Radius applies to coordinate searches.` : 'Radius applies to coordinate searches.'
            : 'Searches public operational listings. Selecting a result requests its registry details.'}</p>
          <section className="station-results" aria-label="Station results" aria-busy={activeQuery.isFetching}>
            {hasSearch && activeQuery.isFetching && <p role="status">Searching stations…</p>}
            {hasSearch && activeQuery.isError && (
              <div role="status">
                <p>{errorText(activeQuery.error)}</p>
                {mode === 'registry' && disabled
                  ? <button type="button" className="station-text-button" onClick={() => switchMode('archive')}>Browse historical archive</button>
                  : <button type="button" className="station-text-button" onClick={() => void activeQuery.refetch()}>Try again</button>}
              </div>
            )}
            {!hasSearch && <p>Enter a location to search the external registry.</p>}
            {hasSearch && !activeQuery.isFetching && !activeQuery.isError && (
              <p role="status">{stations.length === 0 ? 'No stations match this search.' : `${stations.length} ${stations.length === 1 ? 'station' : 'stations'}${total !== undefined && total > stations.length ? ` shown · ${total} registry matches` : ''}`}</p>
            )}
            {mode === 'registry' && applied.vehicle && registry.data && <p className="station-note">Showing reported connector matches from the returned listings.</p>}
            {registry.data?.status === 'partial' && mode === 'registry' && <p className="station-note">The registry returned partial results.</p>}
            {stations.length > 0 && (
              <ul className="station-result-list">
                {stations.map((station) => (
                  <li key={station.key}>
                    <button type="button" aria-pressed={selected?.key === station.key} onClick={(event) => {
                      selectionTrigger.current = event.currentTarget;
                      setSelection(station.key);
                    }}>
                      <span className="station-result-icon"><LocateFixed size={16} aria-hidden="true" /></span>
                      <span><strong>{station.name}</strong><small>{[station.row.city, station.row.state].filter(Boolean).join(', ') || 'Location details unavailable'}
                        {station.mode === 'archive' && (archiveNameCounts.get(station.name) ?? 0) > 1 ? ` · Device ${station.key.slice(0, 12)}` : ''}
                        {station.mode === 'registry' && station.row.distance_miles !== null ? ` · ${station.row.distance_miles.toFixed(1)} mi` : ''}</small></span>
                      <ChevronRight size={15} aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </aside>
      {selected && <StationDetails key={selected.key} station={selected} source={registry.data?.data.source} contentId={archive.data?.contentId}
        vehicle={applied.vehicle} onClose={() => { restoreFocus.current = true; setSelection(null); }} />}
    </main>
  );
}
