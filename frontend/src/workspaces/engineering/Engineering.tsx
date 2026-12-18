import { ArrowLeft } from 'lucide-react';
import { lazy, Suspense, useLayoutEffect, useRef } from 'react';
import { Link, NavLink } from 'react-router-dom';
import { Status } from '../intelligence/components';
import '../intelligence/intelligence.css';
import './engineering.css';

const Architecture = lazy(() => import('./Architecture'));
const Benchmarks = lazy(() => import('./Benchmarks'));
const DataModels = lazy(() => import('./DataModels'));

const tabs = [
  { id: 'architecture', label: 'System architecture' },
  { id: 'benchmarks', label: 'Benchmarks' },
  { id: 'data-models', label: 'Data and models' },
] as const;
export type EngineeringView = typeof tabs[number]['id'];
const views = { architecture: Architecture, benchmarks: Benchmarks, 'data-models': DataModels };

export default function Engineering({ view, title, description }: { view: EngineeringView; title: string; description: string }) {
  const main = useRef<HTMLElement>(null);
  useLayoutEffect(() => { main.current?.focus({ preventScroll: true }); }, []);
  const View = views[view];
  return <main id="main" tabIndex={-1} ref={main} className={'iq-workspace en-workspace en-' + view}>
    <div className="iq-top en-top">
      <Link to="/" className="return-link"><ArrowLeft size={15} aria-hidden="true" /> Home</Link>
      <nav className="en-nav" aria-label="Engineering workspaces">
        {tabs.map(tab => <NavLink key={tab.id} to={'/engineering/' + tab.id}>{tab.label}</NavLink>)}
      </nav>
    </div>
    <div className="iq-entry">
      <header className="en-heading">
        <div><p className="iq-kicker">ChargeIQ Engineering</p><h1>{title}</h1></div><p>{description}</p>
      </header>
      <Suspense fallback={<div className="en-reserved"><Status loading /></div>}><View /></Suspense>
    </div>
  </main>;
}
