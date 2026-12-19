import { lazy, Suspense, useLayoutEffect, useRef } from 'react';
import { Status } from '../intelligence/components';
import '../intelligence/intelligence.css';
import './engineering.css';

const Architecture = lazy(() => import('./Architecture'));
const Benchmarks = lazy(() => import('./Benchmarks'));
const DataModels = lazy(() => import('./DataModels'));

export type EngineeringView = 'architecture' | 'benchmarks' | 'data-models';
const views = { architecture: Architecture, benchmarks: Benchmarks, 'data-models': DataModels };

export default function Engineering({ view }: { view: EngineeringView }) {
  const main = useRef<HTMLElement>(null);
  useLayoutEffect(() => { main.current?.focus({ preventScroll: true }); }, []);
  const View = views[view];
  return <main id="main" aria-labelledby="workspace-title" tabIndex={-1} ref={main} className={'iq-workspace en-workspace en-' + view}>
    <div className="iq-entry">
      <Suspense fallback={<div className="en-reserved"><Status loading /></div>}><View /></Suspense>
    </div>
  </main>;
}
