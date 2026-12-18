import { ArrowDownRight, CircleAlert, Flag, Zap } from 'lucide-react';
import { Fragment } from 'react';
import { connectors, distance, duration, energy, price, soc, type Itinerary, type Journey, type Station } from './data';

const issues: Record<string, string> = {
  reference_route_unavailable: 'The routing provider could not resolve a reference road route.',
  charging_stops_disabled: 'The reference trip falls below reserve and the stop limit is set to zero.',
  station_metadata_incomplete: 'Incomplete station listings were excluded from timed recommendations.',
  station_power_unknown: 'Compatible charging power is unknown for some listings.',
  corridor_lookup_incomplete: 'Some parts of the station corridor could not be searched.',
  corridor_results_truncated: 'The registry returned more listings than the planner could evaluate.',
  conflicting_station_records: 'Stations with conflicting registry records were excluded.',
  candidate_limit_reached: 'The planner reached its station candidate limit.',
  matrix_unavailable: 'Road distances or times between candidate stops were unavailable.',
  matrix_legs_missing: 'Some connections between candidate stops lacked road distance or duration.',
  expansion_limit_reached: 'The planner reached its search limit.',
  validation_shortlist_limited: 'Only the shortlisted alternatives were checked against road directions.',
  route_validation_unavailable: 'Some shortlisted routes could not be verified against road directions.',
  matrix_itinerary_failed_route_validation: 'A shortlisted route could not maintain the reserve on verified road legs.',
};

const providerIssues: Record<string, string> = {
  request_budget_exhausted: 'The provider request limit was reached.',
  deadline_exceeded: 'The provider deadline was reached.',
  no_match: 'A place could not be found. Try a more specific place or coordinates.',
  not_found: 'The provider could not find a route or location.',
  timeout: 'A provider timed out.',
  rate_limited: 'A provider is rate limited.',
  upstream_unavailable: 'An upstream provider is unavailable.',
};

type BatteryLeg = Pick<Itinerary['legs'][number], 'road' | 'departure_soc_percent' | 'arrival_soc_percent'>;

export function BatteryProgress({ legs, reserve }: { legs: BatteryLeg[]; reserve: number }) {
  const values = legs.flatMap((leg) => [leg.departure_soc_percent, leg.arrival_soc_percent]);
  const total = legs.reduce((distanceM, leg) => distanceM + leg.road.distance_m, 0);
  const scale = Math.max(50, Math.ceil(Math.max(reserve, ...values) / 25) * 25);
  const y = (value: number) => 10 + (scale - value) / scale * 82;
  const x = (meters: number) => 33 + 318 * (total ? meters / total : 0);
  let meters = 0;
  const spans = legs.map((leg) => {
    const start = x(meters);
    meters += leg.road.distance_m;
    return { start, end: x(meters), from: y(leg.departure_soc_percent), to: y(leg.arrival_soc_percent) };
  });
  const start = values[0]!;
  const end = values[values.length - 1]!;
  return <section className="trip-battery" aria-label="Battery progression">
    <div className="trip-battery-label">
      <h3>Battery over distance</h3>
      <span>{soc(start)} → <strong>{soc(end)}</strong></span>
    </div>
    <svg viewBox="0 0 362 112" role="img"
      aria-label={`Battery progression: ${values.map(soc).join(', ')}. Minimum reserve ${soc(reserve)}.`}>
      <rect className="trip-chart-below" x="33" y={y(reserve)} width="318" height={y(0) - y(reserve)} />
      {[0, scale / 2, scale].map((level) => <g key={level}>
        <line className="trip-chart-grid" x1="33" y1={y(level)} x2="351" y2={y(level)} />
        <text x="27" y={y(level) + 3} textAnchor="end">{level}%</text>
      </g>)}
      <line className="trip-chart-reserve" x1="33" y1={y(reserve)} x2="351" y2={y(reserve)} />
      <g className="trip-chart-trace" key={legs.map((leg) => [leg.road.distance_m, leg.departure_soc_percent, leg.arrival_soc_percent].join('/')).join('|')}>
        {spans.map(({ start, end, from, to }, index) => <Fragment key={index}>
          {index > 0 && <line className="trip-chart-charge" x1={start} y1={spans[index - 1]!.to} x2={start} y2={from} />}
          <line className="trip-chart-line" x1={start} y1={from} x2={end} y2={to} />
          <circle className={index ? 'trip-chart-dot trip-chart-charge-dot' : 'trip-chart-dot'} cx={start} cy={from} r="2.7" />
          <circle className="trip-chart-dot" cx={end} cy={to} r="2.7" />
        </Fragment>)}
      </g>
      <text x="33" y="108">0 km</text><text x="351" y="108" textAnchor="end">{distance(total)}</text>
    </svg>
    <div className="trip-battery-caption">
      <span><i className="chart-drive" /> Driving</span>
      {legs.length > 1 && <span><i className="chart-charge" /> Charging</span>}
      <span><i className="chart-reserve" /> {soc(reserve)} reserve</span>
    </div>
  </section>;
}

export function JourneyMetrics({ meters, driving, charging, stops, consumption, cost, arrival, reserve }: {
  meters: number; driving: number; charging: number; stops: number; consumption: number;
  cost: number | null; arrival: number; reserve: number;
}) {
  return <dl className="trip-summary">
    <div className="trip-total"><dt>Modeled journey time</dt><dd>{duration(driving + charging)}</dd>
      <span><span>{distance(meters)}</span><b aria-hidden="true">/</b><span>{stops} charging {stops === 1 ? 'stop' : 'stops'}</span></span></div>
    <div><dt>Driving</dt><dd>{duration(driving)}</dd></div>
    <div><dt>Charging</dt><dd>{stops ? duration(charging) : 'No stops'}</dd></div>
    <div><dt>Driving energy</dt><dd>{energy(consumption)}</dd></div>
    <div><dt>Charging cost (USD)</dt><dd>{price(cost)}</dd></div>
    <div><dt>Arrival charge</dt><dd className={arrival <= reserve + 2 ? 'trip-reserve-near' : ''}>{soc(arrival)}</dd></div>
  </dl>;
}

function StationDetails({ station, onClose }: { station: Station; onClose: () => void }) {
  return <section className="trip-candidate-detail" aria-label="Selected registry candidate">
    <div className="trip-detail-title"><h3>{station.name ?? `Station ${station.station_id}`}</h3>
      <button type="button" onClick={onClose}>Close</button></div>
    {[station.address, station.city, station.state].filter(Boolean).length > 0
      && <p>{[station.address, station.city, station.state].filter(Boolean).join(', ')}</p>}
    <p>{station.connector_types?.map((code) => connectors[code as keyof typeof connectors] ?? code).join(' · ')}</p>
    <p>{station.access_hours ?? 'Access hours unknown'} · {station.pricing ?? 'Registry price unknown'}</p>
  </section>;
}

export function JourneyResults({ journey, itinerary, selected, select, alternative, setAlternative,
  start, end }: {
  journey: Journey;
  itinerary: Itinerary | undefined;
  selected: number | null;
  select: (id: number | null) => void;
  alternative: number;
  setAlternative: (index: number) => void;
  start: string;
  end: string;
}) {
  const data = journey.data!;
  const plan = data.plan;
  const final = itinerary?.legs.at(-1);
  const candidates = data.charging_candidates ?? data.charging_stations;
  const registrySources = plan.registry_sources ?? [];
  const station = candidates.find((candidate) => candidate.station_id === selected);
  const routing = itinerary?.routing_source ?? plan.reference_route?.source;
  const cachedRegistry = registrySources.filter((source) => source.cache_hit).length;
  const registryCount = registrySources.length;
  const messages = [...plan.issues.map((code) => issues[code] ?? code.replaceAll('_', ' ')),
    ...plan.provider_errors.map(({ code }) => typeof code === 'string'
      ? providerIssues[code] ?? `Provider response: ${code.replaceAll('_', ' ')}.` : 'A provider returned incomplete data.')];
  return <>
    <header className="trip-results-header">
      <p className="trip-label">
        {routing?.cache_hit ? 'Provider result · cached routing' : 'Provider result'}
      </p>
      <h2>{itinerary ? 'Journey itinerary' : plan.status === 'infeasible' ? 'Journey infeasible' : 'Insufficient journey data'}</h2>
      <p className="trip-endpoints">{start} <ArrowDownRight size={14} aria-hidden="true" /> {end}</p>
      {plan.itineraries.length > 1 && <label className="trip-field trip-alternatives">Itinerary
        <select value={alternative} onChange={(event) => setAlternative(Number(event.target.value))}>
          {plan.itineraries.map((option, index) => <option key={index} value={index}>
            {index === 0 ? 'Recommended' : `Alternative ${index}`} · {duration(option.driving_s + option.charging_s)}
          </option>)}
        </select>
      </label>}
    </header>
    <div>
      {itinerary && final ? <>
        <JourneyMetrics meters={itinerary.distance_m} driving={itinerary.driving_s} charging={itinerary.charging_s}
          stops={itinerary.stops.length} consumption={itinerary.driving_energy_kwh} cost={itinerary.estimated_charging_cost_usd}
          arrival={final.arrival_soc_percent} reserve={data.vehicle.reserve_soc_percent} />
        <BatteryProgress legs={itinerary.legs} reserve={data.vehicle.reserve_soc_percent} />
        <section className="trip-timeline" aria-label="Journey timeline">
          <h3>Journey timeline <span>{itinerary.stops.length} charging {itinerary.stops.length === 1 ? 'stop' : 'stops'}</span></h3>
          <ol>
            <li className="trip-waypoint"><span className="trip-step-icon trip-origin-icon" aria-hidden="true">A</span>
              <div><strong>{start}</strong><small>Depart at {soc(itinerary.legs[0]!.departure_soc_percent)}</small></div></li>
            {itinerary.legs.map((leg, index) => {
              const stop = itinerary.stops[index];
              const isSelected = stop?.station_id === selected;
              return <Fragment key={index}>
                <li className="trip-leg">
                  <span>{distance(leg.road.distance_m)} · {duration(leg.road.duration_s)} · {energy(leg.driving_energy_kwh)}</span>
                  <span>{soc(leg.departure_soc_percent)} → {soc(leg.arrival_soc_percent)}</span>
                </li>
                {stop && <li className="trip-waypoint trip-stop" data-selected={isSelected}>
                  <span className="trip-step-icon" aria-hidden="true">{index + 1}</span>
                  <div><button type="button" aria-pressed={isSelected} onClick={() => select(isSelected ? null : stop.station_id)}>
                    {stop.name ?? `Station ${stop.station_id}`}
                  </button>
                  <small><Zap size={12} aria-hidden="true" /> {duration(stop.estimate.duration_s)} · {energy(stop.estimate.battery_energy_added_kwh)}
                    {' · '}{stop.estimate.effective_power_kw == null ? 'Power unknown' : `${stop.estimate.effective_power_kw} kW`}</small>
                  <small>Charge {soc(stop.arrival_soc_percent)} → {soc(stop.departure_soc_percent)} · {price(stop.estimate.cost_usd)}</small>
                  {isSelected && <small>{stop.access_hours ?? 'Access hours unknown'} · {stop.registry_pricing ?? 'Registry price unknown'}</small>}</div>
                </li>}
              </Fragment>;
            })}
            <li className="trip-waypoint"><span className="trip-step-icon" aria-hidden="true"><Flag size={13} /></span>
              <div><strong>{end}</strong><small>Arrive at {soc(final.arrival_soc_percent)} · {soc(data.vehicle.reserve_soc_percent)} minimum reserve</small></div></li>
          </ol>
        </section>
      </> : <>
        <p className="trip-result-note">{plan.status === 'infeasible'
          ? 'The evaluated routes could not meet the battery reserve within the selected limits.'
          : 'The available road or station information was insufficient to recommend a journey.'}</p>
        {plan.direct_trip && <section className="trip-reference">
          <h3>Reference road route</h3>
          <p>{distance(plan.direct_trip.distance_m)} · {duration(plan.reference_route?.duration_s ?? null)}
            {' · '}{energy(plan.direct_trip.driving_energy_kwh)}</p>
          <p>Direct arrival {plan.direct_trip.no_stop_arrival_soc_percent == null
            ? 'beyond modeled battery range' : soc(plan.direct_trip.no_stop_arrival_soc_percent)}.
            {' '}{energy(plan.direct_trip.reserve_shortfall_kwh)} below reserve.</p>
        </section>}
      </>}
      {messages.length > 0 && <section className="trip-notices" aria-label="Planning notes">
        <h3><CircleAlert size={15} aria-hidden="true" /> Planning notes</h3>
        <ul>{[...new Set(messages)].map((message) => <li key={message}>{message}</li>)}</ul>
      </section>}
    </div>
    {candidates.length > 0 && <div className="trip-candidates">
      <label className="trip-field">Registry candidates ({candidates.length})
        <select value={station?.station_id ?? ''} onChange={(event) => select(event.target.value ? Number(event.target.value) : null)}>
          <option value="">Select a station</option>
          {candidates.map((candidate) => <option key={candidate.station_id} value={candidate.station_id}>
            {candidate.name ?? `Station ${candidate.station_id}`}
          </option>)}
        </select>
      </label>
      {station && !itinerary?.stops.some((stop) => stop.station_id === selected)
        && <StationDetails station={station} onClose={() => select(null)} />}
    </div>}
    <footer className="trip-provenance">
      {routing && <p>{itinerary?.routing_attribution ?? plan.reference_route?.attribution}
        {' · '}{new Date(routing.fetched_at).toISOString().slice(0, 16).replace('T', ' ')} UTC</p>}
      {registryCount > 0 && <p>AFDC/NLR registry listings · {cachedRegistry === registryCount ? 'cached'
        : cachedRegistry ? `${cachedRegistry} of ${registryCount} searches cached` : 'provider retrieved'}</p>}
      <p>Energy and charging times are modeled. Charger availability, access and wait times are unverified.</p>
    </footer>
  </>;
}
