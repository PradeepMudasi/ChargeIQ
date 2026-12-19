import { useMutation, useQuery } from '@tanstack/react-query';
import { CircleAlert, Route } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useLocation } from 'react-router-dom';
import { api } from '../../api/client';
import { JourneyResults } from './JourneyResults';
import { RecordedDiagram, RecordedJourney } from './RecordedTrip';
import { defaultJourney } from '../locations/cities';
import { TripConfiguration } from './TripConfiguration';
import { TripMap } from './TripMap';
import { defaultVehicles, editVehicle, planError, planJourney, transferredVehicle, validate,
  type Draft, type Errors, type Journey, type PlanRequest, type Preset, type Station } from './data';
import './trip-planner.css';

const noStations: Station[] = [];

type Result = { journey: Journey; start: string; end: string };

export default function TripPlanner() {
  const incoming = transferredVehicle(useLocation().state);
  const initialVehicle = incoming ?? defaultVehicles.compact;
  const { data: presets } = useQuery({
    queryKey: ['drive', 'vehicles'],
    queryFn: async ({ signal }) => (await api.GET('/drive/vehicles', { signal })).data,
    retry: false, staleTime: Infinity, networkMode: 'always',
  });
  const [draft, setDraft] = useState<Draft>(() => ({
    origin: defaultJourney[0], destination: defaultJourney[1], vehicle: editVehicle(initialVehicle),
    plugs: initialVehicle.compatible_connectors, maxStops: '4', corridor: '2',
  }));
  const [profile, setProfile] = useState<Preset | 'custom'>(incoming ? 'custom' : 'compact');
  const activeVehicle = profile === 'custom' ? undefined : presets?.[profile] ?? defaultVehicles[profile];
  const activeDraft = activeVehicle
    ? { ...draft, vehicle: editVehicle(activeVehicle), plugs: activeVehicle.compatible_connectors } : draft;
  const [collapsed, setCollapsed] = useState(() => !incoming && window.matchMedia('(max-width: 759px)').matches);
  const [errors, setErrors] = useState<Errors>({});
  const [failure, setFailure] = useState<ReturnType<typeof planError>>();
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<Result>();
  const [demo, setDemo] = useState(false);
  const [mobileView, setMobileView] = useState<'map' | 'journey'>('map');
  const [alternative, setAlternative] = useState(0);
  const [selected, setSelected] = useState<number | null>(null);
  const controller = useRef<AbortController | null>(null);
  const resultsPane = useRef<HTMLElement>(null);
  const mutation = useMutation({
    mutationKey: ['drive', 'itineraries'],
    mutationFn: ({ payload, signal }: { payload: PlanRequest; signal: AbortSignal }) => planJourney(payload, signal),
    retry: false, networkMode: 'always',
  });
  useEffect(() => () => {
    const request = controller.current;
    controller.current = null;
    request?.abort();
  }, []);
  useEffect(() => {
    if (demo || result || failure) {
      resultsPane.current?.focus({ preventScroll: true });
    }
  }, [demo, result, failure]);

  function chooseProfile(next: typeof profile) {
    setProfile(next);
    if (next === 'custom') setDraft(activeDraft);
  }

  function show(next: Result) {
    setResult(next);
    setAlternative(0);
    setSelected(null);
    setCollapsed(true);
    setMobileView('journey');
  }

  function cancel() {
    controller.current?.abort();
    controller.current = null;
    setPending(false);
    mutation.reset();
  }

  function openDemo() {
    cancel();
    setFailure(undefined);
    setErrors({});
    setResult(undefined);
    setDemo(true);
    setCollapsed(true);
    setMobileView('journey');
  }

  function changeConfiguration(next: boolean) {
    setCollapsed(next);
    if (!next && demo) {
      setDemo(false);
      setMobileView('map');
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (controller.current) return;
    const checked = validate(activeDraft);
    setErrors(checked.errors);
    if (!checked.payload) return;

    const request = new AbortController();
    controller.current = request;
    setPending(true);
    setDemo(false);
    setFailure(undefined);
    setResult(undefined);
    setSelected(null);
    try {
      const journey = await mutation.mutateAsync({ payload: checked.payload, signal: request.signal });
      if (controller.current === request) {
        show({ journey, start: draft.origin.trim(), end: draft.destination.trim() });
      }
    } catch (error) {
      if (controller.current === request && !request.signal.aborted) {
        setFailure(planError(error));
        setCollapsed(true);
        setMobileView('journey');
      }
    } finally {
      if (controller.current === request) {
        controller.current = null;
        setPending(false);
      }
    }
  }

  const data = result?.journey.data;
  const itinerary = data?.plan.itineraries[alternative];
  const reference = !itinerary && Boolean(data?.plan.reference_route);
  const geometry = itinerary ? itinerary.geometry : data?.plan.reference_route?.geometry;
  const candidates = data?.charging_candidates ?? data?.charging_stations ?? noStations;
  const selectionName = candidates.find((station) => station.station_id === selected)?.name;

  return <main id="main" aria-labelledby="workspace-title" className="trip-workspace" tabIndex={-1} data-view={mobileView}
    data-demo={demo} data-outcome={Boolean(demo || result || failure)}>
    <TripConfiguration draft={activeDraft} setDraft={setDraft} profile={profile} chooseProfile={chooseProfile}
      markCustom={() => setProfile('custom')} errors={errors} pending={pending}
      onSubmit={submit} onCancel={cancel} onDemo={openDemo} demo={demo} collapsed={collapsed} setCollapsed={changeConfiguration} />
    {(demo || result || failure) && <div className="trip-mobile-views" role="group" aria-label="Journey view">
      <button type="button" aria-pressed={mobileView === 'journey'} onClick={() => setMobileView('journey')}>Journey</button>
      <button type="button" aria-pressed={mobileView === 'map'} onClick={() => setMobileView('map')}>{demo ? 'Route diagram' : 'Map'}</button>
    </div>}
    <div className="trip-stage">
      {demo ? <RecordedDiagram onInputs={() => {
        setMobileView('journey');
        requestAnimationFrame(() => {
          const inputs = resultsPane.current?.querySelector<HTMLDetailsElement>('#recorded-assumptions');
          if (!inputs) return;
          inputs.open = true;
          inputs.querySelector('summary')?.focus();
        });
      }} /> : <TripMap geometry={geometry} endpoints={data?.plan.endpoints ?? null}
        itinerary={itinerary} candidates={candidates} selected={selected}
        routingAttribution={itinerary?.routing_attribution ?? data?.plan.reference_route?.attribution}
        onSelect={(id) => setSelected((current) => current === id ? null : id)} reference={reference} />}
    </div>
    <aside className="trip-results" ref={resultsPane} tabIndex={-1} aria-label="Journey results" data-has-result={Boolean(result)}>
      {demo ? <RecordedJourney /> : result ? <JourneyResults journey={result.journey} itinerary={itinerary} selected={selected} select={setSelected}
        alternative={alternative} setAlternative={(index) => { setAlternative(index); setSelected(null); }}
        start={result.start} end={result.end} />
        : failure ? <div className="trip-empty trip-request-error" role="alert">
          <CircleAlert size={21} aria-hidden="true" /><h2>{failure.title}</h2><p>{failure.message}</p>
          <button type="button" onClick={openDemo}>Open offline demonstration</button>
        </div> : <div className="trip-empty">
          <Route size={21} aria-hidden="true" /><h2>{pending ? 'Planning your journey' : 'Journey preview'}</h2>
          <p>{pending ? 'Checking road routing and charging needs.' : 'Plan a trip to see its route, battery use and charging stops.'}</p>
        </div>}
    </aside>
    <p className="sr-only" role="status">{demo ? 'Recorded offline example loaded' : result
      ? selectionName ? `Selected ${selectionName}` : `Journey result: ${data?.plan.status.replaceAll('_', ' ')}`
      : pending ? 'Planning your journey' : ''}</p>
  </main>;
}
