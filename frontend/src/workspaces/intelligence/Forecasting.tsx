import { useState } from 'react';
import { Chart, Coverage, Metric, MetricSwitch, Panel, Status, Table } from './components';
import { dateLabel, detailLabel, numberLabel, read, sameSnapshot, useArchive, type ForecastTarget, type Schema } from './data';

const models: Record<string, { name: string; short: string; type: 'Baseline' | 'ML' }> = {
  seasonal_naive: { name: 'Seasonal naïve', short: 'Seasonal naïve', type: 'Baseline' },
  persistence: { name: 'Persistence', short: 'Persistence', type: 'Baseline' },
  moving_average_7: { name: 'Seven-day mean', short: '7-day mean', type: 'Baseline' },
  linear_regression: { name: 'Ridge Linear Regression', short: 'Ridge', type: 'ML' },
  random_forest: { name: 'Random Forest', short: 'Random Forest', type: 'ML' },
  gradient_boosted_trees: { name: 'Gradient-Boosted Trees', short: 'Boosted trees', type: 'ML' },
};

const units = { energy_kwh: 'kWh', sessions: 'sessions' };
const names = { energy_kwh: 'Energy', sessions: 'Session count' };
const targets = ['energy_kwh', 'sessions'] as const;
const modelName = (key?: string | null) => key ? models[key]?.name ?? key : '—';
const percent = (value: number | null) => value === null ? '—' : numberLabel(value) + '%';

function HeldOutOutcome({ scores, target }: { scores: Schema['ForecastMetricsRow'][]; target: ForecastTarget }) {
  const test = scores.filter(row => row.prediction_target === target && row.evaluation === 'test');
  const chosen = test.find(row => row.recommended);
  const baseline = test.find(row => row.model === 'seasonal_naive');
  const gain = chosen?.mae_improvement_vs_seasonal_pct;
  return <section className="iq-forecast-outcome" aria-label={names[target] + ' held-out outcome'}>
    <p className="iq-kicker">{names[target]} · Held-out test</p>
    <h2>{modelName(chosen?.model)}</h2>
    {chosen?.mae != null && baseline?.mae != null && gain != null ? <>
      <strong>{detailLabel(chosen.mae)} <small>{units[target]} MAE</small></strong>
      <p>Seasonal baseline · {detailLabel(baseline.mae)} {units[target]} MAE</p>
      <p className="iq-forecast-verdict" data-outcome={gain > 0 ? 'better' : gain < 0 ? 'worse' : 'tie'}>
        {gain === 0 ? 'Same MAE as seasonal baseline' : numberLabel(Math.abs(gain)) + '% ' + (gain > 0 ? 'lower' : 'higher') + ' MAE than seasonal baseline'}
      </p>
    </> : <Status>Held-out comparison unavailable.</Status>}
  </section>;
}

function ForecastMethod() {
  return <details className="iq-details">
    <summary>Model selection and observation availability</summary>
    <div className="iq-method-grid">
      <div><h3>Selection and evaluation</h3>
        <p>Initial training used eligible archive dates through December 2017. Expanding folds validated on 2018 and 2019, refitting through the preceding year. The lowest pooled validation MAE selected hyperparameters and recommended methods. The 2020 rolling one-day-ahead test used locked models refit through 2019 and could use earlier 2020 observations once available.</p>
        <p>Baselines used the previous day, the same weekday one week earlier, or the preceding seven-day mean. Session predictions remain fractional for scoring.</p>
      </div>
      <div><h3>Availability at forecast time</h3>
        <p>At each Pacific midnight origin, historical lag and rolling features include only sessions with verified completion before the origin, delayed to the recorded transaction time when later. Fitting and validation selection use complete labels available by their respective cutoffs. Finalized start-date values score the retrospective forecasts.</p>
        <p>Completion and transaction times are availability proxies. Actual feed latency and partial-session energy were unavailable. Energy assigns each session’s full delivered kWh to its start date. The publication contains point forecasts.</p>
      </div>
    </div>
  </details>;
}

export default function Forecasting() {
  const [target, setTarget] = useState<ForecastTarget>('energy_kwh');
  const [chosen, setChosen] = useState('');
  const [evaluation, setEvaluation] = useState<'test' | 'validation'>('test');
  const [view, setView] = useState<'forecast' | 'residual'>('forecast');
  const metrics = useArchive(['forecast-metrics'], read.forecastMetrics);
  const cutoff = useArchive(['forecast-cutoff'], read.forecastCutoff);
  const scores = metrics.data?.rows ?? [];
  const eligible = scores.filter(row => row.prediction_target === target && row.evaluation === 'test');
  const recommended = eligible.find(row => row.recommended)?.model ?? '';
  const model = chosen || recommended;
  const holdout = useArchive(['forecast-holdout', target, model, metrics.data?.content_id], async signal => {
    const page = await read.forecastHoldout(target, model, signal);
    if (metrics.data) sameSnapshot(metrics.data, page);
    return page;
  }, Boolean(model));
  const rows = holdout.data?.rows ?? [];
  const unit = units[target];
  const scorecard = scores.filter(row => row.prediction_target === target && row.evaluation === evaluation)
    .sort((a, b) => (a.mae ?? Infinity) - (b.mae ?? Infinity));
  const cutoffMatches = !metrics.data || !cutoff.data || metrics.data.content_id === cutoff.data.content_id;
  const selectedScore = eligible.find(row => row.model === model);
  const activeEvaluation = evaluation === 'test' ? 'Held-out test' : 'Validation';

  return <>
    {metrics.isPending || metrics.isError ? <Status loading={metrics.isPending} error={metrics.error} retry={() => metrics.refetch()} />
      : <div className="iq-forecast-outcomes">
        {targets.map(item => <HeldOutOutcome key={item} scores={scores} target={item} />)}
      </div>}
    <section className="iq-forecast-main">
      <div className="iq-filters iq-forecast-filters">
        <MetricSwitch value={target === 'energy_kwh' ? 'energy' : 'sessions'} change={metric => {
          setTarget(metric === 'energy' ? 'energy_kwh' : 'sessions');
          setChosen('');
        }} />
        <label>Forecast model<select value={model} disabled={!eligible.length} onChange={event => setChosen(event.target.value)}>
          {!eligible.length && <option value="">No models available</option>}
          {eligible.map(row => row.model && <option key={row.model} value={row.model}>{modelName(row.model)}</option>)}
        </select></label>
      </div>
      <Panel title="Actual vs. predicted" note="2020 held-out daily forecasts · one day ahead at each Pacific forecast origin" className="iq-forecast-chart">
        <div className="iq-toolbar iq-subtoolbar">
          <div className="iq-switch" role="group" aria-label="Forecast chart view">
            <button type="button" aria-pressed={view === 'forecast'} onClick={() => setView('forecast')}>Actual and predicted</button>
            <button type="button" aria-pressed={view === 'residual'} onClick={() => setView('residual')}>Residuals</button>
          </div>
          {selectedScore && <p className="iq-note">Held-out MAE <strong>{detailLabel(selectedScore.mae)} {unit}</strong> · {numberLabel(selectedScore.rows)} scored days</p>}
        </div>
        {metrics.isPending || (model && holdout.isPending) ? <Status loading />
          : holdout.isError ? <Status error={holdout.error} retry={() => holdout.refetch()} />
          : !model ? <Status>Select an available forecast model.</Status>
          : <div className="iq-result" key={target + model}>
            <Chart label={view === 'forecast' ? 'Forecast date' : 'Forecast residual'} unit={unit} zoom
              labels={rows.map(row => dateLabel(row.target_date))} axisLabels={rows.map(row => row.target_date?.slice(5) ?? '—')}
              times={rows.map(row => Date.parse(row.target_date ?? ''))} gap={86400000}
              series={view === 'forecast' ? [
                { name: 'Observed actual', color: '#2b6158', values: rows.map(row => row.actual_value === null ? null : Number(row.actual_value)) },
                { name: modelName(model), color: '#884422', style: 'dashed', values: rows.map(row => row.predicted_value) },
              ] : [{ name: 'Prediction minus actual', color: '#534879', values: rows.map(row => row.forecast_error) }]} />
            {view === 'residual' && <p className="iq-method">Positive residuals indicate overprediction. Negative residuals indicate underprediction.</p>}
            {rows.some(row => row.potential_partial_boundary) && <p className="iq-note">The final archive date may have partial source coverage and remains in the published test.</p>}
          </div>}
      </Panel>
    </section>
    <div className="iq-forecast-lower">
      <Panel title="Model scorecard" note="Lower MAE and RMSE indicate smaller errors. Model recommendations use validation MAE.">
        <div className="iq-switch iq-subtoolbar" role="group" aria-label="Evaluation period">
          <button type="button" aria-pressed={evaluation === 'test'} onClick={() => setEvaluation('test')}>Held-out test</button>
          <button type="button" aria-pressed={evaluation === 'validation'} onClick={() => setEvaluation('validation')}>Validation</button>
        </div>
        <p className="iq-note">{activeEvaluation} · {evaluation === 'test' ? '2020' : 'pooled folds, 2018–2019'} · {numberLabel(scorecard[0]?.rows)} scored days · {unit}</p>
        {scorecard.length ? <div className="iq-result" key={evaluation + target}>
          <Chart label="Mean absolute error" unit={unit} kind="bar"
            labels={scorecard.map(row => modelName(row.model))}
            axisLabels={scorecard.map(row => models[row.model ?? '']?.short ?? modelName(row.model))}
            series={[
              { name: 'ML model MAE', color: '#534879', sparse: true, values: scorecard.map(row => models[row.model ?? '']?.type === 'ML' ? row.mae : null) },
              { name: 'Baseline MAE', color: '#2b6158', sparse: true, values: scorecard.map(row => models[row.model ?? '']?.type === 'Baseline' ? row.mae : null) },
            ]} />
          <Table label={activeEvaluation + ' model metrics'} columns={['Method', 'MAE', 'RMSE', 'WAPE', 'R²', 'Mean bias', 'MAE gain vs seasonal']}>
            {scorecard.map(row => <tr key={row.model} className={row.model === model ? 'iq-selected' : ''}>
              <th scope="row">{modelName(row.model)}<small>{models[row.model ?? '']?.type}{row.recommended && ' · validation selection'}</small></th>
              <td>{detailLabel(row.mae)}</td><td>{detailLabel(row.rmse)}</td><td>{percent(row.wape_pct)}</td>
              <td>{detailLabel(row.r2)}</td><td>{detailLabel(row.bias)}</td><td>{percent(row.mae_improvement_vs_seasonal_pct)}</td>
            </tr>)}
          </Table>
          <p className="iq-note">WAPE is weighted absolute percentage error. Bias is mean prediction minus actual. A positive MAE gain indicates an improvement over seasonal naïve.</p>
        </div> : metrics.data && <Status />}
      </Panel>
      <Panel title="Historical cutoff forecast" className="iq-cutoff" note="Point forecasts issued at the close of the archive. The target date has no published actual.">
        {cutoff.isPending || cutoff.isError ? <Status loading={cutoff.isPending} error={cutoff.error} retry={() => cutoff.refetch()} />
          : !cutoffMatches ? <Status error={new Error('The scorecard and cutoff forecast are from different snapshots. Refresh to compare.')}/>
          : cutoff.data?.rows.length ? <>
            <p className="iq-cutoff-date">{dateLabel(cutoff.data.rows[0]?.target_date)}</p>
            <p className="iq-note">Archive origin · {dateLabel(cutoff.data.rows[0]?.forecast_origin)} Pacific</p>
            <dl className="iq-metrics">{cutoff.data.rows.map(row => {
              const prediction = row.prediction_target as ForecastTarget | null;
              return <Metric key={prediction} label={prediction ? names[prediction] : 'Forecast'} value={detailLabel(row.predicted_value)}
                note={(prediction ? units[prediction] + ' · ' : '') + modelName(row.model)} />;
            })}</dl>
          </> : <Status />}
      </Panel>
    </div>
    <ForecastMethod />
    {(metrics.data || cutoff.data) && <Coverage pages={[
      ...(metrics.data ? [metrics.data] : []), ...(holdout.data ? [holdout.data] : []), ...(cutoffMatches && cutoff.data ? [cutoff.data] : []),
    ]} />}
  </>;
}
