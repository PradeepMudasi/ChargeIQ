import { api } from '../../api/client';
import { read, required, sameSnapshot } from '../intelligence/data';

const whole = { query: { limit: 500 } };
export async function benchmarkEvidence(signal: AbortSignal) {
  const summary = required((await api.GET('/engineering/benchmarks/summary', { params: whole, signal })).data);
  const trials = required((await api.GET('/engineering/benchmarks/trials', { params: whole, signal })).data);
  sameSnapshot(summary, trials);
  return { summary, trials };
}
export async function optimization(signal: AbortSignal) {
  return required((await api.GET('/engineering/spark/optimization', { signal })).data);
}
export async function qualityEvidence(signal: AbortSignal) {
  const quality = required((await api.GET('/engineering/data-quality', { params: whole, signal })).data);
  const overview = await read.overview(signal);
  const reconciliation = required((await api.GET('/engineering/reconciliation', { signal })).data);
  sameSnapshot(quality, overview);
  sameSnapshot(overview, reconciliation);
  return { quality, overview, reconciliation };
}
export async function modelEvidence(signal: AbortSignal) {
  const scores = await read.forecastMetrics(signal);
  const cutoff = await read.forecastCutoff(signal);
  sameSnapshot(scores, cutoff);
  return { scores, cutoff };
}
export async function readiness(signal: AbortSignal) {
  return required((await api.GET('/ready', { signal })).data);
}

const fixed = new Intl.NumberFormat('en-US', { minimumFractionDigits: 3, maximumFractionDigits: 3 });
export const three = (value?: number | null) => value == null ? '—' : fixed.format(value);
export const mb = (bytes: number) => (bytes / 1_000_000).toFixed(2) + ' MB';
export const titleCase = (name: string) => name.replaceAll('_', ' ');
