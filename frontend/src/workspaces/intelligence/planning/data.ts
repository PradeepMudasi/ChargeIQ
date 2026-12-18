import { useEffect, useRef, useState } from 'react';
import { api } from '../../../api/client';
import { numberLabel, required, sameSnapshot, type Schema } from '../data';
import studyJson from '../../../../../decision_support/example_study.json?raw';

export type Study = Schema['StudyRequest'];
export type Ranking = Schema['RankingRequest'];
export type Candidate = Schema['CandidateRow'];
export type RankingResponse = Schema['RankingResponse'];
export type Simulation = Awaited<ReturnType<typeof simulate>>;
export type Site = Schema['SitesRow'];
export type ReportFormat = 'pdf' | 'csv';

export function referenceStudy(): Study {
  const example = JSON.parse(studyJson) as Study;
  return { ...example, scenarios: example.scenarios.map(scenario => ({ ...scenario, added_ports: scenario.added_ports ?? 0 })) };
}

export const dimensions = {
  demand: 'Historical demand',
  occupancy: 'Connection occupancy',
  distance: 'Distance to archived sites',
  infrastructure_scarcity: 'Infrastructure scarcity',
  positive_trend: 'Matched-device growth',
  coverage: 'Evidence coverage',
} as const;

export const dimensionKeys = Object.keys(dimensions) as (keyof typeof dimensions)[];

export const numeric = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? value : null;
export const measurement = (value: unknown) => typeof value === 'string' && value.trim() ? numeric(Number(value)) : numeric(value);
export const object = (value: unknown): Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {};
export const words = (value: string) => value.replaceAll('_', ' ');
export const pct = (value: number | null) => value === null ? '—' : numberLabel(value * 100) + '%';
export const money = (value: number | null, currency?: string) => value === null ? '—' : (currency ? currency + ' ' : '') + numberLabel(value);
export const scoreLabel = (value: number | null) => value === null ? '—' : value.toFixed(4);

export function weightCases(result: RankingResponse) {
  const cases = result.assessment.weight_cases;
  if (!Array.isArray(cases)) return [];
  return cases.flatMap(value => {
    const item = object(value);
    return typeof item.name === 'string' ? [{ name: item.name, weights: object(item.weights) }] : [];
  });
}

export function assessmentSettings(result: RankingResponse): Ranking {
  const base = weightCases(result).find(item => item.name === 'base')?.weights;
  const reference = referenceStudy().ranking!;
  const supplied = object(result.assessment.evidence_policy);
  const evidence = reference.evidence!;
  return {
    weights: base ? {
      demand: numeric(base.demand) ?? 0, occupancy: numeric(base.occupancy) ?? 0,
      distance: numeric(base.distance) ?? 0, infrastructure_scarcity: numeric(base.infrastructure_scarcity) ?? 0,
      positive_trend: numeric(base.positive_trend) ?? 0, coverage: numeric(base.coverage) ?? 0,
    } : null,
    evidence: {
      min_device_days: numeric(supplied.min_device_days) ?? evidence.min_device_days,
      min_sessions: numeric(supplied.min_sessions) ?? evidence.min_sessions,
      min_nearby_sites: numeric(supplied.min_nearby_sites) ?? evidence.min_nearby_sites,
      require_matched_trend: typeof supplied.require_matched_trend === 'boolean' ? supplied.require_matched_trend : evidence.require_matched_trend,
    },
    perturbation: numeric(result.assessment.weight_perturbation) ?? reference.perturbation,
    top_k: numeric(result.assessment.top_k) ?? reference.top_k,
  };
}

export async function readRankings(signal: AbortSignal, body?: Ranking): Promise<RankingResponse> {
  const readPage = async (offset: number) => {
    const params = { query: { offset, limit: 500 } };
    const reply = body
      ? await api.POST('/intelligence/infrastructure/rankings', { body, params, signal })
      : await api.GET('/intelligence/infrastructure/rankings', { params, signal });
    return required(reply.data);
  };
  const first = await readPage(0);
  const rows = [...first.page.rows];
  let previous = first.page.offset;
  let offset = first.page.next_offset;
  while (offset !== null) {
    if (offset <= previous) throw new Error('The candidate archive returned an invalid page offset.');
    const next = await readPage(offset);
    sameSnapshot(first.page, next.page);
    rows.push(...next.page.rows);
    previous = offset;
    offset = next.page.next_offset;
  }
  return { ...first, page: { ...first.page, rows, next_offset: null } };
}

export async function readBaselines(signal: AbortSignal) {
  return required((await api.GET('/intelligence/infrastructure/baselines', { signal })).data);
}

export async function simulate(body: Study, signal: AbortSignal) {
  return required((await api.POST('/intelligence/infrastructure/simulations', { body, signal })).data);
}

export async function downloadReport(body: Study, format: ReportFormat, signal: AbortSignal) {
  const { data, response } = await api.POST('/intelligence/infrastructure/reports/{report_format}', {
    body, params: { path: { report_format: format } }, parseAs: 'blob', signal,
  });
  const file = required(data);
  const expected = format === 'pdf' ? 'application/pdf' : 'text/csv';
  if (file.type.split(';')[0] !== expected || !file.size) throw new Error('The server returned an unexpected report file.');
  const disposition = response.headers.get('content-disposition');
  const filename = /filename="?([a-zA-Z0-9_.-]+)"?/i.exec(disposition ?? '')?.[1];
  const name = filename?.endsWith('.' + format) ? filename : 'chargeiq-infrastructure.' + format;
  const url = URL.createObjectURL(file);
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  return name;
}

export function useSubmission() {
  const active = useRef<AbortController | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  useEffect(() => () => { active.current?.abort(); active.current = null; }, []);

  async function submit<T>(job: (signal: AbortSignal) => Promise<T>, accept: (result: T) => void) {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setError(null);
    setPending(true);
    try {
      const result = await job(controller.signal);
      if (!controller.signal.aborted) accept(result);
    } catch (error) {
      if (!controller.signal.aborted) setError(error instanceof Error ? error : new Error('The request failed.'));
    } finally {
      if (active.current === controller) {
        active.current = null;
        setPending(false);
      }
    }
  }

  return { submit, pending, error, setError };
}
