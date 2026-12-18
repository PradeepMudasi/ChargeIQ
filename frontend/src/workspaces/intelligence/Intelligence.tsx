import { ArrowLeft } from 'lucide-react';
import { lazy, Suspense, useLayoutEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import { Navigation, Status, type Workspace } from './components';
import Demand from './Demand';
import Occupancy from './Occupancy';
import Overview from './Overview';
import Stations from './Stations';
import './intelligence.css';
import './advanced.css';
import './planning/planning.css';

const Forecasting = lazy(() => import('./Forecasting'));
const NetworkEvolution = lazy(() => import('./NetworkEvolution'));
const Anomalies = lazy(() => import('./Anomalies'));
const Sustainability = lazy(() => import('./Sustainability'));
const Infrastructure = lazy(() => import('./planning/Infrastructure'));
const Simulator = lazy(() => import('./planning/Simulator'));
const Reports = lazy(() => import('./planning/Reports'));

const views = {
  overview: Overview, demand: Demand, stations: Stations, occupancy: Occupancy,
  forecasting: Forecasting, network: NetworkEvolution, anomalies: Anomalies, sustainability: Sustainability,
  infrastructure: Infrastructure, simulator: Simulator, reports: Reports,
};

export default function Intelligence({ view, title, description }: { view: Workspace; title: string; description: string }) {
  const Content = views[view];
  const main = useRef<HTMLElement>(null);
  useLayoutEffect(() => { main.current?.focus({ preventScroll: true }); }, []);
  return <main ref={main} id="main" tabIndex={-1} className={'iq-workspace iq-' + view}>
    <div className="iq-top">
      <Link to="/" className="return-link"><ArrowLeft size={15} aria-hidden="true" /> Home</Link>
      <Navigation />
    </div>
    <div className="iq-entry">
      <header className="iq-heading"><div><p className="iq-kicker">ChargeIQ Intelligence</p><h1>{title}</h1></div><p>{description}</p></header>
      <Suspense fallback={<Status loading />}><Content /></Suspense>
    </div>
  </main>;
}
