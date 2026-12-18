import { useQuery } from '@tanstack/react-query';
import { ArrowRight, ChevronDown, RotateCcw } from 'lucide-react';
import { useState, type FormEvent, type ReactNode } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { api } from '../../api/client';
import type { components } from '../../api/schema';
import { connectors, defaultVehicles, distance, duration, editVehicle, energy, numericVehicleFields,
  price, soc, transferredVehicle, validateVehicle, vehicleFields,
  type Draft, type Errors, type Preset, type Vehicle, type VehicleField } from '../trips/data';
import './vehicle-calculator.css';

type VehicleRequest = components['schemas']['VehicleRequest'];
type CalculatorDraft = Pick<Draft, 'vehicle' | 'plugs'> & { distanceKm: string; stationKw: string; rate: string };
type FieldErrors = Errors & Partial<Record<'distanceKm' | 'stationKw' | 'rate', string>>;
const defaultVehicle = { ...defaultVehicles.compact, preferred_limit_percent: 90 };
const coreFields = numericVehicleFields.slice(0, 4);
const advancedFields = (['max_charging_kw', 'charging_efficiency'] as const);
const label = (field: VehicleField) => field === 'preferred_limit_percent' ? 'Target charge (%)' : vehicleFields[field].label;

function initialDraft(vehicle: Vehicle): CalculatorDraft {
  return { vehicle: editVehicle(vehicle), plugs: vehicle.compatible_connectors, distanceKm: '125', stationKw: '100', rate: '' };
}

function check(draft: CalculatorDraft) {
  const errors: FieldErrors = {};
  const vehicle = validateVehicle(draft, errors);
  function read(field: 'distanceKm' | 'stationKw' | 'rate', min: number, max: number, optional = false) {
    const text = draft[field].trim();
    if (!text && optional) return undefined;
    const value = Number(text);
    if (!text || !Number.isFinite(value) || value < min || value > max) errors[field] = `Enter a value from ${min} to ${max}.`;
    return value;
  }
  const kilometers = read('distanceKm', 0, 1_000_000);
  const station = read('stationKw', 0.001, 10_000, true);
  const rate = read('rate', 0, 1_000_000, true);
  const body: VehicleRequest = { vehicle, distance_m: kilometers! * 1000,
    target_soc_percent: vehicle.preferred_limit_percent, station_kw: station, rate_usd_per_kwh: rate };
  return { errors, vehicle, body };
}

function Stat({ name, children }: { name: string; children: ReactNode }) {
  return <div><dt>{name}</dt><dd>{children}</dd></div>;
}

export default function VehicleCalculator() {
  const incoming = transferredVehicle(useLocation().state);
  const [draft, setDraft] = useState(() => initialDraft(incoming ?? defaultVehicle));
  const [submitted, setSubmitted] = useState<VehicleRequest>(() => check(draft).body);
  const [profile, setProfile] = useState<Preset | 'custom'>(incoming ? 'custom' : 'compact');
  const [errors, setErrors] = useState<FieldErrors>({});
  const [advanced, setAdvanced] = useState(false);
  const { data: presets } = useQuery({
    queryKey: ['drive', 'vehicles'], retry: false, staleTime: Infinity,
    queryFn: async ({ signal }) => (await api.GET('/drive/vehicles', { signal })).data,
  });
  const activeDraft = profile === 'custom' || !presets?.[profile] ? draft : {
    ...draft,
    vehicle: { ...editVehicle(presets[profile]), preferred_limit_percent: draft.vehicle.preferred_limit_percent },
    plugs: presets[profile].compatible_connectors,
  };
  const current = check(activeDraft);
  const valid = !Object.keys(current.errors).length;
  const edited = !valid || JSON.stringify(current.body) !== JSON.stringify(submitted);
  const result = useQuery({
    queryKey: ['drive', 'vehicle-calculations', submitted], retry: false, staleTime: Infinity,
    queryFn: async ({ signal }) => {
      const { data } = await api.POST('/drive/vehicle-calculations', { body: submitted, signal });
      if (!data?.trip || !data.charging) throw new Error('The API returned an incomplete estimate.');
      return { ...data, trip: data.trip, charging: data.charging };
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    setErrors(current.errors);
    if (!valid) {
      if (advancedFields.some((field) => current.errors[field]) || current.errors.stationKw || current.errors.plugs) setAdvanced(true);
      return;
    }
    if (edited) setSubmitted(current.body);
    else if (result.isError) void result.refetch();
  }

  function selectProfile(next: typeof profile) {
    setProfile(next);
    if (next === 'custom') { setDraft(activeDraft); return; }
    const vehicle = presets?.[next] ?? defaultVehicles[next];
    setDraft({ ...draft, vehicle: editVehicle(vehicle), plugs: vehicle.compatible_connectors });
  }

  function reset() {
    const next = initialDraft({ ...(presets?.compact ?? defaultVehicle), preferred_limit_percent: 90 });
    setDraft(next);
    setProfile('compact');
    setAdvanced(false);
    setErrors({});
    setSubmitted(check(next).body);
  }

  function numberField(key: keyof FieldErrors, title: string, value: string,
    update: (value: string) => void, options: { optional?: boolean; placeholder?: string } = {}) {
    return <label className="calc-field" key={key}><span>{title}</span>
      <input type="number" step="any" required={!options.optional} value={value} placeholder={options.placeholder}
        aria-label={title} aria-invalid={Boolean(errors[key])} aria-describedby={errors[key] ? `calc-error-${key}` : undefined}
        onChange={(event) => update(event.target.value)} />
      {errors[key] && <small id={`calc-error-${key}`}>{errors[key]}</small>}
    </label>;
  }

  function vehicleField(field: VehicleField) {
    return numberField(field, label(field), activeDraft.vehicle[field], (value) => {
      setProfile('custom');
      setDraft({ ...activeDraft, vehicle: { ...activeDraft.vehicle, [field]: value } });
    });
  }

  const values = result.data;
  const arrival = values?.trip.no_stop_arrival_soc_percent;
  const paint = arrival == null ? 0 : Math.max(0, Math.min(100, arrival));
  const showArrival = values && arrival != null;
  return <main id="main" className="calc-workspace" tabIndex={-1}>
    <header className="calc-heading">
      <div><p className="calc-label">ChargeIQ / Drive</p><h1>Vehicle calculator</h1></div>
      <p>Estimate how far a charge can take you and what it would take to recharge.</p>
    </header>
    <div className="calc-layout">
      <form className="calc-inputs" onSubmit={submit} noValidate>
        <header><h2>Set your assumptions</h2><button type="button" className="calc-reset" onClick={reset}><RotateCcw size={16} aria-hidden="true" /> Reset</button></header>
        {incoming && <p className="calc-support" role="status">Vehicle settings imported from Trip Planner.</p>}
        <label className="calc-field"><span>Vehicle profile</span>
          <select value={profile} onChange={(event) => selectProfile(event.target.value as typeof profile)}>
            <option value="compact">Compact EV</option><option value="touring">Touring EV</option>
            <option value="custom">Custom vehicle</option>
          </select>
        </label>
        <div className="calc-grid">
          {coreFields.map(vehicleField)}
          {numberField('distanceKm', 'Journey distance (km)', draft.distanceKm, (distanceKm) => setDraft({ ...draft, distanceKm }))}
          {vehicleField('preferred_limit_percent')}
          {numberField('rate', 'Electricity price (USD/kWh)', draft.rate, (rate) => setDraft({ ...draft, rate }), { optional: true, placeholder: 'Optional' })}
        </div>
        <details className="calc-advanced" open={advanced} onToggle={(event) => setAdvanced(event.currentTarget.open)}>
          <summary>Advanced charging settings <ChevronDown size={17} aria-hidden="true" /></summary>
          <div className="calc-grid">
            {advancedFields.map(vehicleField)}
            {numberField('stationKw', 'Assumed charger power (kW)', draft.stationKw, (stationKw) => setDraft({ ...draft, stationKw }),
              { optional: true, placeholder: 'Unknown' })}
          </div>
          <fieldset className="calc-connectors">
            <legend>Compatible connectors</legend>
            {Object.entries(connectors).map(([code, title]) =>
              <label key={code}><input type="checkbox" checked={activeDraft.plugs.includes(code)} onChange={(event) => {
                setProfile('custom');
                setDraft({ ...activeDraft, plugs: event.target.checked
                  ? [...activeDraft.plugs, code] : activeDraft.plugs.filter((plug) => plug !== code) });
              }} /> {title}</label>)}
            {errors.plugs && <small>{errors.plugs}</small>}
          </fieldset>
          <p className="calc-support">Charging uses the lower of vehicle and charger power. Leaving charger power blank makes charging time unavailable.</p>
        </details>
        {Object.keys(errors).length > 0 && <p role="alert" className="calc-error">Review the highlighted assumptions.</p>}
        <footer>
          <button className="calc-submit" type="submit">Calculate estimates <ArrowRight size={16} aria-hidden="true" /></button>
          {valid && <Link to="/drive/trips" state={{ vehicle: current.vehicle }}>Use vehicle in Trip Planner</Link>}
        </footer>
      </form>
      <section aria-labelledby="calc-result-title" aria-busy={result.isPending} className="calc-result">
        <p className="calc-label">Modeled estimates</p>
        <h2 id="calc-result-title">Range and recharge</h2>
        {edited && <p className="calc-status" role="status">Inputs changed. Calculate to update the estimates.</p>}
        {result.isPending && <p role="status">Calculating with the local API…</p>}
        {result.isError && <p role="alert">{result.error.message}</p>}
        {values && <>
          <div className="calc-range" key={values.trip.starting_range_km}>
            <p>Range above reserve</p><strong>{distance(values.trip.starting_range_km * 1000)}</strong>
            <span>{values.starting_usable_range_km == null ? 'Usable range unavailable'
              : `${distance(values.starting_usable_range_km * 1000)} to empty from starting charge`}</span>
          </div>
          <h3>Journey · {distance(values.trip.distance_m)}</h3>
          <p className={values.trip.no_stop_feasible ? 'calc-journey-status' : 'calc-journey-status calc-warning'}>
            {values.trip.no_stop_feasible ? 'Meets the minimum reserve' : 'Charging needed to arrive with reserve'}
          </p>
          {showArrival && <div className="calc-gauge" aria-label={`Estimated arrival charge ${soc(arrival)}`} role="img">
            <span className="calc-gauge-fill" style={{ width: `${paint}%` }} />
            {typeof submitted.vehicle !== 'string' && <span className="calc-gauge-reserve" aria-hidden="true"
              style={{ left: `${submitted.vehicle.reserve_soc_percent}%` }} />}
          </div>}
          <dl className="calc-stats">
            <Stat name="Journey energy">{energy(values.trip.driving_energy_kwh)}</Stat>
            <Stat name="Estimated arrival charge">{arrival == null ? 'Depleted before arrival' : soc(arrival)}</Stat>
            <Stat name="Additional energy to meet reserve">{energy(values.trip.reserve_shortfall_kwh)}</Stat>
          </dl>
          <h3>Recharge from starting charge to {soc(submitted.target_soc_percent!)}</h3>
          {values.charging.battery_energy_added_kwh === 0 && <p className="calc-support">Starting charge already meets this target.</p>}
          <dl className="calc-stats">
            <Stat name="Energy added to battery">{energy(values.charging.battery_energy_added_kwh)}</Stat>
            <Stat name="Electricity drawn">{energy(values.charging.electricity_delivered_kwh)}</Stat>
            <Stat name="Estimated charge time">{duration(values.charging.duration_s)}</Stat>
            <Stat name="Estimated cost (USD)">{price(values.charging.cost_usd)}</Stat>
          </dl>
          <p className="calc-support">Estimates assume constant consumption and charging power. Weather, speed, battery condition and charging taper affect actual performance.</p>
        </>}
      </section>
    </div>
  </main>;
}
