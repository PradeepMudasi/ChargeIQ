import { gsap } from 'gsap';
import { ArrowLeft } from 'lucide-react';
import { useLayoutEffect, useRef, type ReactNode, type RefObject } from 'react';
import { Link } from 'react-router-dom';
import { useReducedMotion } from '../scenes/motion';
import { cinematicTiming, type SceneId } from '../scenes/registry';

export function WorkspaceEntrance({ children, scene, lastScene, reducedMotion }: {
  children: ReactNode;
  scene: SceneId | undefined;
  lastScene: RefObject<SceneId | undefined>;
  reducedMotion: boolean;
}) {
  const enteringSection = useRef(lastScene.current !== scene);
  useLayoutEffect(() => {
    lastScene.current = scene;
    const main = document.getElementById('main');
    if (document.activeElement === document.body) main?.focus({ preventScroll: true });
    const heading = main?.querySelector('h1');
    if (!scene || reducedMotion || !enteringSection.current || !heading) return;
    const tween = gsap.from(heading, {
      opacity: 0.82, y: 6, duration: cinematicTiming.reveal, ease: 'power2.out', clearProps: 'opacity,transform',
    });
    return () => { tween.revert(); };
  }, [lastScene, reducedMotion, scene]);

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
