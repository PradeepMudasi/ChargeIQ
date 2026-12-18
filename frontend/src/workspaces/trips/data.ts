import { ApiError, api } from '../../api/client';
import type { components } from '../../api/schema';

type Schemas = components['schemas'];
export type PlanRequest = Schemas['PlanRequest'];
export type Journey = Awaited<ReturnType<typeof planJourney>>;
export type Vehicle = Schemas['Vehicle'];
export type Itinerary = NonNullable<Journey['data']>['plan']['itineraries'][number];
export type Station = NonNullable<Journey['data']>['charging_candidates'][number];
export type Coordinates = [number, number];

export const connectors = {
  J1772COMBO: 'CCS1', TESLA: 'NACS', J1772: 'J1772', CHADEMO: 'CHAdeMO',
  J3271: 'MCS', NEMA1450: 'NEMA 14-50', NEMA515: 'NEMA 5-15', NEMA520: 'NEMA 5-20',
};

export const vehicleFields = {
  usable_capacity_kwh: { label: 'Usable battery (kWh)', min: 0.001, max: 10000 },
  consumption_wh_per_km: { label: 'Consumption (Wh/km)', min: 0.001, max: 100000 },
  starting_soc_percent: { label: 'Starting charge (%)', min: 0, max: 100 },
  reserve_soc_percent: { label: 'Minimum reserve (%)', min: 0, max: 100 },
  max_charging_kw: { label: 'Vehicle charge limit (kW)', min: 0.001, max: 10000 },
  preferred_limit_percent: { label: 'Charge ceiling (%)', min: 0, max: 100 },
  charging_efficiency: { label: 'Charging efficiency (%)', min: 0.1, max: 100 },
} as const;
export type VehicleField = keyof typeof vehicleFields;
export const numericVehicleFields = Object.keys(vehicleFields) as VehicleField[];
export type Preset = 'compact' | 'touring';
export const defaultVehicles: Record<Preset, Vehicle> = {
  compact: {
    usable_capacity_kwh: 50, consumption_wh_per_km: 170, starting_soc_percent: 80, reserve_soc_percent: 10,
    max_charging_kw: 100, preferred_limit_percent: 80, charging_efficiency: 0.9,
    compatible_connectors: ['J1772', 'J1772COMBO'],
  },
  touring: {
    usable_capacity_kwh: 78, consumption_wh_per_km: 210, starting_soc_percent: 90, reserve_soc_percent: 12,
    max_charging_kw: 180, preferred_limit_percent: 85, charging_efficiency: 0.92,
    compatible_connectors: ['TESLA'],
  },
};

export type Draft = {
  origin: string;
  destination: string;
  vehicle: Record<VehicleField, string>;
  plugs: string[];
  maxStops: string;
  corridor: string;
};
export type Errors = Partial<Record<Exclude<keyof Draft, 'vehicle'> | VehicleField, string>>;

export function editVehicle(vehicle: Vehicle): Draft['vehicle'] {
  const fields = {} as Draft['vehicle'];
  for (const key of numericVehicleFields) {
    fields[key] = String(key === 'charging_efficiency' ? vehicle[key] * 100 : vehicle[key]);
  }
  return fields;
}

const decimal = '[+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+)(?:e[+-]?\\d+)?';
const coordinatePair = new RegExp(`^(${decimal})\\s*,\\s*(${decimal})$`, 'i');

function parseLocation(text: string): PlanRequest['origin'] | undefined {
  const value = text.trim();
  if (!value || value.length > 240 || /[\x00-\x1f\x7f]/.test(value)) return;
  const match = coordinatePair.exec(value);
  if (match) {
    const longitude = Number(match[1]);
    const latitude = Number(match[2]);
    return Math.abs(longitude) <= 180 && Math.abs(latitude) <= 90 ? [longitude, latitude] : undefined;
  }
  // Reserve punctuation-only numeric inputs for coordinate entry.
  if (/^[\d\s.,+\-]+$/.test(value)) return;
  return value;
}

export function validate(draft: Draft): { errors: Errors; payload?: PlanRequest } {
  const errors: Errors = {};
  const origin = parseLocation(draft.origin);
  const destination = parseLocation(draft.destination);
  const locationError = 'Enter a place or valid longitude, latitude (±180°, ±90°).';
  if (!origin) errors.origin = locationError;
  if (!destination) errors.destination = locationError;
  const vehicle = validateVehicle(draft, errors);

  const maxStops = Number(draft.maxStops);
  if (!draft.maxStops.trim() || !Number.isInteger(maxStops) || maxStops < 0 || maxStops > 6) {
    errors.maxStops = 'Enter a whole number from 0 to 6.';
  }
  const corridor = Number(draft.corridor);
  if (!draft.corridor.trim() || !Number.isFinite(corridor) || corridor < 0 || corridor > 100) {
    errors.corridor = 'Enter a distance from 0 to 100 mi.';
  }
  return Object.keys(errors).length || !origin || !destination ? { errors } : {
    errors,
    payload: { origin, destination, vehicle, options: {
      corridor_miles: corridor, max_stops: maxStops,
      corridor_sections: 3, records_per_section: 30, max_candidates: 20,
      max_expansions: 2000, max_validations: 4, alternatives: 2, detour_seconds_per_km: 25,
    } },
  };
}

export function validateVehicle(draft: Pick<Draft, 'vehicle' | 'plugs'>, errors: Errors): Vehicle {
  const vehicle = { compatible_connectors: draft.plugs } as Vehicle;
  for (const key of numericVehicleFields) {
    const { min, max } = vehicleFields[key];
    const value = Number(draft.vehicle[key]);
    if (draft.vehicle[key].trim() === '' || !Number.isFinite(value) || value < min || value > max) {
      errors[key] = `Enter a value from ${min} to ${max}.`;
    }
    vehicle[key] = key === 'charging_efficiency' ? value / 100 : value;
  }
  if (!errors.reserve_soc_percent && !errors.starting_soc_percent
    && vehicle.reserve_soc_percent > vehicle.starting_soc_percent) {
    errors.reserve_soc_percent = 'Reserve must be at or below the starting charge.';
  }
  if (!errors.preferred_limit_percent && !errors.reserve_soc_percent
    && vehicle.preferred_limit_percent < vehicle.reserve_soc_percent) {
    errors.preferred_limit_percent = 'Charge ceiling must be at or above the reserve.';
  }
  if (!draft.plugs.length) errors.plugs = 'Select at least one compatible connector.';
  else if (draft.plugs.some((plug) => !Object.hasOwn(connectors, plug))) errors.plugs = 'Select supported connectors.';
  return vehicle;
}

export function transferredVehicle(state: unknown): Vehicle | undefined {
  if (!state || typeof state !== 'object' || !('vehicle' in state)) return;
  const value = state.vehicle as Partial<Vehicle> | null;
  if (!value || !Array.isArray(value.compatible_connectors)
    || !numericVehicleFields.every((key) => typeof value[key] === 'number' && Number.isFinite(value[key]))) return;
  const errors: Errors = {};
  const config = validateVehicle({ vehicle: editVehicle(value as Vehicle), plugs: value.compatible_connectors }, errors);
  if (!Object.keys(errors).length) return config;
}

export async function planJourney(body: PlanRequest, signal: AbortSignal) {
  const { data } = await api.POST('/drive/itineraries', { body, signal });
  if (!data?.data) throw new ApiError(0, { code: 'invalid_response', message: 'The API did not return a journey.' });
  return data;
}

export function planError(error: unknown) {
  const unavailable = 'Journey unavailable';
  if (!(error instanceof ApiError)) return { title: unavailable, message: 'The journey could not be loaded. Try again.' };
  switch (error.body.code) {
    case 'providers_disabled': return { title: 'Live planning disabled', message: 'Trip planning providers are disabled on this server. The offline example is available.' };
    case 'provider_unconfigured': return { title: 'Provider configuration missing', message: 'Trip planning providers are missing server configuration.' };
    case 'network_error': return { title: 'Connection failed', message: 'ChargeIQ could not reach the planning server. Check the connection and try again.' };
    case 'rate_limited': return { title: unavailable, message: 'A provider is rate limited. Try again later.' };
    case 'request_budget_exhausted': return { title: unavailable, message: 'This request reached its provider limit. Try a smaller search corridor or coordinates.' };
    case 'validation_error': return { title: 'Trip inputs rejected', message: 'The server rejected one or more trip inputs. Review the configuration.' };
    default: return { title: unavailable, message: error.status === 503 && error.body.code === 'invalid_response'
      ? 'Trip planning is temporarily unavailable (HTTP 503).' : error.message };
  }
}

const number = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 });
const dollars = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
export const distance = (meters: number) => `${number.format(meters / 1000)} km`;
export const energy = (kwh: number) => `${number.format(kwh)} kWh`;
export const soc = (percent: number) => `${number.format(percent)}%`;
export const price = (usd: number | null) => usd == null ? 'Unknown' : dollars.format(usd);

export function duration(seconds: number | null) {
  if (seconds == null) return 'Unknown';
  if (seconds > 0 && seconds < 60) return '< 1 min';
  const minutes = Math.round(seconds / 60);
  const hours = Math.floor(minutes / 60);
  return hours ? `${hours} h ${String(minutes % 60).padStart(2, '0')} min` : `${minutes} min`;
}
