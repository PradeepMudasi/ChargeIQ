import { ArrowUpRight, ChevronDown, Compass, Gauge, Layers3, RotateCcw, SkipForward, Zap } from 'lucide-react';
import { gsap } from 'gsap';
import { lazy, Suspense, useCallback, useLayoutEffect, useRef, useState } from 'react';
import { Link, matchPath, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { FeatureShell, WorkspaceEntrance } from './layouts/CinematicShell';
import { featureGroups, features, type Feature } from './routes';
import { SceneEngine } from './scenes/SceneEngine';
import { useReducedMotion } from './scenes/motion';
import { cinematicTiming, prepareScene, sections, type SceneId } from './scenes/registry';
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
function HomeNavigation() {
  return (
    <nav className="feature-nav" aria-label="ChargeIQ features">
      {featureGroups.map(({ title, primary, additional }, index) => {
        const Icon = groupIcons[index]!;
        return (
          <section key={title} aria-labelledby={`group-${title}`}
            onPointerEnter={() => prepareScene(sections[index]!.id)}
            onFocus={() => prepareScene(sections[index]!.id)}>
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

function Home() {
  return (
    <main id="main" tabIndex={-1} className="home">
      <div className="home-copy" data-scene-reveal>
        <p className="eyebrow"><span /> EV mobility &amp; energy intelligence</p>
        <h1>Electric<br /><em>by design.</em></h1>
        <p className="home-description">Plan electric journeys. Understand charging demand. Design the next generation of infrastructure.</p>
      </div>
      <div className="home-navigation" data-scene-reveal><HomeNavigation /></div>
    </main>
  );
}

type Intro = { playing: boolean; run: number | null };

export default function App() {
  const location = useLocation();
  const reduced = useReducedMotion();
  const home = location.pathname === '/';
  const section = sections.find(({ id }) => location.pathname.startsWith(`/${id}/`));
  const scene = home ? 'home' : section?.id;
  const compactHeader = location.pathname === '/drive/stations' || location.pathname === '/intelligence/geography';
  const feature = features.find(({ path }) => matchPath(path, location.pathname));
  const workspace = Boolean(feature?.workspace) || location.pathname === '/intelligence/revenue';
  const [intro, setIntro] = useState<Intro>(() => {
    const playing = home && !reduced && !introSeen();
    return { playing, run: playing ? 0 : null };
  });
  const run = useRef(0);
  const app = useRef<HTMLDivElement>(null);
  const lastWorkspaceScene = useRef<SceneId | undefined>(undefined);
  const settle = useCallback(() => {
    setIntro((current) => ({ ...current, playing: false }));
  }, []);

  const wasHome = useRef(home);
  useLayoutEffect(() => {
    const returningHome = home && !wasHome.current;
    const leavingHome = !home && wasHome.current;
    wasHome.current = home;
    if (returningHome && !reduced && !introSeen()) {
      setIntro({ playing: true, run: ++run.current });
    }
    if (home) {
      rememberIntro();
      lastWorkspaceScene.current = undefined;
    }
    if ((home && reduced) || leavingHome) setIntro({ playing: false, run: null });
  }, [home, reduced]);

  useLayoutEffect(() => {
    if (!scene || reduced || !app.current) return;
    const context = gsap.context(() => {
      gsap.from('[data-scene-reveal]', {
        opacity: 0.82, y: 6, duration: cinematicTiming.reveal, stagger: 0.07,
        ease: 'power2.out', clearProps: 'opacity,transform',
      });
    }, app.current);
    return () => context.revert();
  }, [reduced, scene]);

  const previousPath = useRef(location.pathname);
  useLayoutEffect(() => {
    document.title = home ? 'ChargeIQ · EV mobility and energy intelligence' : `${feature?.title ?? 'Page unavailable'} · ChargeIQ`;
    if (previousPath.current === location.pathname) return;
    previousPath.current = location.pathname;
    window.scrollTo(0, 0);
    document.getElementById('main')?.focus({ preventScroll: true });
  }, [feature, home, location.pathname]);

  const playing = home && !reduced && intro.playing;
  const toggleIntro = () => {
    if (playing) {
      setIntro({ playing: false, run: null });
    } else {
      setIntro({ playing: true, run: ++run.current });
      window.scrollTo(0, 0);
    }
  };

  return (
    <div ref={app} className={`app ${home ? 'app-home' : ''} ${workspace ? 'app-workspace' : ''}`}
      data-section={scene} data-compact-header={compactHeader || undefined}>
      <a className="skip-link" href="#main">Skip to content</a>
      <header className="site-header">
        {scene && <SceneEngine id={scene} videoRun={home ? intro.run : null} reducedMotion={reduced} onSettle={settle} />}
        <Link to="/" className="wordmark" aria-label="ChargeIQ home"
          onPointerEnter={home ? undefined : () => prepareScene('home')}
          onFocus={home ? undefined : () => prepareScene('home')}>
          <span className="wordmark-icon"><Zap size={19} fill="currentColor" aria-hidden="true" /></span>
          <span>Charge<span>IQ</span></span>
        </Link>
        {section && (
          <nav className="section-nav" aria-label="ChargeIQ sections" data-scene-reveal>
            {sections.map(({ id, label, path }) => (
              <Link key={id} to={path} aria-current={id === section.id ? 'true' : undefined}
                onPointerEnter={id === section.id ? undefined : () => prepareScene(id)}
                onFocus={id === section.id ? undefined : () => prepareScene(id)}>{label}</Link>
            ))}
          </nav>
        )}
        {(scene === 'intelligence' || scene === 'engineering') && !compactHeader && (
          <span className="scene-credit">Illustrative image</span>
        )}
        {home && !reduced && (
          <button className="scene-control" type="button" onClick={toggleIntro}>
            {playing ? <SkipForward size={16} aria-hidden="true" /> : <RotateCcw size={16} aria-hidden="true" />}
            {playing ? 'Skip intro' : 'Replay scene'}
          </button>
        )}
      </header>
      <PlanningProvider><Routes>
        <Route index element={<Home />} />
        {features.map((item) => (
          <Route key={item.path} path={item.path} element={item.workspace
            ? <Suspense fallback={<main id="main" tabIndex={-1} className="workspace-main">Loading workspace…</main>}>
                <WorkspaceEntrance key={item.path} scene={section?.id} lastScene={lastWorkspaceScene} reducedMotion={reduced}>
                  {item.path === '/drive/stations' ? <StationExplorer />
                    : item.path === '/drive/trips' ? <TripPlanner />
                      : item.path === '/drive/vehicle-calculator' ? <VehicleCalculator />
                        : intelligencePaths[item.path] ? <Intelligence key={item.path} view={intelligencePaths[item.path]!} {...item} />
                          : engineeringPaths[item.path] ? <Engineering key={item.path} view={engineeringPaths[item.path]!} {...item} />
                            : <MapWorkspace key={item.path} {...item} />}
                </WorkspaceEntrance>
              </Suspense>
            : <FeatureShell key={item.path} {...item} />} />
        ))}
        <Route path="/intelligence/revenue" element={<Navigate to="/intelligence/sustainability" replace />} />
        <Route path="*" element={<FeatureShell group="ChargeIQ" title="Page unavailable" description="Return home to explore ChargeIQ." />} />
      </Routes></PlanningProvider>
    </div>
  );
}
