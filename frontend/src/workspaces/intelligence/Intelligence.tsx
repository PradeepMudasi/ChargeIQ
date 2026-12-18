import { ArrowLeft } from 'lucide-react';
import { useLayoutEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import { Navigation, type Workspace } from './components';
import Demand from './Demand';
import Occupancy from './Occupancy';
import Overview from './Overview';
import Stations from './Stations';
import './intelligence.css';

const views = { overview: Overview, demand: Demand, stations: Stations, occupancy: Occupancy };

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
      <Content />
    </div>
  </main>;
}
