import { ArrowUpRight, ChevronDown, Compass, Gauge, Layers3, RotateCcw, SkipForward, Zap } from 'lucide-react';
import { lazy, Suspense, useCallback, useLayoutEffect, useRef, useState, type CSSProperties } from 'react';
import { Link, matchPath, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { FeatureShell } from './layouts/CinematicShell';
import { featureGroups, features, type Feature } from './routes';
import { SceneEngine } from './scenes/SceneEngine';
import { useReducedMotion } from './scenes/motion';
import type { Workspace } from './workspaces/intelligence/components';
import type { EngineeringView } from './workspaces/engineering/Engineering';
import { PlanningProvider } from './workspaces/intelligence/planning/session';

const MapWorkspace = lazy(() => import('./workspaces/MapWorkspace'));
const StationExplorer = lazy(() => import('./workspaces/stations/StationExplorer'));
const TripPlanner = lazy(() => import('./workspaces/trips/TripPlanner'));
const VehicleCalculator = lazy(() => import('./workspaces/vehicles/VehicleCalculator'));
const Intelligence = lazy(() => import('./workspaces/intelligence/Intelligence'));
const Engineering = lazy(() => import('./workspaces/engineering/Engineering'));
const engineeringPaths: Partial<Record<string, EngineeringView>> = {
  '/engineering/architecture': 'architecture', '/engineering/benchmarks': 'benchmarks', '/engineering/data-models': 'data-models',
};
const intelligencePaths: Record<string, Workspace> = {
  '/intelligence/overview': 'overview', '/intelligence/demand': 'demand',
  '/intelligence/stations': 'stations', '/intelligence/occupancy': 'occupancy',
  '/intelligence/forecasting': 'forecasting', '/intelligence/network': 'network',
  '/intelligence/anomalies': 'anomalies', '/intelligence/sustainability': 'sustainability',
  '/intelligence/infrastructure': 'infrastructure', '/intelligence/simulator': 'simulator', '/intelligence/reports': 'reports',
};
const introKey = 'chargeiq.home-intro-seen';
let seenInMemory = false;

function introSeen() {
  try {
    return seenInMemory || sessionStorage.getItem(introKey) === 'true';
  } catch {
    return seenInMemory;
  }
}

function rememberIntro() {
  seenInMemory = true;
  try {
    sessionStorage.setItem(introKey, 'true');
  } catch {
    // Storage may be disabled. The in-memory flag covers this visit.
  }
}

function FeatureLinks({ items }: { items: Feature[] }) {
  return (
    <ul className="feature-links">
      {items.map(({ path, title }) => (
        <li key={path}><Link to={path}>{title}<ArrowUpRight size={15} aria-hidden="true" /></Link></li>
      ))}
    </ul>
  );
}

const groupIcons = [Compass, Gauge, Layers3];
const navigationReveals = [[0.50, 0.60], [0.55, 0.65], [0.60, 0.70]] as const;
const revealComplete = 0.70;

function playbackReveal(progress: number, start: number, end: number) {
  if (progress >= end) return {};
  const fraction = Math.max(0, (progress - start) / (end - start));
  const eased = fraction * fraction * (3 - 2 * fraction);
  return {
    inert: true,
    style: {
      visibility: fraction === 0 ? 'hidden' : undefined,
      opacity: eased,
      translate: `0 ${(1 - eased) * 6}px`,
    } satisfies CSSProperties,
  };
}

function HomeNavigation({ progress }: { progress: number }) {
  return (
    <nav className="feature-nav" aria-label="ChargeIQ features">
      {featureGroups.map(({ title, primary, additional }, index) => {
        const Icon = groupIcons[index]!;
        const [start, end] = navigationReveals[index]!;
        return (
          <section key={title} aria-labelledby={`group-${title}`} {...playbackReveal(progress, start, end)}>
            <h2 id={`group-${title}`}><Icon size={17} aria-hidden="true" />{title}</h2>
            <FeatureLinks items={primary} />
            {additional && (
              <details className="more-features">
                <summary>More intelligence<ChevronDown size={15} aria-hidden="true" /></summary>
                <FeatureLinks items={additional} />
              </details>
            )}
          </section>
        );
      })}
    </nav>
  );
}

function Home({ progress }: { progress: number }) {
  return (
    <main id="main" tabIndex={-1} className="home">
      <div className="home-copy">
        <p className="eyebrow"><span /> EV mobility &amp; energy intelligence</p>
        <h1>Electric<br /><em>by design.</em></h1>
        <p className="home-description">Plan electric journeys. Understand charging demand. Design the next generation of infrastructure.</p>
      </div>
      <div className="home-navigation"><HomeNavigation progress={progress} /></div>
      {progress < navigationReveals[0][0] && (
        <p className="intro-caption" role="status">Charging station construction</p>
      )}
    </main>
  );
}

type Intro = { playing: boolean; requested: boolean; run: number; progress: number };

export default function App() {
  const location = useLocation();
  const reduced = useReducedMotion();
  const home = location.pathname === '/';
  const feature = features.find(({ path }) => matchPath(path, location.pathname));
  const workspace = Boolean(feature?.workspace) || location.pathname === '/intelligence/revenue';
  const [intro, setIntro] = useState<Intro>(() => {
    const playing = home && !reduced && !introSeen();
    return { playing, requested: playing, run: 0, progress: 0 };
  });

  const settle = useCallback(() => {
    rememberIntro();
    setIntro((current) => ({ ...current, playing: false }));
  }, []);

  const updateProgress = useCallback((progress: number) => {
    const next = Math.min(progress, revealComplete);
    setIntro((current) => current.playing && next > current.progress
      ? { ...current, progress: next }
      : current);
  }, []);

  const wasHome = useRef(home);
  useLayoutEffect(() => {
    const returningHome = home && !wasHome.current;
    const leavingHome = !home && wasHome.current;
    wasHome.current = home;
    if ((home && reduced) || leavingHome) {
      rememberIntro();
      setIntro((current) => current.requested ? { ...current, playing: false, requested: false } : current);
    } else if (returningHome && !introSeen()) {
      setIntro((current) => ({ playing: true, requested: true, run: current.run + 1, progress: 0 }));
    }
  }, [home, reduced]);

  const previousPath = useRef(location.pathname);
  useLayoutEffect(() => {
    document.title = home ? 'ChargeIQ · EV mobility and energy intelligence' : `${feature?.title ?? 'Page unavailable'} · ChargeIQ`;
    if (previousPath.current === location.pathname) return;
    previousPath.current = location.pathname;
    window.scrollTo(0, 0);
    document.getElementById('main')?.focus({ preventScroll: true });
  }, [feature, home, location.pathname]);

  const playing = home && !reduced && intro.playing;
  const progress = playing ? intro.progress : 1;
  const toggleIntro = () => {
    if (playing) {
      rememberIntro();
      setIntro((current) => ({ ...current, playing: false, requested: false }));
    } else {
      setIntro((current) => ({ playing: true, requested: true, run: current.run + 1, progress: 0 }));
      window.scrollTo(0, 0);
    }
  };

  return (
    <div className={`app ${home ? 'app-home' : ''} ${workspace ? 'app-workspace' : ''}`}>
      {!workspace && (
        <SceneEngine key={intro.run} id="home" startVideo={home && intro.requested}
          reducedMotion={reduced} onSettle={settle} onProgress={updateProgress} />
      )}
      {!workspace && <div className="scene-shade" aria-hidden="true" />}
      <a className="skip-link" href="#main">Skip to content</a>
      <header className="site-header">
        <Link to="/" className="wordmark" aria-label="ChargeIQ home">
          <span className="wordmark-icon"><Zap size={19} fill="currentColor" aria-hidden="true" /></span>
          <span>Charge<span>IQ</span></span>
        </Link>
        {home && !reduced && (
          <button className="scene-control" type="button" onClick={toggleIntro}>
            {playing ? <SkipForward size={16} aria-hidden="true" /> : <RotateCcw size={16} aria-hidden="true" />}
            {playing ? 'Skip intro' : 'Replay scene'}
          </button>
        )}
      </header>
      <PlanningProvider><Routes>
        <Route index element={<Home progress={progress} />} />
        {features.map((item) => (
          <Route key={item.path} path={item.path} element={item.workspace
            ? <Suspense fallback={<main id="main" tabIndex={-1} className="workspace-main">Loading workspace…</main>}>
                {item.path === '/drive/stations' ? <StationExplorer />
                  : item.path === '/drive/trips' ? <TripPlanner />
                    : item.path === '/drive/vehicle-calculator' ? <VehicleCalculator />
                      : intelligencePaths[item.path] ? <Intelligence key={item.path} view={intelligencePaths[item.path]!} {...item} />
                        : engineeringPaths[item.path] ? <Engineering key={item.path} view={engineeringPaths[item.path]!} {...item} />
                          : <MapWorkspace key={item.path} {...item} />}
              </Suspense>
            : <FeatureShell key={item.path} {...item} />} />
        ))}
        <Route path="/intelligence/revenue" element={<Navigate to="/intelligence/sustainability" replace />} />
        <Route path="*" element={<FeatureShell group="ChargeIQ" title="Page unavailable" description="Return home to explore ChargeIQ." />} />
      </Routes></PlanningProvider>
    </div>
  );
}
