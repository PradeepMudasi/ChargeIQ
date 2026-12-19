import { gsap } from 'gsap';
import { ArrowLeft, ChevronDown } from 'lucide-react';
import { useId, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { Link, NavLink } from 'react-router-dom';
import { features } from '../routes';
import { useReducedMotion } from '../scenes/motion';
import { cinematicTiming, type SceneId } from '../scenes/registry';

const sectionOrder = {
  drive: ['stations', 'trips', 'vehicle-calculator'],
  intelligence: ['overview', 'demand', 'stations', 'occupancy', 'forecasting', 'network', 'anomalies',
    'sustainability', 'infrastructure', 'simulator', 'reports'],
  engineering: ['architecture', 'benchmarks', 'data-models'],
} as const;

const shortTitles: Record<string, string> = { occupancy: 'Occupancy', anomalies: 'Anomalies', sustainability: 'Sustainability' };

export function SectionNavigation({ id, label }: { id: keyof typeof sectionOrder; label: string }) {
  const [open, setOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const navigation = useId();

  return <div className="workspace-navigation" data-open={open} onKeyDown={event => {
    if (event.key === 'Escape' && open) {
      setOpen(false);
      toggle.current?.focus();
    }
  }}>
    <Link className="workspace-home" to="/" aria-label="Return to Home"><ArrowLeft size={15} aria-hidden="true" />Home</Link>
    <button ref={toggle} className="workspace-menu" type="button" aria-controls={navigation}
      aria-expanded={open} onClick={() => setOpen(!open)}>
      {label}<ChevronDown size={15} aria-hidden="true" />
    </button>
    <nav id={navigation} aria-label={label + ' workspaces'} className="section-nav">
      {sectionOrder[id].map(slug => {
        const path = `/${id}/${slug}`;
        const feature = features.find(item => item.path === path)!;
        return <NavLink end key={path} to={path} onClick={() => setOpen(false)}>{shortTitles[slug] ?? feature.title}</NavLink>;
      })}
    </nav>
  </div>;
}

export function WorkspaceEntrance({ children, scene, lastScene, reducedMotion, cinematicOpening }: {
  children: ReactNode;
  scene: SceneId | undefined;
  lastScene: RefObject<SceneId | undefined>;
  reducedMotion: boolean;
  cinematicOpening: boolean;
}) {
  const enteringSection = useRef(lastScene.current !== scene);
  useLayoutEffect(() => {
    lastScene.current = scene;
    const main = document.getElementById('main');
    if (document.activeElement === document.body) main?.focus({ preventScroll: true });
    const heading = document.getElementById('workspace-title') ?? main?.querySelector('h1');
    if (reducedMotion || !scene || !enteringSection.current || !heading) return;
    if (cinematicOpening && main) {
      const title = heading.closest('.workspace-masthead');
      const entrance = gsap.timeline({ defaults: { ease: 'power2.out', clearProps: 'opacity,transform' } });
      if (title) entrance.from(title.querySelectorAll('h1, .masthead-description'), {
        opacity: 0.86, y: 7, duration: cinematicTiming.reveal, stagger: 0.06,
      }, 0);
      entrance.from(main, { opacity: 0.78, y: 10, duration: cinematicTiming.workspaceReveal }, 0);
      return () => { entrance.revert(); };
    }
    const tween = gsap.from(heading, {
      opacity: 0.82, y: 6, duration: cinematicTiming.reveal, ease: 'power2.out', clearProps: 'opacity,transform',
    });
    return () => { tween.revert(); };
  }, [lastScene, reducedMotion, scene, cinematicOpening]);

  return children;
}

export function Reveal({ children, className, immediate }: {
  children: ReactNode;
  className?: string;
  immediate?: boolean;
}) {
  const element = useRef<HTMLDivElement>(null);
  const reduced = useReducedMotion();

  useLayoutEffect(() => {
    if (immediate || reduced) return;
    const animation = gsap.fromTo(element.current, { opacity: 0, y: 9 }, {
      opacity: 1, y: 0, duration: 0.42, ease: 'power2.out', clearProps: 'opacity,transform',
    });
    return () => { animation.revert(); };
  }, [immediate, reduced]);

  return <div ref={element} className={className}>{children}</div>;
}

export function FeatureShell({ group, title, description, workspace }: {
  group: string;
  title: string;
  description: string;
  workspace?: boolean;
}) {
  return (
    <main id="main" tabIndex={-1} className={workspace ? 'workspace-main' : 'feature-main'}>
      <Reveal className={workspace ? 'workspace-content' : 'feature-content'}>
        <Link className="return-link" to="/"><ArrowLeft size={16} aria-hidden="true" /> Home</Link>
        <p className="eyebrow">{group}</p>
        <h1>{title}</h1>
        <p>{description}</p>
        <p className="shell-status">{workspace ? 'Map workspace in development' : 'Feature in development'}</p>
      </Reveal>
    </main>
  );
}
