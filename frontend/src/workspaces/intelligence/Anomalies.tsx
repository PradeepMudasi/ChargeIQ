import { useRef, useState } from 'react';
import { Chart, Coverage, DateFilter, Metric, MetricSwitch, Panel, Status, Table } from './components';
import { dateLabel, detailLabel, numberLabel, read, useArchive, weekdays,
  type Dates, type ForecastTarget, type Schema } from './data';

type RecordRow = Schema['AnomaliesRow'];
const classifications: Record<string, string> = {
  spike: 'Spike', drop: 'Drop', within_threshold: 'Within threshold',
  insufficient_history: 'Insufficient history', zero_mad: 'Zero reference MAD',
};
const classifier = (row: RecordRow) => classifications[row.classification ?? ''] ?? 'Unclassified';
const deviation = (row: RecordRow) => row.observed === null || row.reference_median === null ? null : row.observed - row.reference_median;
const signed = (value: number | null) => value !== null && value > 0 ? '+' + detailLabel(value) : detailLabel(value);

function Inspection({ row, unit, panel }: { row?: RecordRow; unit: string; panel: React.RefObject<HTMLDivElement | null> }) {
  return <div ref={panel} className="iq-anomaly-inspection" tabIndex={-1} aria-label="Anomaly observation details">
    {row ? <div className="iq-result" key={row.start_date}>
      <header><div><p className="iq-kicker">Selected observation</p><h2>{dateLabel(row.start_date)}</h2></div>
        <strong className="iq-anomaly-tag" data-class={row.classification}>{classifier(row)}</strong></header>
      <dl className="iq-metrics">
        <Metric label="Observed" value={detailLabel(row.observed)} note={unit} />
        <Metric label="Reference median" value={detailLabel(row.reference_median)} note={unit} />
        <Metric label="Deviation from median" value={signed(deviation(row))} note={unit} />
        <Metric label="Published robust score" value={signed(row.robust_score)} />
        <Metric label="Reference observations" value={numberLabel(row.sample_count)} />
      </dl>
      <p className="iq-note">{row.reference_first_date && row.reference_last_date
        ? 'Preceding ' + (row.weekday ? weekdays[row.weekday - 1] + ' observations · ' : 'observations · ') + dateLabel(row.reference_first_date) + ' – ' + dateLabel(row.reference_last_date) + ' · MAD ' + detailLabel(row.reference_mad) + ' ' + unit
        : 'A historical reference range is unavailable for this observation.'}</p>
    </div> : <Status>Select a date on the timeline or a record in the directory.</Status>}
  </div>;
}

export default function Anomalies() {
  const [target, setTarget] = useState<ForecastTarget>('energy_kwh');
  const [dates, setDates] = useState<Dates>({});
  const [kind, setKind] = useState('anomalies');
  const [term, setTerm] = useState('');
  const [focusedDate, setFocusedDate] = useState<string | null>(null);
  const [limit, setLimit] = useState(12);
  const panel = useRef<HTMLDivElement>(null);
  const query = useArchive(['anomalies', target, dates], signal => read.anomalies(target, dates, signal));
  const rows = query.data?.rows.filter(row => row.start_date) ?? [];
  const unit = target === 'energy_kwh' ? 'kWh' : 'sessions';
  const counts = {
    spike: rows.filter(row => row.classification === 'spike').length,
    drop: rows.filter(row => row.classification === 'drop').length,
    sparse: rows.filter(row => row.classification === 'insufficient_history' || row.classification === 'zero_mad').length,
  };
  const visible = (row: RecordRow) => kind === 'all' || (kind === 'anomalies'
    ? row.classification === 'spike' || row.classification === 'drop'
    : row.classification === kind);
  const search = term.trim().toLowerCase();
  const matching = rows.filter(row => visible(row) && [row.start_date, dateLabel(row.start_date), classifier(row),
    row.weekday ? weekdays[row.weekday - 1] : '', signed(row.robust_score), detailLabel(row.observed),
  ].some(value => value?.toLowerCase().includes(search)))
    .sort((a, b) => (b.start_date ?? '').localeCompare(a.start_date ?? ''));
  const initial = matching[0];
  const selected = rows.find(row => row.start_date === focusedDate) ?? initial;
  const index = selected ? rows.indexOf(selected) : undefined;
  const title = target === 'energy_kwh' ? 'Energy observations' : 'Session-count observations';

  return <>
    <div className="iq-filters">
      <MetricSwitch value={target === 'energy_kwh' ? 'energy' : 'sessions'} change={value => {
        setTarget(value === 'energy' ? 'energy_kwh' : 'sessions');
        setFocusedDate(null);
        setLimit(12);
      }} />
      <DateFilter value={dates} apply={value => { setDates(value); setFocusedDate(null); setLimit(12); }} />
    </div>
    {query.isPending || query.isError ? <Status loading={query.isPending} error={query.error} retry={() => query.refetch()} /> : <>
      <dl className="iq-metrics iq-anomaly-metrics">
        <Metric label="Spikes in date range" value={numberLabel(counts.spike)} />
        <Metric label="Drops in date range" value={numberLabel(counts.drop)} />
        <Metric label="Dates without a score" value={numberLabel(counts.sparse)} note="Insufficient history or zero MAD" />
      </dl>
      <div className="iq-anomaly-layout">
        <Panel title={title} note="Daily archive values, historical same-weekday reference medians, and published spike and drop classifications.">
          <div className="iq-result" key={target + JSON.stringify(dates)}>
            <Chart label="Anomaly date" unit={unit} zoom labels={rows.map(row => dateLabel(row.start_date))}
              axisLabels={rows.map(row => row.start_date?.slice(0, 7) ?? '—')}
              times={rows.map(row => Date.parse(row.start_date!))} gap={86400000}
              selectedIndex={index} onSelectIndex={item => setFocusedDate(rows[item]?.start_date ?? null)}
              series={[
                { name: 'Observed', color: '#716b61', values: rows.map(row => row.observed) },
                { name: 'Reference median', color: '#2b6158', style: 'dashed', values: rows.map(row => row.reference_median) },
                { name: 'Spike', color: '#a44726', style: 'points', sparse: true, values: rows.map(row => row.classification === 'spike' && visible(row) ? row.observed : null) },
                { name: 'Drop', color: '#584785', style: 'points', sparse: true, values: rows.map(row => row.classification === 'drop' && visible(row) ? row.observed : null) },
              ]} />
          </div>
        </Panel>
        <Inspection row={selected} unit={unit} panel={panel} />
      </div>
      <Panel title="Anomaly records" note={numberLabel(matching.length) + ' matching daily records'} className="iq-spaced">
        <div className="iq-filters iq-compact-filters">
          <label>Classification<select value={kind} onChange={event => { setKind(event.target.value); setFocusedDate(null); setLimit(12); }}>
            <option value="anomalies">Spikes and drops</option><option value="all">All classifications</option>
            {Object.entries(classifications).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
          </select></label>
          <label>Search observations<input type="search" placeholder="Date, weekday or score" value={term} onChange={event => {
            setTerm(event.target.value); setFocusedDate(null); setLimit(12);
          }} /></label>
        </div>
        {matching.length ? <Table label="Published anomaly records" columns={['Date', 'Classification', 'Observed (' + unit + ')', 'Reference median', 'Deviation', 'Robust score', 'Reference days']}>
          {matching.slice(0, limit).map(row => <tr key={row.start_date} className={row.start_date === selected?.start_date ? 'iq-selected' : ''}>
            <th scope="row"><button type="button" className="iq-text-button" aria-label={'Inspect ' + dateLabel(row.start_date)}
              onClick={() => { setFocusedDate(row.start_date); panel.current?.focus(); }}>{dateLabel(row.start_date)}</button></th>
            <td><span className="iq-anomaly-tag" data-class={row.classification}>{classifier(row)}</span></td>
            <td>{detailLabel(row.observed)}</td><td>{detailLabel(row.reference_median)}</td>
            <td>{signed(deviation(row))}</td><td>{signed(row.robust_score)}</td><td>{numberLabel(row.sample_count)}</td>
          </tr>)}
        </Table> : <Status>No records match these filters.</Status>}
        {limit < matching.length && <button type="button" className="iq-action iq-more" onClick={() => setLimit(value => value + 12)}>Show more records</button>}
      </Panel>
    </>}
    <details className="iq-details">
      <summary>How the historical reference is calculated</summary>
      <p>The reference uses up to 12 earlier observations from the same Pacific weekday. The score is 0.67448975 × (observed − historical median) ÷ historical median absolute deviation (MAD). A score of at least +3.5 signals a spike. A score of at most −3.5 signals a drop.</p>
      <p>Scoring requires at least eight reference observations and a positive MAD. The published classifications quantify deviations from earlier charging activity. Equipment condition, outages and other causes require independent evidence.</p>
    </details>
    {query.data && <Coverage pages={[query.data]} />}
  </>;
}
