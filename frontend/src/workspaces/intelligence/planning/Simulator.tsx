import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { Chart, Metric, Panel, Status, Table } from '../components';
import { dateLabel, detailLabel, numberLabel, sameSnapshot, useArchive, type Schema } from '../data';
import { money, numeric, object, pct, readBaselines, referenceStudy, simulate, useSubmission, words, type Simulation, type Study } from './data';
import { usePlanning } from './session';
import { capacityFields, economicFields, emissionFields, NumberInput, scenarioFields, stressFields } from './StudyFields';

type Outcome = Simulation['scenarios'][number];
const paybackReasons: Record<string, string> = {
  no_installation_outlay: 'No installation outlay',
  no_positive_incremental_margin: 'Incremental margin is zero or negative',
};
const capacityStatus: Record<string, string> = {
  capacity_shortfall: 'Capacity shortfall at target',
  within_planned_capacity: 'Demand served at target',
  session_energy_exceeds_connection_time: 'Assumed connection time and power cannot deliver the requested energy',
  zero_connection_time: 'Positive demand with no connection time',
  zero_demand: 'Zero modeled demand',
};

function ScenarioEditor({ value, change }: { value: Study; change: (study: Study) => void }) {
  const [choice, setChoice] = useState(0);
  const scenario = value.scenarios[choice];
  function update(fields: Partial<Schema['Scenario']>) {
    change({ ...value, scenarios: value.scenarios.map((row, index) => index === choice ? { ...row, ...fields } : row) });
  }
  return <section className="iq-scenario-editor">
    <h3>Scenario assumptions</h3>
    <p className="iq-note">A 1.00 multiplier carries the historical mean into a scenario. A 2.00 demand multiplier doubles the session count.</p>
    <label className="iq-study-picker">Edit scenario<select value={choice} onChange={event => setChoice(Number(event.target.value))}>
      {value.scenarios.map((row, index) => <option key={index} value={index}>{index + 1} · {row.name || 'Untitled scenario'}</option>)}
    </select></label>
    {scenario && <div className="iq-fields" key={choice}>
      <label className="iq-wide">Scenario name<input required maxLength={70} value={scenario.name} onChange={event => update({ name: event.target.value })} /></label>
      {scenarioFields.map(field => <NumberInput key={field[0]} field={field} value={scenario[field[0]]}
        onChange={next => update({ [field[0]]: next })} />)}
    </div>}
    <div className="iq-planning-actions">
      <button type="button" disabled={value.scenarios.length >= 30} onClick={() => {
        let serial = value.scenarios.length + 1;
        while (value.scenarios.some(row => row.name === 'Alternative ' + serial)) serial++;
        change({ ...value, scenarios: [...value.scenarios, {
          name: 'Alternative ' + serial, demand_multiplier: 1, duration_multiplier: 1, energy_multiplier: 1, added_ports: 0,
        }] });
        setChoice(value.scenarios.length);
      }}>Add scenario</button>
      <button type="button" disabled={value.scenarios.length <= 1} onClick={() => {
        change({ ...value, scenarios: value.scenarios.filter((_, index) => index !== choice) });
        setChoice(Math.min(choice, value.scenarios.length - 2));
      }}>Remove scenario</button>
    </div>
  </section>;
}

function AdvancedInputs({ value, change }: { value: Study; change: (study: Study) => void }) {
  const defaults = referenceStudy();
  const { economics, emissions, stress } = value;
  return <>
    <details className="iq-details iq-planning-disclosure">
      <summary>Hypothetical economics</summary>
      <label className="iq-check"><input type="checkbox" checked={Boolean(economics)}
        onChange={event => change({ ...value, economics: event.target.checked ? defaults.economics : null })} />Include modeled economics</label>
      {economics && <div className="iq-fields">
        <label>Currency code<input required pattern="[A-Z]{3}" maxLength={3} value={economics.currency}
          onChange={event => change({ ...value, economics: { ...economics, currency: event.target.value.toUpperCase() } })} /></label>
        {economicFields.map(field => <NumberInput key={field[0]} field={field} value={economics[field[0]]}
          onChange={next => change({ ...value, economics: { ...economics, [field[0]]: next } })} />)}
      </div>}
    </details>
    <details className="iq-details iq-planning-disclosure">
      <summary>Hypothetical emissions</summary>
      <label className="iq-check"><input type="checkbox" checked={Boolean(emissions)}
        onChange={event => change({ ...value, emissions: event.target.checked ? defaults.emissions : null })} />Include modeled emissions</label>
      {emissions && <div className="iq-fields">
        {emissionFields.map(field => <NumberInput key={field[0]} field={field} value={emissions[field[0]]}
          onChange={next => change({ ...value, emissions: { ...emissions, [field[0]]: next } })} />)}
      </div>}
    </details>
    <details className="iq-details iq-planning-disclosure">
      <summary>Deterministic stress inputs</summary>
      <label className="iq-check"><input type="checkbox" checked={Boolean(stress)}
        onChange={event => change({ ...value, stress: event.target.checked ? defaults.stress : null })} />Include stress cases</label>
      {stress && <div className="iq-fields">
        {stressFields.flatMap(([key, label]) => ([0, 1] as const).map((index) => <NumberInput key={key + index}
          field={[key, label + (index === 0 ? ' low' : ' high'), index === 0 ? 0 : 1, index === 0 ? 1 : 10]}
          value={stress[key][index]} onChange={next => {
            const range: [number, number] = [...stress[key]];
            range[index] = next;
            change({ ...value, stress: { ...stress, [key]: range } });
          }} />))}
      </div>}
    </details>
  </>;
}

function Results({ result }: { result: Simulation }) {
  const [selected, setSelected] = useState(Math.min(1, result.scenarios.length - 1));
  const [mode, setMode] = useState<'service' | 'ports' | 'economics' | 'stress'>('service');
  const rows = result.scenarios;
  const row = rows[selected];
  if (!row) return <Status>No scenario results were returned.</Status>;
  const { estimate, observed_baseline: baseline } = row;
  const finance = object(row.economics);
  const environment = object(row.sustainability);
  const currency = row.economics_assumptions?.currency;
  const stress = object(row.uncertainty?.metrics);
  const yearly = estimate.modeled_days === 365 || estimate.modeled_days === 366;
  const moneyMetric = (key: string) => money(numeric(finance[key]), currency);
  const payback = numeric(finance.simple_payback_years);
  const reason = typeof finance.payback_status === 'string' ? paybackReasons[finance.payback_status] ?? words(finance.payback_status) : 'Economics excluded';
  const casePort = (point: Outcome, key: 'min' | 'max') => numeric(object(object(point.uncertainty?.metrics).required_ports)[key]);
  const chart = {
    service: { unit: 'sessions', series: [
      { name: 'Expected demand', color: '#534879', values: rows.map(item => item.estimate.estimated_demand_sessions) },
      { name: 'Served at target', color: '#2b6158', values: rows.map(item => item.estimate.served_sessions) },
    ] },
    ports: { unit: 'ports', series: [
      { name: 'Ports required at target', color: '#884422', values: rows.map(item => item.estimate.required_ports) },
      { name: 'Assumed available ports', color: '#2b6158', values: rows.map(item => item.estimate.modeled_ports) },
    ] },
    economics: { unit: currency ?? 'currency units', series: [
      { name: 'Installation expenditure', color: '#534879', values: rows.map(item => numeric(item.economics?.added_port_installation_cost)) },
      { name: 'Operating margin', color: '#2b6158', values: rows.map(item => numeric(item.economics?.operating_margin)) },
      { name: 'Annual incremental margin', color: '#884422', values: rows.map(item => numeric(item.economics?.annual_incremental_operating_margin)) },
    ] },
    stress: { unit: 'required ports', series: [
      { name: 'Lowest evaluated requirement', color: '#2b6158', values: rows.map(item => casePort(item, 'min')) },
      { name: 'Highest evaluated requirement', color: '#884422', values: rows.map(item => casePort(item, 'max')) },
    ] },
  }[mode];

  return <div className="iq-result iq-simulator-results">
    <Panel title="Scenario comparison" note={'Modeled ' + estimate.modeled_days + '-day horizon · historical baseline ' + baseline.year + (baseline.partial_year ? ' · partial archive period' : '')}>
      <div className="iq-switch iq-subtoolbar" role="group" aria-label="Simulation chart">
        {([['service', 'Service at target'], ['ports', 'Ports'], ['economics', 'Economics'], ['stress', 'Stress cases']] as const)
          .map(([key, label]) => <button key={key} type="button" aria-pressed={key === mode}
            disabled={(key === 'economics' && !row.economics) || (key === 'stress' && !row.uncertainty)}
            onClick={() => setMode(key)}>{label}</button>)}
      </div>
      <Chart key={mode} label="Scenario comparison" kind="bar" unit={chart.unit}
        labels={rows.map((item, index) => (index + 1) + ' · ' + item.scenario.name)}
        axisLabels={rows.map((_, index) => String(index + 1))} series={chart.series} selectedIndex={selected} onSelectIndex={setSelected} />
      <details className="iq-details"><summary>Scenario comparison table</summary>
        <Table label="Capacity comparison" columns={['Scenario', 'Expected sessions', 'Served at target', 'Assumed ports', 'Required ports', 'Port shortfall', 'Incremental payback']}>
          {rows.map((item, index) => <tr key={item.scenario.name} className={index === selected ? 'iq-selected' : ''}>
            <th scope="row"><button type="button" className="iq-text-button" onClick={() => setSelected(index)}>{item.scenario.name}</button></th>
            <td>{numberLabel(item.estimate.estimated_demand_sessions)}</td><td>{numberLabel(item.estimate.served_sessions)}</td>
            <td>{numberLabel(item.estimate.modeled_ports)}</td><td>{numberLabel(item.estimate.required_ports)}</td>
            <td>{numberLabel(item.estimate.additional_ports_required)}</td><td>{numberLabel(numeric(item.economics?.simple_payback_years))}</td>
          </tr>)}
        </Table>
      </details>
    </Panel>
    <Panel title="Scenario detail" note="Select a scenario to inspect its capacity, costs and emissions.">
      <label className="iq-study-picker">Inspect scenario<select value={selected} onChange={event => setSelected(Number(event.target.value))}>
        {rows.map((item, index) => <option key={item.scenario.name} value={index}>{item.scenario.name}</option>)}
      </select></label>
      <p className="iq-outcome-status">{capacityStatus[estimate.status] ?? words(estimate.status)}</p>
      <dl className="iq-metrics iq-simulation-metrics" aria-label="Selected scenario capacity">
        <Metric label="Expected sessions" value={numberLabel(estimate.estimated_demand_sessions)} />
        <Metric label="Sessions served at target" value={numberLabel(estimate.served_sessions)} />
        <Metric label="Unserved sessions at target" value={numberLabel(estimate.unserved_sessions)} />
        <Metric label="Requested delivered energy" value={numberLabel(estimate.requested_delivered_kwh)} note="kWh" />
        <Metric label="Modeled delivered energy" value={numberLabel(estimate.delivered_kwh)} note="kWh" />
        <Metric label="Grid energy input" value={numberLabel(estimate.grid_input_kwh)} note="kWh" />
        <Metric label="Assumed available ports" value={estimate.modeled_ports} />
        <Metric label="Required ports" value={numberLabel(estimate.required_ports)} note={estimate.required_ports === null ? 'No finite requirement under these assumptions' : undefined} />
        <Metric label="Capacity shortfall" value={numberLabel(estimate.additional_ports_required)} note="ports at target" />
        <Metric label="Modeled utilization" value={pct(estimate.modeled_utilization)} />
      </dl>
      <details className="iq-details" open><summary>Hypothetical economics and emissions</summary>
        {row.economics ? <dl className="iq-evidence-values">
          <div><dt>Installation expenditure</dt><dd>{moneyMetric('added_port_installation_cost')}</dd></div>
          <div><dt>{yearly ? 'Annual electricity expense' : 'Period electricity expense'}</dt><dd>{moneyMetric('electricity_expense')}</dd></div>
          <div><dt>{yearly ? 'Annual maintenance expense' : 'Period maintenance expense'}</dt><dd>{moneyMetric('maintenance_expense')}</dd></div>
          <div><dt>Modeled charging income</dt><dd>{moneyMetric('revenue')}</dd></div>
          <div><dt>Operating margin</dt><dd>{moneyMetric('operating_margin')}</dd></div>
          <div><dt>Annual incremental operating margin</dt><dd>{moneyMetric('annual_incremental_operating_margin')}</dd></div>
          <div><dt>Incremental payback</dt><dd>{payback === null ? 'Unavailable · ' + reason : numberLabel(payback) + ' years'}</dd></div>
        </dl> : <p className="iq-note">Economics were excluded from this run.</p>}
        {row.sustainability ? <dl className="iq-evidence-values">
          <div><dt>Modeled displaced emissions</dt><dd>{numberLabel(numeric(environment.displaced_kg_co2e))} kg CO₂e</dd></div>
          <div><dt>Modeled grid emissions</dt><dd>{numberLabel(numeric(environment.grid_kg_co2e))} kg CO₂e</dd></div>
          <div><dt>Modeled net avoided emissions</dt><dd>{numberLabel(numeric(environment.net_avoided_kg_co2e))} kg CO₂e</dd></div>
        </dl> : <p className="iq-note">Emissions were excluded from this run.</p>}
      </details>
      {row.uncertainty && <details className="iq-details"><summary>Deterministic stress results</summary>
        <p className="iq-note">{numberLabel(numeric(row.uncertainty.cases))} evaluated cases including the central outcome. The range describes these cases and carries no probability.</p>
        <Table label="Stress results" columns={['Metric', 'Minimum', 'Maximum', 'Unavailable cases']}>
          {Object.entries(stress).map(([key, value]) => {
            const stat = object(value);
            const format = key === 'modeled_utilization' ? pct : numberLabel;
            return <tr key={key}><th scope="row">{words(key)}</th><td>{format(numeric(stat.min))}</td>
              <td>{format(numeric(stat.max))}</td><td>{numberLabel(numeric(stat.unavailable_cases))}</td></tr>;
          })}
        </Table>
      </details>}
      <details className="iq-details"><summary>Observed year and modeled historical-demand reference</summary>
        <p className="iq-note">{dateLabel(baseline.first_date)} – {dateLabel(baseline.last_date)} · {numberLabel(baseline.sessions)} recorded sessions · {detailLabel(baseline.total_energy_kwh)} delivered kWh · {baseline.distinct_observed_ports} distinct observed ports.</p>
        <p className="iq-note">At unscaled historical demand the modeled {row.modeled_historical_demand_reference.modeled_ports} assumed ports serve {numberLabel(row.modeled_historical_demand_reference.served_sessions)} sessions at the configured target.</p>
      </details>
    </Panel>
  </div>;
}

export default function Simulator() {
  const { run, saveRun } = usePlanning();
  const [draft, setDraft] = useState(() => run?.request ?? referenceStudy());
  const [formVersion, setFormVersion] = useState(0);
  const [revision, setRevision] = useState(0);
  const submission = useSubmission();
  const baselines = useArchive(['decision-baselines'], readBaselines);
  const published = baselines.data?.baselines ?? [];
  const baseline = published.find(row => row.year === draft.year);
  const dirty = !run || JSON.stringify(draft) !== JSON.stringify(run.request);
  const runMatches = !run || !baselines.data || run.result.content_id === baselines.data.content_id;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const invalid = [...event.currentTarget.elements].find(element => element instanceof HTMLInputElement && !element.validity.valid);
    if (invalid instanceof HTMLInputElement) {
      invalid.closest('details')?.setAttribute('open', '');
      invalid.reportValidity();
      return;
    }
    const scenarios = draft.scenarios.map(row => ({ ...row, name: row.name.trim() }));
    if (scenarios.some(row => !row.name) || new Set(scenarios.map(row => row.name)).size !== scenarios.length) {
      submission.setError(new Error('Give each scenario a distinct, nonempty name.'));
      return;
    }
    const fields = [...scenarioFields.map(([key, , min, max]) => ({ key, min, max }))];
    if (scenarios.some(row => fields.some(({ key, min, max }) => !Number.isFinite(row[key]) || row[key] < min || row[key] > max || (key === 'added_ports' && !Number.isInteger(row[key]))))) {
      submission.setError(new Error('Review the numeric inputs for each scenario. Ports must be whole numbers.'));
      return;
    }
    if (!baseline || !baselines.data) return;
    const request = { ...draft, scenarios };
    void submission.submit(async signal => {
      const result = await simulate(request, signal);
      sameSnapshot(baselines.data!, result);
      return result;
    }, result => {
      setDraft(value => value === draft ? request : value);
      saveRun({ request, result });
      setRevision(value => value + 1);
    });
  }

  return <>
    {baselines.isPending || baselines.isError ? <Status loading={baselines.isPending} error={baselines.error} retry={() => baselines.refetch()} />
      : !published.length ? <Status>No historical baselines are available.</Status> :
      <>
        <dl className="iq-metrics iq-planning-metrics">
          <Metric label="Historical baseline" value={baseline?.year ?? '—'} note={baseline?.partial_year ? 'Partial archive year' : 'Observed archive'} />
          <Metric label="Recorded sessions" value={numberLabel(baseline?.sessions)} />
          <Metric label="Delivered kWh" value={detailLabel(baseline?.total_energy_kwh)} />
          <Metric label="Observed historical ports" value={numberLabel(baseline?.distinct_observed_ports)} />
        </dl>
        <div className="iq-simulator-layout">
          <Panel title="Study assumptions" note="Start with the published Phase 9C example and run the model explicitly.">
            <form noValidate onSubmit={submit} className="iq-study-form">
              <label className="iq-study-picker">Historical baseline year<select value={baseline?.year ?? ''} required
                onChange={event => setDraft(value => ({ ...value, year: Number(event.target.value) }))}>
                {!baseline && <option value="">Select an archive year</option>}
                {published.map(item => <option key={item.year} value={item.year}>{item.year}{item.partial_year ? ' · partial period' : ''}</option>)}
              </select></label>
              <div className="iq-fields">
                {capacityFields.map(field => <NumberInput key={field[0]} field={field} value={draft.capacity[field[0]]}
                  onChange={next => setDraft(value => ({ ...value, capacity: { ...value.capacity, [field[0]]: next } }))} />)}
              </div>
              <ScenarioEditor key={formVersion} value={draft} change={setDraft} />
              <AdvancedInputs value={draft} change={setDraft} />
              {submission.error && <Status error={submission.error} />}
              <div className="iq-planning-actions">
                <button className="iq-action" disabled={submission.pending || !baseline}>Run simulation</button>
                <button type="button" disabled={submission.pending} onClick={() => {
                  setDraft(referenceStudy()); setFormVersion(value => value + 1); submission.setError(null);
                }}>Reset example</button>
              </div>
              <p className="iq-note" role="status">{submission.pending ? 'Running scenario model…' : run && dirty ? 'Showing the last submitted run. Draft edits are pending.' : run ? 'Scenario results are current with the submitted inputs.' : 'The model runs when you submit these assumptions.'}</p>
            </form>
          </Panel>
          {run && runMatches ? <Results key={revision} result={run.result} />
            : <Panel title="Modeled outcomes" className="iq-study-intro">
              {run && !runMatches ? <Status error={new Error('The saved run and baseline snapshot differ. Submit a new run.')} />
                : <p>Run the example or submit an alternative to compare demand, service at the planning target, port requirements, and the effect of added capacity.</p>}
              <p className="iq-note">The observed archive and the assumed available capacity remain separate throughout the study.</p>
            </Panel>}
        </div>
      </>}
    <details className="iq-details"><summary>Interpretation and model limits</summary>
      <p>The aggregate model assumes homogeneous ports, constant delivered power, and simplified demand distribution and connections. Served sessions describe the chosen planning target. Physical maximums, queues, and guaranteed availability require separate evidence.</p>
      <p>Incremental payback uses the annualized margin change relative to the same demand and session assumptions with zero added ports. A zero or negative incremental margin leaves payback unavailable. Costs and emissions use hypothetical assumptions. Stress ranges summarize deterministic cases.</p>
    </details>
    <div className="iq-next"><Link to="/intelligence/reports"><strong>Prepare a report</strong><span>Use the last submitted study assumptions.</span></Link></div>
  </>;
}
