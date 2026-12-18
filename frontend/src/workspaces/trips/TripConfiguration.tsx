import { ArrowLeftRight, ArrowRight, ChevronDown, Navigation, SlidersHorizontal } from 'lucide-react';
import { LocationInput } from '../locations/LocationInput';
import { Link } from 'react-router-dom';
import { exampleJourneys } from '../locations/cities';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { connectors, numericVehicleFields, validateVehicle, vehicleFields, type Draft, type Errors, type Preset } from './data';

export function TripConfiguration({ draft, setDraft, profile, chooseProfile, markCustom, errors,
  pending, onSubmit, onCancel, onDemo, demo, collapsed, setCollapsed }: {
  draft: Draft;
  setDraft: (draft: Draft) => void;
  profile: Preset | 'custom';
  chooseProfile: (profile: Preset | 'custom') => void;
  markCustom: () => void;
  errors: Errors;
  pending: boolean;
  onSubmit: (event: FormEvent) => void;
  onCancel: () => void;
  onDemo: () => void;
  demo: boolean;
  collapsed: boolean;
  setCollapsed: (collapsed: boolean) => void;
}) {
  const vehicleErrors: Errors = {};
  const calculatorVehicle = validateVehicle(draft, vehicleErrors);
  const [advanced, setAdvanced] = useState(false);
  const errorSummary = useRef<HTMLParagraphElement>(null);
  const advancedError = Boolean(errors.maxStops || errors.corridor || errors.plugs
    || numericVehicleFields.slice(4).some((key) => errors[key]));

  useEffect(() => {
    if (Object.keys(errors).length) errorSummary.current?.focus();
  }, [errors]);
  useEffect(() => {
    if (advancedError) setAdvanced(true);
  }, [advancedError, errors]);

  function errorText(field: keyof Errors) {
    return errors[field] && <small className="trip-field-error" id={`trip-error-${field}`}>{errors[field]}</small>;
  }

  function inputProps(field: keyof Errors) {
    return { 'aria-invalid': errors[field] ? true : undefined,
      'aria-describedby': errors[field] ? `trip-error-${field}` : undefined };
  }

  function vehicleField(key: typeof numericVehicleFields[number]) {
    const { label, min, max } = vehicleFields[key];
    return <label className="trip-field" key={key}>
      {label}
      <input type="number" aria-label={label} min={min} max={max} step="any" value={draft.vehicle[key]} {...inputProps(key)}
        onChange={(event) => {
          markCustom();
          setDraft({ ...draft, vehicle: { ...draft.vehicle, [key]: event.target.value } });
        }} />
      {errorText(key)}
    </label>;
  }

  return <section className="trip-config" aria-label="Journey configuration">
    <header className="trip-config-header">
      <div><p className="trip-label">ChargeIQ / Drive</p><h1>Trip planner</h1></div>
      <div className="trip-header-actions">
        {!demo && <button type="button" className="trip-demo-action" onClick={onDemo}>Open offline demo <ArrowRight size={15} aria-hidden="true" /></button>}
        <button type="button" className="trip-collapse" aria-controls="trip-config-content"
          aria-expanded={!collapsed} aria-label={collapsed ? 'Expand journey configuration' : 'Collapse journey configuration'}
          onClick={() => setCollapsed(!collapsed)}>
          <span>{demo ? 'Plan a live trip' : collapsed ? 'Edit trip' : 'Close setup'}</span><ChevronDown size={16} aria-hidden="true" />
        </button>
      </div>
    </header>
    <div className="trip-config-fold" data-collapsed={collapsed}>
      <div id="trip-config-content" className="trip-config-fold-content" inert={collapsed} aria-hidden={collapsed}>
        <form onSubmit={onSubmit} noValidate>
          <div className="trip-config-fields">
            <p className="trip-location-hint">Offline U.S. city suggestions. You can also enter a street address or longitude, latitude.</p>
            <div className="trip-locations">
              {(['origin', 'destination'] as const).map((key) => (
                <div className="trip-field" key={key}>
                  <label htmlFor={`trip-${key}`}>{key === 'origin' ? 'Origin' : 'Destination'}</label>
                  <LocationInput id={`trip-${key}`} value={draft[key]} placeholder="City, address or coordinates"
                    required {...inputProps(key)} label={key === 'origin' ? 'Origin' : 'Destination'}
                    onChange={(value) => setDraft({ ...draft, [key]: value })} />
                  {errorText(key)}
                </div>
              ))}
              <button type="button" className="trip-swap" aria-label="Swap origin and destination"
                onClick={() => setDraft({ ...draft, origin: draft.destination, destination: draft.origin })}>
                <ArrowLeftRight size={17} aria-hidden="true" />
              </button>
            </div>
            <label className="trip-field trip-profile">Vehicle profile
              <select value={profile} onChange={(event) => chooseProfile(event.target.value as Preset | 'custom')}>
                <option value="compact">Compact EV</option><option value="touring">Touring EV</option>
                <option value="custom">Custom vehicle</option>
              </select>
            </label>
            <div className="trip-fields-grid">{numericVehicleFields.slice(0, 4).map(vehicleField)}</div>
            <div className="trip-example-journeys" role="group" aria-label="Suggested journeys">
              {exampleJourneys.map(([origin, destination]) => <button type="button" key={origin}
                onClick={() => setDraft({ ...draft, origin, destination })}>
                {origin.split(',')[0]} → {destination.split(',')[0]}
              </button>)}
            </div>
            <details className="trip-assumptions" open={advanced} onToggle={(event) => setAdvanced(event.currentTarget.open)}>
              <summary><SlidersHorizontal size={15} aria-hidden="true" /> Charging and search options
                <ChevronDown size={15} aria-hidden="true" /></summary>
              <div className="trip-assumptions-content">
                <div className="trip-fields-grid">{numericVehicleFields.slice(4).map(vehicleField)}</div>
                <fieldset aria-describedby={errors.plugs ? 'trip-error-plugs' : undefined}>
                  <legend>Compatible connectors</legend>
                  <div className="trip-connectors">{Object.entries(connectors).map(([code, label]) => (
                    <label key={code}>
                      <input type="checkbox" checked={draft.plugs.includes(code)} onChange={(event) => {
                        markCustom();
                        setDraft({ ...draft, plugs: event.target.checked
                          ? [...draft.plugs, code] : draft.plugs.filter((plug) => plug !== code) });
                      }} />
                      {label}
                    </label>
                  ))}</div>
                  {errorText('plugs')}
                </fieldset>
                <div className="trip-fields-grid">
                  <label className="trip-field">Maximum stops
                    <input type="number" aria-label="Maximum stops" min={0} max={6} value={draft.maxStops} {...inputProps('maxStops')}
                      onChange={(event) => setDraft({ ...draft, maxStops: event.target.value })} />{errorText('maxStops')}
                  </label>
                  <label className="trip-field">Corridor radius (mi)
                    <input type="number" aria-label="Corridor radius (mi)" min={0} max={100} step="any" value={draft.corridor} {...inputProps('corridor')}
                      onChange={(event) => setDraft({ ...draft, corridor: event.target.value })} />{errorText('corridor')}
                  </label>
                </div>
                <p>Cost uses a published free or USD/kWh registry rate. The planner has no custom tariff input.</p>
              </div>
            </details>
          </div>
          <footer className="trip-config-actions">
            {Object.keys(errors).length > 0 && <p ref={errorSummary} role="alert" tabIndex={-1} className="trip-field-error">
              Review the highlighted trip inputs.
            </p>}
            <button type="submit" className="trip-submit" disabled={pending}>
              <Navigation size={16} aria-hidden="true" />{pending ? 'Planning journey…' : 'Plan journey'}<ArrowRight size={17} aria-hidden="true" />
            </button>
            <div className="trip-secondary-actions">
              {!Object.keys(vehicleErrors).length && <Link to="/drive/vehicle-calculator" state={{ vehicle: calculatorVehicle }}>
                Open in vehicle calculator
              </Link>}
              {pending && <button type="button" onClick={onCancel}>Cancel request</button>}
            </div>
          </footer>
        </form>
      </div>
    </div>
  </section>;
}
