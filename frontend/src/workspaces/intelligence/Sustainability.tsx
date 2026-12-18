import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Chart, Coverage, Metric, Panel, StationFilter, Status, Table } from './components';
import { dateLabel, detailLabel, measurement, numberLabel, read, sameSnapshot, stationKey, stationName, useArchive,
  type Schema } from './data';

type Fee = Schema['RevenueRow'];
const money = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const feeAmount = (row: Fee) => row.comparable_fee_total === null ? '—' : money.format(Number(row.comparable_fee_total));
const currencyLabel = (row: Fee) => row.currency ?? (row.currency_status === 'missing_currency' ? 'Missing currency' : 'Unusable currency label');
const feeKey = (row: Fee) => row.currency ?? row.currency_status ?? 'unknown';

function RecordedFees({ rows }: { rows: Fee[] }) {
  const [currency, setCurrency] = useState('');
  const main = rows.find(row => feeKey(row) === currency) ?? rows.filter(row => row.comparable_fee_total !== null)
    .sort((a, b) => (b.comparable_fee_rows ?? 0) - (a.comparable_fee_rows ?? 0))[0] ?? rows[0];
  if (!main) return <Status />;
  return <>
    <div className="iq-fee-feature">
      <div><p className="iq-kicker">{currencyLabel(main)}</p>
        <strong>{main.comparable_fee_total === null ? 'Total unavailable' : feeAmount(main)}</strong>
        <p>{numberLabel(main.comparable_fee_rows)} comparable fee records · {numberLabel(main.fee_rows)} records with a fee</p>
      </div>
      <label>Inspect currency group<select value={feeKey(main)} onChange={event => setCurrency(event.target.value)}>
        {rows.map(row => <option key={feeKey(row)} value={feeKey(row)}>{currencyLabel(row)}</option>)}
      </select></label>
    </div>
    <Table label="Recorded fee groups" columns={['Currency group', 'Recorded fees', 'Sessions', 'Fee present', 'Fee missing', 'Comparable']}>
      {rows.map(row => <tr key={feeKey(row)} className={row === main ? 'iq-selected' : ''}>
        <th scope="row">{currencyLabel(row)}</th><td>{feeAmount(row)}</td><td>{numberLabel(row.sessions)}</td>
        <td>{numberLabel(row.fee_rows)}</td><td>{numberLabel(row.missing_fee_rows)}</td><td>{numberLabel(row.comparable_fee_rows)}</td>
      </tr>)}
    </Table>
    <p className="iq-method">The archive sums comparable, nonnegative recorded fees separately for each usable currency label. Fee records with missing or unusable currency remain in coverage counts. Interpreting operator revenue or profit requires additional accounting evidence.</p>
  </>;
}

export default function Sustainability() {
  const [station, setStation] = useState('');
  const indicators = useArchive(['environmental-indicators'], async signal => {
    const environmental = await read.sustainability(signal);
    const overview = await read.overview(signal);
    sameSnapshot(environmental, overview);
    return { environmental, overview };
  });
  const fees = useArchive(['recorded-fees'], read.recordedFees);
  const energy = useArchive(['sustainability-energy'], async signal => {
    const annual = await read.network('year', signal);
    const directory = await read.stations(signal);
    sameSnapshot(annual, directory);
    return { annual, directory };
  });
  const summary = indicators.data?.environmental.rows[0];
  const overview = indicators.data?.overview.rows[0];
  const annual = energy.data?.annual.rows ?? [];
  const directory = energy.data?.directory.rows ?? [];
  const named = directory.find(row => row.station_id === station);
  const leaders = [...directory].filter(row => row.station_id && row.total_energy_kwh !== null)
    .sort((a, b) => Number(b.total_energy_kwh) - Number(a.total_energy_kwh));
  const comparison = named ? [named, ...leaders.filter(row => row.station_id !== named.station_id).slice(0, 4)] : leaders.slice(0, 5);
  const compatible = !indicators.data || !energy.data || indicators.data.overview.content_id === energy.data.annual.content_id;
  const feeMatches = !indicators.data || !fees.data || indicators.data.overview.content_id === fees.data.content_id;

  return <>
    <section className="iq-environment" aria-label="Archive environmental totals">
      <div><p className="iq-kicker">Archive-wide evidence</p><h2>Delivered energy and source estimates</h2>
        <p>Environmental values are source-estimated savings. Independent emissions measurements are unavailable for this archive.</p></div>
      {indicators.isPending || indicators.isError ? <Status loading={indicators.isPending} error={indicators.error} retry={() => indicators.refetch()} />
        : !summary && !overview ? <Status /> : <dl className="iq-metrics">
          <Metric label="Delivered charging energy" value={detailLabel(overview?.total_energy_kwh)} note="kWh" />
          <Metric label="Source-estimated GHG savings" value={detailLabel(summary?.reported_ghg_savings_kg)} note="kg of reported GHG savings" />
          <Metric label="Source-estimated gasoline savings" value={detailLabel(summary?.reported_gasoline_savings_gallons)} note="US gallons" />
        </dl>}
    </section>
    <div className="iq-sustainability-primary">
      <Panel title="Recorded charging fees" note="Archive totals by recorded currency · each currency keeps its original units">
        {fees.isPending || fees.isError ? <Status loading={fees.isPending} error={fees.error} retry={() => fees.refetch()} />
          : !feeMatches ? <Status error={new Error('Fee records and environmental indicators belong to different snapshots. Refresh to compare.')} />
          : <RecordedFees rows={fees.data?.rows ?? []} />}
      </Panel>
      <Panel title="Environmental coverage" note="Session-level source fields across the full archive.">
        {summary ? <Table label="Environmental estimate coverage" columns={['Source field', 'Reported', 'Missing']}>
          <tr><th scope="row">GHG savings</th><td>{numberLabel(summary.reported_ghg_rows)}</td><td>{numberLabel(summary.missing_ghg_rows)}</td></tr>
          <tr><th scope="row">Gasoline savings</th><td>{numberLabel(summary.reported_gasoline_rows)}</td><td>{numberLabel(summary.missing_gasoline_rows)}</td></tr>
        </Table> : indicators.data && <Status />}
        {summary && <p className="iq-note">{numberLabel(summary.sessions)} archive sessions in scope.</p>}
        <p className="iq-method">Published savings and fee tables are archive-wide. The annual and device-level comparisons below cover delivered energy. Source estimates and currency totals have no equivalent period or device breakdown in the serving snapshot.</p>
      </Panel>
    </div>
    {energy.isPending || energy.isError ? <Status loading={energy.isPending} error={energy.error} retry={() => energy.refetch()} />
      : !compatible ? <Status error={new Error('Energy comparisons and archive totals belong to different snapshots. Refresh to compare.')} />
      : <div className="iq-two">
        <Panel title="Annual delivered energy" note="Energy assigned to each session’s start year. Archive boundary years may be partial.">
          <Chart label="Energy year" unit="kWh" kind="bar" labels={annual.map(row => row.period_start?.slice(0, 4) ?? '—')}
            series={[{ name: 'Delivered energy', color: '#2b6158', values: annual.map(row => measurement(row, 'energy')) }]} />
        </Panel>
        <Panel title="Device energy comparison" note="Archive-wide totals for device records. Compare an individual record with leading device totals.">
          <div className="iq-filters iq-compact-filters">
            <StationFilter stations={directory} value={station} change={setStation} allLabel="Highest-energy devices" />
          </div>
          {comparison.length ? <Table label="Device delivered energy" columns={['Device record', 'Delivered kWh', 'Observed dates']}>
            {comparison.map(row => <tr key={row.station_id} className={row === named ? 'iq-selected' : ''}>
              <th scope="row">{stationName(row)}<small title={row.station_id ?? undefined}>{stationKey(row)}</small></th>
              <td>{numberLabel(row.total_energy_kwh)}</td><td>{dateLabel(row.first_observed_date)}<small>through {dateLabel(row.last_observed_date)}</small></td>
            </tr>)}
          </Table> : <Status />}
          <Link className="iq-panel-link" to="/intelligence/stations">Explore device comparisons</Link>
        </Panel>
      </div>}
    <Coverage pages={[...(indicators.data ? [indicators.data.environmental, indicators.data.overview] : []),
      ...(fees.data && feeMatches ? [fees.data] : []), ...(energy.data && compatible ? [energy.data.annual, energy.data.directory] : []),
    ]} />
  </>;
}
