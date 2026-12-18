import { lazy, Suspense, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useReducedMotion } from '../../../scenes/motion';
import { Coverage, Metric, Panel, Status, Table } from '../components';
import { dateLabel, numberLabel, read, required, sameSnapshot, useArchive } from '../data';
import { assessmentSettings, dimensionKeys, dimensions, measurement, numeric, object, pct, readRankings, scoreLabel,
  useSubmission, weightCases, words, type Candidate, type Ranking, type RankingResponse } from './data';
import { usePlanning } from './session';

const CandidateMap = lazy(() => import('./CandidateMap'));
const caseLabel = (key: string) => key === 'base' ? 'Current base weights' : words(key);
const emptySites: [] = [];

function WeightControls({ defaults }: { defaults: RankingResponse }) {
  const { assessment, applyAssessment } = usePlanning();
  const settings = assessmentSettings(defaults);
  const [draft, setDraft] = useState(assessment?.options ?? settings);
  const [error, setError] = useState('');
  const submission = useSubmission();
  const evidence = draft.evidence ?? settings.evidence!;
  const weights = draft.weights ?? settings.weights;
  const applied = assessmentSettings(assessment?.result ?? defaults);
  const changed = JSON.stringify(draft) !== JSON.stringify(assessment?.options ?? settings);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!weights || !dimensionKeys.some(key => weights[key] > 0)) {
      setError('Give at least one scoring dimension a positive weight.');
      return;
    }
    setError('');
    void submission.submit(async signal => {
      const result = await readRankings(signal, draft);
      sameSnapshot(defaults.page, result.page);
      return result;
    }, result => applyAssessment({ options: draft, result }));
  }

  return <details className="iq-details iq-planning-disclosure" open>
    <summary>Weights and eligibility</summary>
    <form onSubmit={submit} className="iq-weight-form">
      <p className="iq-note">Set relative weights. The backend normalizes applied weights and varies one positive weight at a time for sensitivity.</p>
      <div className="iq-weight-rows">
        {dimensionKeys.map(key => <label key={key}><span>{dimensions[key]}</span>
          <input type="range" min={0} max={100} step={1} value={Math.round((weights?.[key] ?? 0) * 100)} aria-label={dimensions[key]}
            onChange={event => {
              if (weights) setDraft(value => ({ ...value, weights: { ...weights, [key]: Number(event.target.value) / 100 } }));
            }} />
          <output>{numberLabel((weights?.[key] ?? 0) * 100)}</output><small>Applied {pct(applied.weights?.[key] ?? null)}</small>
        </label>)}
      </div>
      <details className="iq-details">
        <summary>Evidence gates and sensitivity settings</summary>
        <div className="iq-fields">
          {([['min_device_days', 'Minimum device-days'], ['min_sessions', 'Minimum sessions'], ['min_nearby_sites', 'Minimum nearby sites']] as const).map(([key, label]) =>
            <label key={key}>{label}<input type="number" min={0} max={1e9} step={1} required value={evidence[key] ?? ''}
              onChange={event => setDraft(value => ({ ...value, evidence: { ...evidence, [key]: event.target.value === '' ? undefined : Number(event.target.value) } }))} /></label>)}
          <label>Perturbation (%)<input type="number" min={0} max={100} step="any" required value={Number.isFinite(draft.perturbation) ? draft.perturbation * 100 : ''}
            onChange={event => setDraft(value => ({ ...value, perturbation: event.target.valueAsNumber / 100 }))} /></label>
          <label>Sensitivity top ranks<input type="number" min={1} max={100} step={1} required value={Number.isFinite(draft.top_k) ? draft.top_k : ''}
            onChange={event => setDraft(value => ({ ...value, top_k: event.target.valueAsNumber }))} /></label>
          <label className="iq-check"><input type="checkbox" checked={evidence.require_matched_trend}
            onChange={event => setDraft(value => ({ ...value, evidence: { ...evidence, require_matched_trend: event.target.checked } }))} />Require matched 2018–2019 trend</label>
        </div>
      </details>
      <div className="iq-planning-actions">
        <button className="iq-action" disabled={submission.pending}>Apply ranking weights</button>
        <button type="button" disabled={submission.pending} onClick={() => {
          setDraft(settings); applyAssessment(null); setError(''); submission.setError(null);
        }}>Reset to published</button>
        {submission.pending ? <span role="status">Recalculating rankings…</span> : changed && <span>Draft changes</span>}
      </div>
      {(error || submission.error) && <Status error={submission.error ?? new Error(error)} />}
    </form>
  </details>;
}

function CandidateDetails({ cell, result }: { cell: Candidate; result: RankingResponse }) {
  const values = [
    ['Nearby sessions', cell.evidence.nearby_sessions, ''],
    ['Nearby delivered energy', cell.evidence.nearby_energy_kwh, 'kWh'],
    ['Nearby connected-port hours', numeric(cell.evidence.nearby_occupied_port_seconds) === null ? null : Number(cell.evidence.nearby_occupied_port_seconds) / 3600, 'h'],
    ['Nearby device-days', cell.evidence.nearby_device_observed_days, ''],
    ['Nearby archived sites', cell.evidence.nearby_sites, ''],
    ['Nearest archived site', cell.evidence.nearest_site_m, 'm'],
    ['Evidence radius', cell.evidence.search_radius_m, 'm'],
    ['Matched energy growth', measurement(cell.evidence.matched_energy_growth) === null ? null : Number(cell.evidence.matched_energy_growth) * 100, '%'],
  ] as const;
  return <div className="iq-result iq-cell-assessment" key={cell.cell_id + cell.score}>
    <dl className="iq-metrics">
      <Metric label="Applied rank" value={cell.rank ?? '—'} />
      <Metric label="Composite score" value={scoreLabel(cell.score)} />
      <Metric label="Cell size" value={numberLabel(cell.grid_m)} note="m" />
    </dl>
    <p className="iq-note">{cell.latitude.toFixed(5)}°, {cell.longitude.toFixed(5)}° · {cell.rank === null ? 'Insufficient evidence' : 'Passed evidence gates'}</p>
    {cell.evidence_flags.length > 0 && <ul className="iq-evidence-flags">{cell.evidence_flags.map(flag => <li key={flag}>{words(flag)}</li>)}</ul>}
    <Table label="Candidate score components" columns={['Component', 'Published value', 'Weighted contribution']}>
      {dimensionKeys.map(key => <tr key={key}><th scope="row">{dimensions[key]}</th>
        <td>{scoreLabel(cell.components[key] ?? null)}</td><td>{scoreLabel(cell.weighted_contributions[key] ?? null)}</td></tr>)}
    </Table>
    {cell.ranking_drivers.length > 0 && <p className="iq-note">{cell.ranking_drivers.map(driver => driver.explanation).join(' · ')}</p>}
    <details className="iq-details" open>
      <summary>Historical catchment evidence</summary>
      <dl className="iq-evidence-values">{values.map(([label, value, unit]) => <div key={label}><dt>{label}</dt>
        <dd>{numberLabel(measurement(value))}{unit && measurement(value) !== null ? ' ' + unit : ''}</dd></div>)}</dl>
    </details>
    <details className="iq-details">
      <summary>Selected cell sensitivity</summary>
      <dl className="iq-metrics iq-site-metrics">
        <Metric label="Best rank" value={numberLabel(numeric(cell.sensitivity.best_rank))} />
        <Metric label="Worst rank" value={numberLabel(numeric(cell.sensitivity.worst_rank))} />
        <Metric label={'Top ' + numberLabel(numeric(result.assessment.top_k)) + ' cases'} value={numberLabel(numeric(cell.sensitivity.top_k_cases))} />
      </dl>
      <p className="iq-note">{numberLabel(numeric(cell.sensitivity.scored_cases))} cases with sufficient evidence.</p>
      <Table label="Selected cell ranks by sensitivity case" columns={['Weight case', 'Rank']}>
        {Object.entries(object(cell.sensitivity.case_ranks)).map(([key, rank]) => <tr key={key}><th scope="row">{caseLabel(key)}</th><td>{numberLabel(numeric(rank))}</td></tr>)}
      </Table>
    </details>
  </div>;
}

export default function Infrastructure() {
  const { assessment } = usePlanning();
  const reduced = useReducedMotion();
  const details = useRef<HTMLDivElement>(null);
  const defaults = useArchive(['decision-rankings'], signal => readRankings(signal));
  const geography = useArchive(['decision-sites'], read.sites);
  const [selection, setSelection] = useState<string | null>(null);
  const [camera, setCamera] = useState<Candidate | null>(null);
  const [siteId, setSiteId] = useState<string | null>(null);
  const [sitesVisible, showSites] = useState(true);
  const [filter, setFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [limit, setLimit] = useState(12);
  const [caseId, setCase] = useState('base');
  const result = assessment?.result ?? defaults.data;
  const cells = result?.page.rows ?? [];
  const compatible = !result || !geography.data || result.page.content_id === geography.data.content_id;
  const sites = sitesVisible && compatible ? geography.data?.rows ?? emptySites : emptySites;
  const site = sites.find(item => item.site_id === siteId);
  const selected = cells.find(cell => cell.cell_id === selection) ?? cells[0];
  const published = new Map(defaults.data?.page.rows.map(cell => [cell.cell_id, cell.rank]));
  const cases = result ? weightCases(result) : [];
  const chosenCase = cases.find(item => item.name === caseId) ?? cases[0];
  const eligible = cells.filter(cell => cell.rank !== null).length;
  const rankFor = (cell: Candidate) => chosenCase?.name && chosenCase.name !== 'base'
    ? numeric(object(cell.sensitivity.case_ranks)[chosenCase.name]) : cell.rank;
  const directory = cells.filter(cell => cell.cell_id.includes(search.trim()) && (
    filter === 'all' || (filter === 'eligible' ? rankFor(cell) !== null : rankFor(cell) === null)))
    .sort((a, b) => (rankFor(a) ?? Infinity) - (rankFor(b) ?? Infinity) || a.cell_id.localeCompare(b.cell_id));

  function choose(id: string, pan: boolean) {
    setSelection(id);
    setSiteId(null);
    if (pan) {
      const cell = cells.find(item => item.cell_id === id);
      setCamera(cell ? { ...cell } : null);
      details.current?.focus({ preventScroll: true });
      details.current?.scrollIntoView({ block: 'start', behavior: reduced ? 'instant' : 'smooth' });
    }
  }

  return <>
    {defaults.isPending || defaults.isError ? <Status loading={defaults.isPending} error={defaults.error} retry={() => defaults.refetch()} />
      : result && defaults.data && <>
        <dl className="iq-metrics iq-planning-metrics">
          <Metric label="Published candidate cells" value={numberLabel(cells.length)} />
          <Metric label="Passed applied evidence gates" value={numberLabel(eligible)} />
          <Metric label="Insufficient evidence" value={numberLabel(cells.length - eligible)} />
          <Metric label="Leading applied score" value={scoreLabel(cells[0]?.score ?? null)} />
        </dl>
        <div className="iq-assessment-layout">
          <Panel title="Candidate grid" note="Published Palo Alto grid and archived sites. Cell color shows eligibility under the applied base weights.">
            {cells.length ? <Suspense fallback={<Status loading />}>
              <CandidateMap cells={cells} sites={sites} selected={selected?.cell_id ?? null} camera={camera}
                selectCell={id => choose(id, false)} selectSite={setSiteId} />
            </Suspense> : <Status>No candidate cells are available.</Status>}
            <div className="iq-map-legend"><span><i />Eligible</span><span><i />Insufficient evidence</span>
              <label><input type="checkbox" checked={sitesVisible} onChange={event => showSites(event.target.checked)} />Archived sites</label>
            </div>
            {geography.isError && <Status error={geography.error} retry={() => geography.refetch()} />}
            {!compatible && <Status error={new Error('Candidate and site snapshots differ. Refresh to display a matching archive.')} />}
            {site && <div className="iq-site-selection" role="status">
              <strong>Archived site {site.site_id?.slice(0, 12)}</strong> · {numberLabel(site.sessions)} sessions · {numberLabel(site.observed_ports)} observed ports
              <small>{dateLabel(site.first_observed_date)} – {dateLabel(site.last_observed_date)}</small>
            </div>}
          </Panel>
          <div ref={details} className="iq-candidate-inspector" tabIndex={-1} aria-label="Selected candidate assessment">
            <Panel title={selected ? 'Cell ' + selected.cell_id : 'Selected candidate'} className="iq-candidate-card">
              {selected ? <CandidateDetails cell={selected} result={result} /> : <Status />}
            </Panel>
          </div>
        </div>
        <WeightControls defaults={defaults.data} />
        <Panel title="Candidate rankings" note="Compare published ranks, applied weights, and the backend’s sensitivity cases." className="iq-spaced">
          <div className="iq-filters iq-compact-filters">
            <label>Compare weight case<select value={chosenCase?.name ?? 'base'} onChange={event => { setCase(event.target.value); setLimit(12); }}>
              {cases.map(item => <option key={item.name} value={item.name}>{caseLabel(item.name)}</option>)}
            </select></label>
            <label>Eligibility<select value={filter} onChange={event => { setFilter(event.target.value); setLimit(12); }}>
              <option value="all">All cells</option><option value="eligible">Eligible</option><option value="insufficient">Insufficient evidence</option>
            </select></label>
            <label>Search cell ID<input type="search" value={search} onChange={event => { setSearch(event.target.value); setLimit(12); }} /></label>
          </div>
          {chosenCase && <p className="iq-note">{dimensionKeys.map(key => dimensions[key] + ' ' + pct(numeric(chosenCase.weights[key]))).join(' · ')}</p>}
          {directory.length ? <Table label="Ranked candidate directory" columns={['Cell', 'Published rank', 'Applied rank', 'Case rank', 'Applied score', 'Case eligibility']}>
            {directory.slice(0, limit).map(cell => <tr key={cell.cell_id} className={cell.cell_id === selected?.cell_id ? 'iq-selected' : ''}>
              <th scope="row"><button type="button" className="iq-text-button" aria-pressed={cell.cell_id === selected?.cell_id}
                onClick={() => choose(cell.cell_id, true)}>{cell.cell_id}</button></th>
              <td>{numberLabel(published.get(cell.cell_id))}</td><td>{numberLabel(cell.rank)}</td><td>{numberLabel(rankFor(cell))}</td>
              <td>{scoreLabel(cell.score)}</td><td>{rankFor(cell) === null ? 'Insufficient evidence' : 'Eligible'}</td>
            </tr>)}
          </Table> : <Status>No candidate cells match these filters.</Status>}
          {directory.length > limit && <button type="button" className="iq-action iq-more" onClick={() => setLimit(value => value + 12)}>Show more cells</button>}
        </Panel>
        <details className="iq-details"><summary>Method and evidence limits</summary>
          <p>The backend gates cells on historical evidence, normalizes submitted weights, and sums their contributions across six published components. Missing positively weighted components make a cell unscored. Sensitivity reranks the candidates after changing one weight at a time.</p>
          <p>These scores support exploratory historical expansion assessments. Construction decisions need present-day feasibility evidence. Nearby catchments overlap, so a session can contribute evidence to multiple cells. Keep their demand totals separate.</p>
        </details>
        <Coverage pages={[result.page, ...(compatible && geography.data ? [geography.data] : [])]} />
      </>}
    <div className="iq-next"><Link to="/intelligence/simulator"><strong>Scenario simulator</strong><span>Compare hypothetical capacity and cost assumptions.</span></Link>
      <Link to="/intelligence/reports"><strong>Reports</strong><span>Publish the applied assessment with a scenario configuration.</span></Link></div>
  </>;
}
