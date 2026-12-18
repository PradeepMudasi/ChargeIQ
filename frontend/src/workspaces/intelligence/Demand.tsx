import { useState } from 'react';
import { Chart, Coverage, DateFilter, MetricSwitch, Panel, StationFilter, Status } from './components';
import { dateLabel, groupDemand, hourLabel, measurement, metricName, read, sameSnapshot, useArchive, useDirectory, weekday, weekdays,
  type Dates, type DemandAmount, type DemandMetric } from './data';

type Grain = 'day' | 'month' | 'year';

export default function Demand() {
  const [station, setStation] = useState('');
  const [dates, setDates] = useState<Dates>({});
  const [grain, setGrain] = useState<Grain>('day');
  const [metric, setMetric] = useState<DemandMetric>('sessions');
  const directory = useDirectory();
  const filtered = Boolean(dates.date_from || dates.date_to);
  const published = !station && !filtered && grain !== 'day';
  const daily = useArchive(['daily', dates], signal => read.daily(dates, signal), !station && !published);
  const baseline = useArchive(['network', grain], signal => read.network(grain, signal), published);
  const monthly = useArchive(['monthly', station, dates], async signal => {
    const page = await read.monthly(station, dates, signal);
    if (directory.data) sameSnapshot(directory.data, page);
    return page;
  }, Boolean(station));
  const patterns = useArchive(['demand-patterns', station], async signal => {
    if (station) {
      const profile = await read.profile(station, 'all', signal);
      if (directory.data) sameSnapshot(directory.data, profile);
      const cells = profile.rows.map(row => ({ ...row, sessions: row.arrivals, total_energy_kwh: row.arrival_energy_kwh }));
      return { page: profile, hour: groupDemand(cells, row => row.hour === null ? null : hourLabel(row.hour)), weekday: groupDemand(cells, row => row.weekday === null ? null : weekdays[row.weekday - 1] ?? null) };
    }
    const hour = await read.hourly(signal);
    const profile = await read.profile('', 'all', signal);
    sameSnapshot(hour, profile);
    return {
      page: hour, extra: profile,
      hour: hour.rows.flatMap(row => row.start_hour === null ? [] : [{ ...row, label: hourLabel(row.start_hour) }]),
      weekday: groupDemand(profile.rows.map(row => ({ ...row, sessions: row.arrivals, total_energy_kwh: row.arrival_energy_kwh })),
        row => row.weekday === null ? null : weekdays[row.weekday - 1] ?? null),
    };
  });
  const query = station ? monthly : published ? baseline : daily;
  const observed: (DemandAmount & { label: string | null })[] | undefined = station ? monthly.data?.rows.map(row => ({ ...row, label: row.period_start }))
    : published ? baseline.data?.rows.map(row => ({ ...row, label: row.period_start }))
    : daily.data?.rows.map(row => ({ ...row, label: row.start_date }));
  const width = grain === 'year' ? 4 : grain === 'month' ? 7 : 10;
  const timeline = (grain === 'year' && station) || (!station && !published && grain !== 'day')
    ? groupDemand(observed ?? [], row => row.label?.slice(0, width) ?? null)
    : (observed ?? []).flatMap(row => row.label ? [{ ...row, label: row.label.slice(0, width) }] : []);
  const weekdaysInRange = !station && filtered
    ? groupDemand(daily.data?.rows ?? [], row => row.start_date ? weekdays[weekday(row.start_date)] ?? null : null)
    : patterns.data?.weekday;
  const matching = !query.data || !patterns.data || query.data.content_id === patterns.data.page.content_id;
  const unit = metric === 'sessions' ? 'sessions' : 'kWh';
  const tone = metric === 'sessions' ? '#2b6158' : '#524780';
  function chooseStation(next: string) {
    setStation(next);
    setDates({});
    setGrain(next ? 'month' : 'day');
  }

  return <>
    <div className="iq-filters">
      <StationFilter stations={directory.data?.rows ?? []} value={station} change={chooseStation} disabled={!directory.data} />
      <DateFilter key={station} month={Boolean(station)} value={dates} apply={setDates} />
      {directory.isError && <Status error={directory.error} retry={() => directory.refetch()} />}
    </div>
    <div className="iq-toolbar">
      <MetricSwitch value={metric} change={setMetric} />
      <div className="iq-switch" role="group" aria-label="Trend aggregation">
        {(['day', 'month', 'year'] as const).filter(value => !station || value !== 'day').map(value =>
          <button type="button" key={value} aria-pressed={value === grain} onClick={() => setGrain(value)}>{{ day: 'Daily', month: 'Monthly', year: 'Yearly' }[value]}</button>)}
      </div>
    </div>
    <Panel title={grain === 'day' ? 'Daily charging activity' : grain === 'month' ? 'Monthly charging activity' : 'Yearly charging activity'}
      note={station ? 'Station demand is published by month. The yearly view sums published months within the selection.'
        : filtered ? 'Trend and weekday totals use the selected Pacific calendar dates. Partial months and years retain only the selected days.'
          : 'Sessions are assigned to their Pacific calendar start date. Archive boundary periods may be partial.'}>
      {query.isPending || query.isError ? <Status loading={query.isPending} error={query.error} retry={() => query.refetch()} /> :
        <div className="iq-result" key={JSON.stringify([station, dates, grain])}>
          <Chart label="Charging activity" unit={unit} zoom labels={timeline.map(row => row.label)}
            times={timeline.map(row => Date.parse(row.label))} gap={(grain === 'day' ? 1 : grain === 'month' ? 32 : 367) * 86400000}
            series={[{ name: metricName(metric), color: tone, values: timeline.map(row => measurement(row, metric)) }]} />
          {timeline.length > 0 && <p className="iq-note">{timeline.length} observed {grain === 'day' ? 'days' : grain + 's'} · {timeline[0]?.label} – {timeline.at(-1)?.label}</p>}
        </div>}
      <p className="iq-method">Energy grouped by session start time assigns each session’s full delivered energy to its arrival bucket. These kWh totals describe session energy. Instantaneous electrical load is measured in kW.</p>
    </Panel>
    <div className="iq-two">
      <Panel title="Arrivals by hour" note="All observed dates for the selected device or network · Pacific clock time">
        {patterns.isPending || patterns.isError ? <Status loading={patterns.isPending} error={patterns.error} retry={() => patterns.refetch()} />
          : !matching ? <Status error={new Error('The pattern and trend snapshots differ. Refresh the page.')} /> :
          <Chart label="Hour of day" unit={unit} kind="bar" labels={Array.from({ length: 24 }, (_, hour) => hourLabel(hour))}
            series={[{ name: metricName(metric), color: tone, values: Array.from({ length: 24 }, (_, hour) => {
              const row = patterns.data?.hour.find(item => item.label === hourLabel(hour));
              return row ? measurement(row, metric) : null;
            }) }]} />}
      </Panel>
      <Panel title="Arrivals by weekday" note={!station && filtered ? 'Selected Pacific dates' : 'All observed dates for the selected device or network'}>
        {(!station && filtered ? daily.isPending || daily.isError : patterns.isPending || patterns.isError)
          ? <Status loading={!station && filtered ? daily.isPending : patterns.isPending} error={!station && filtered ? daily.error : patterns.error}
              retry={() => !station && filtered ? daily.refetch() : patterns.refetch()} />
          : !matching && (station || !filtered) ? <Status error={new Error('The pattern and trend snapshots differ. Refresh the page.')} />
          : <Chart label="Weekday" unit={unit} kind="bar" labels={weekdays}
            series={[{ name: metricName(metric), color: '#875938', values: weekdays.map(day => {
              const row = weekdaysInRange?.find(item => item.label === day);
              return row ? measurement(row, metric) : null;
            }) }]} />}
      </Panel>
    </div>
    {query.data && <Coverage pages={[query.data, ...(matching && patterns.data ? [patterns.data.page, ...(patterns.data.extra ? [patterns.data.extra] : [])] : [])]}>
      {station && <p>Device period coverage is shown in the trend. The directory observation dates are {dateLabel(directory.data?.rows.find(row => row.station_id === station)?.first_observed_date)} through {dateLabel(directory.data?.rows.find(row => row.station_id === station)?.last_observed_date)}.</p>}
    </Coverage>}
  </>;
}
