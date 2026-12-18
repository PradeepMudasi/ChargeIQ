import { numberLabel } from '../data';
import type { Schema } from '../data';
import { pct, type Study } from './data';

type NumericKey<T> = { [K in keyof T]: T[K] extends number ? K : never }[keyof T];
export type NumericField<K> = readonly [key: K, label: string, min: number, max: number, step?: number];

export const capacityFields = [
  ['existing_ports', 'Assumed existing ports', 0, 100000, 1],
  ['open_hours_per_day', 'Operating hours / day', 0.01, 24],
  ['delivered_power_kw_per_port', 'Effective delivered power (kW / port)', 0.001, 10000],
  ['utilization_target', 'Target utilization (%)', 0.1, 100],
  ['grid_to_vehicle_efficiency', 'Charging efficiency (%)', 0.1, 100],
] as const satisfies NumericField<keyof Schema['Capacity']>[];

export const economicFields = [
  ['installation_per_added_port', 'Installation cost / added port', 0, 1e15],
  ['fixed_installation', 'Fixed installation cost', 0, 1e15],
  ['electricity_per_grid_kwh', 'Electricity tariff / grid kWh', 0, 1e15],
  ['tariff_per_delivered_kwh', 'Charging tariff / delivered kWh', 0, 1e15],
  ['annual_maintenance_per_port', 'Annual maintenance / port', 0, 1e15],
  ['annual_fixed_maintenance', 'Annual fixed operating expenses', 0, 1e15],
] as const satisfies NumericField<NumericKey<Schema['Economics']>>[];

export const emissionFields = [
  ['grid_kg_co2e_per_input_kwh', 'Grid intensity (kg CO₂e / grid kWh)', 0, 1e15],
  ['displaced_kg_co2e_per_delivered_kwh', 'Displaced intensity (kg CO₂e / delivered kWh)', 0, 1e15],
  ['displacement_fraction', 'Displacement fraction (%)', 0, 100],
] as const satisfies NumericField<keyof Schema['Emissions']>[];

export const scenarioFields = [
  ['demand_multiplier', 'Demand multiplier', 0, 100],
  ['duration_multiplier', 'Connection duration multiplier', 0, 100],
  ['energy_multiplier', 'Energy per session multiplier', 0, 100],
  ['added_ports', 'Added ports', 0, 100000, 1],
] as const satisfies NumericField<NumericKey<Schema['Scenario']>>[];

export const stressFields = [['demand', 'Demand'], ['duration', 'Duration'], ['energy', 'Energy']] as const;

export function scaled(key: string) {
  return key === 'utilization_target' || key === 'grid_to_vehicle_efficiency' || key === 'displacement_fraction';
}

export function NumberInput({ field, value, onChange }: {
  field: NumericField<string>; value: number; onChange: (value: number) => void;
}) {
  const [key, label, min, max, step] = field;
  const factor = scaled(key) ? 100 : 1;
  return <label>{label}<input type="number" min={min} max={max} step={step ?? 'any'} required
    value={Number.isFinite(value) ? Number((value * factor).toPrecision(15)) : ''}
    onChange={event => onChange(event.target.valueAsNumber / factor)} /></label>;
}

export function ConfigurationReview({ study }: { study: Study }) {
  return <>
    <dl className="iq-evidence-values">
      {capacityFields.map(([key, label]) => <div key={key}><dt>{label.replace(' (%)', '')}</dt>
        <dd>{scaled(key) ? pct(study.capacity[key]) : numberLabel(study.capacity[key])}</dd></div>)}
    </dl>
    <details className="iq-details">
      <summary>Economics, emissions and stress inputs</summary>
      {study.economics ? <dl className="iq-evidence-values">
        <div><dt>Hypothetical currency</dt><dd>{study.economics.currency}</dd></div>
        {economicFields.map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{numberLabel(study.economics?.[key])}</dd></div>)}
      </dl> : <p>Economics excluded.</p>}
      {study.emissions ? <dl className="iq-evidence-values">
        {emissionFields.map(([key, label]) => <div key={key}><dt>{label.replace(' (%)', '')}</dt>
          <dd>{scaled(key) ? pct(study.emissions?.[key] ?? null) : numberLabel(study.emissions?.[key])}</dd></div>)}
      </dl> : <p>Emissions excluded.</p>}
      {study.stress ? <dl className="iq-evidence-values">
        {stressFields.map(([key, label]) => <div key={key}><dt>{label} stress multiplier</dt>
          <dd>{study.stress?.[key].map(value => numberLabel(value)).join(' – ')}</dd></div>)}
      </dl> : <p>Stress sensitivity excluded.</p>}
    </details>
  </>;
}
