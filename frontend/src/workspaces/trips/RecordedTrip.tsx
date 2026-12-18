import { ArrowDownRight, ArrowUpRight, Zap } from 'lucide-react';
import { BatteryProgress, JourneyMetrics } from './JourneyResults';
import { defaultVehicles, distance, duration, energy, soc } from './data';

// Sanitized Phase 10C.2 evidence. The ledger retains ordered segment metrics
// but no waypoint LineString or location for the recommended station.
const origin = 'San Francisco';
const destination = 'San Jose';
const recordedVehicle = { ...defaultVehicles.compact, starting_soc_percent: 32 };
const stop = {
  id: 236309, incoming: 31.458074, outgoing: 35.834152, seconds: 141.163806451613, kwh: 2.188039,
};
const legs = [
  { road: { distance_m: 1593.9, duration_s: 228.3 },
    departure_soc_percent: recordedVehicle.starting_soc_percent, arrival_soc_percent: stop.incoming, driving_energy_kwh: 0.270963 },
  { road: { distance_m: 75982.8, duration_s: 3224.1 },
    departure_soc_percent: stop.outgoing, arrival_soc_percent: 10, driving_energy_kwh: 12.917076 },
];
const drivingSeconds = 3452.4;
const meters = 77576.7;
const arrival = legs.at(-1)!.arrival_soc_percent;
const reserve = recordedVehicle.reserve_soc_percent;

export function RecordedDiagram({ onInputs }: { onInputs: () => void }) {
  return <section className="trip-diagram" aria-label="Recorded itinerary diagram">
    <div className="trip-diagram-heading">
      <span className="trip-label">Route schematic</span>
      <span>Sequence only · not to scale</span>
    </div>
    <div className="trip-diagram-route">
      <div className="trip-diagram-endpoint">
        <span className="trip-diagram-node" aria-hidden="true">A</span>
        <div><span className="trip-label">Departure</span><h2>{origin}</h2></div>
        <strong>{soc(recordedVehicle.starting_soc_percent)}</strong>
      </div>
      <div className="trip-diagram-leg"><span>{distance(legs[0]!.road.distance_m)}</span> · {duration(legs[0]!.road.duration_s)} driving</div>
      <div className="trip-diagram-endpoint">
        <span className="trip-diagram-node trip-diagram-charge" aria-hidden="true"><Zap size={18} /></span>
        <div><span className="trip-label">Charge stop</span><h3>AFDC {stop.id}</h3></div>
        <strong>{soc(stop.incoming)} → {soc(stop.outgoing)}</strong>
      </div>
      <div className="trip-diagram-leg"><span>{distance(legs[1]!.road.distance_m)}</span> · {duration(legs[1]!.road.duration_s)} driving</div>
      <div className="trip-diagram-endpoint">
        <span className="trip-diagram-node" aria-hidden="true">B</span>
        <div><span className="trip-label">Arrival</span><h2>{destination}</h2></div>
        <strong>{soc(arrival)}</strong>
      </div>
    </div>
    <footer className="trip-diagram-footer">
      <p>Road geometry was not retained. This diagram shows the recorded order and routed leg distances.</p>
      <button type="button" onClick={onInputs} aria-controls="recorded-assumptions">
        Vehicle assumptions <ArrowDownRight size={15} aria-hidden="true" />
      </button>
    </footer>
  </section>;
}

export function RecordedJourney() {
  return <>
    <header className="trip-results-header">
      <p className="trip-label trip-demo-label">Recorded offline example</p>
      <h2>{origin}<br /><ArrowDownRight size={23} aria-hidden="true" /> {destination}</h2>
      <p className="trip-result-note">Phase 10C.2 provider verification · 17 December 2026</p>
    </header>
    <JourneyMetrics meters={meters} driving={drivingSeconds} charging={stop.seconds} stops={1}
      consumption={legs.reduce((total, leg) => total + leg.driving_energy_kwh, 0)}
      cost={null} arrival={arrival} reserve={reserve} />
    <BatteryProgress legs={legs} reserve={reserve} />
    <section className="trip-recorded-stop" aria-label="Recorded charging stop">
      <span className="trip-step-icon" aria-hidden="true">1</span>
      <div><h3>Charge stop · AFDC {stop.id}</h3>
        <p>{energy(stop.kwh)} added · {soc(stop.incoming)} → {soc(stop.outgoing)}</p></div>
      <strong>{duration(stop.seconds)}</strong>
    </section>
    <details className="trip-recorded-inputs" id="recorded-assumptions">
      <summary>Recorded inputs <ArrowUpRight size={15} aria-hidden="true" /></summary>
      <dl>
        <div><dt>Origin</dt><dd>{origin} (−122.431272, 37.778008)</dd></div>
        <div><dt>Destination</dt><dd>{destination} (−121.883844, 37.354559)</dd></div>
        <div><dt>Vehicle</dt><dd>Compact EV · {energy(recordedVehicle.usable_capacity_kwh)} · {recordedVehicle.consumption_wh_per_km} Wh/km</dd></div>
        <div><dt>Start / reserve</dt><dd>{soc(recordedVehicle.starting_soc_percent)} / {soc(reserve)}</dd></div>
        <div><dt>Equipment</dt><dd>CCS1 and J1772 · {recordedVehicle.max_charging_kw} kW vehicle limit</dd></div>
        <div><dt>Charging</dt><dd>{soc(recordedVehicle.preferred_limit_percent)} ceiling · {soc(recordedVehicle.charging_efficiency * 100)} efficiency</dd></div>
        <div><dt>Search</dt><dd>1 stop maximum · 2 mi corridor</dd></div>
      </dl>
    </details>
    <footer className="trip-provenance">
      <p>Saved ORS directions and AFDC/NLR registry evidence. Charging prices, access and availability may have changed.</p>
    </footer>
  </>;
}
