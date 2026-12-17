import { gsap } from 'gsap';
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react';
import { assetUrl, scenes, type Scene, type SceneId } from './registry';

type Playback = 'static' | 'playing' | 'finished';
type Poster = 'loading' | 'ready' | 'missing';
const playbackTimeoutMs = 8000;

export function SceneEngine({ id, startVideo, reducedMotion, onSettle, onProgress }: {
  id: SceneId;
  startVideo: boolean;
  reducedMotion: boolean;
  onSettle: () => void;
  onProgress?: (progress: number) => void;
}) {
  const scene: Scene = scenes[id];
  const video = useRef<HTMLVideoElement>(null);
  const layer = useRef<HTMLDivElement>(null);
  const [poster, setPoster] = useState<Poster>('loading');
  const [playback, setPlayback] = useState<Playback>('static');
  const wantsVideo = startVideo && !reducedMotion && Boolean(scene.video);
  const finish = useCallback((keepFrame: boolean) => {
    setPlayback(keepFrame ? 'finished' : 'static');
    onSettle();
  }, [onSettle]);

  useEffect(() => {
    const element = video.current;
    if (!wantsVideo || !element) {
      setPlayback('static');
      if (startVideo && !reducedMotion) onSettle();
      return;
    }

    let active = true;
    let lastTime = 0;
    let watchdog: ReturnType<typeof setTimeout>;
    let frame = 0;
    const settle = (keepFrame: boolean) => {
      if (!active) return;
      active = false;
      clearTimeout(watchdog);
      cancelAnimationFrame(frame);
      if (!keepFrame) element.pause();
      finish(keepFrame);
    };
    const fail = () => settle(false);
    const ended = () => settle(true);
    const stall = () => {
      if (!active) return;
      clearTimeout(watchdog);
      watchdog = setTimeout(fail, playbackTimeoutMs);
    };
    const progress = () => {
      if (element.currentTime > lastTime) clearTimeout(watchdog);
      lastTime = element.currentTime;
    };
    const reportProgress = () => {
      const { currentTime, duration } = element;
      if (Number.isFinite(duration) && duration > 0) {
        onProgress?.(Math.min(1, currentTime / duration));
      }
      frame = requestAnimationFrame(reportProgress);
    };

    setPlayback('playing');
    element.muted = true;
    element.addEventListener('timeupdate', progress);
    element.addEventListener('waiting', stall);
    element.addEventListener('stalled', stall);
    element.addEventListener('error', fail);
    element.addEventListener('ended', ended);
    stall();
    if (onProgress) frame = requestAnimationFrame(reportProgress);
    try {
      element.play()?.catch(fail);
    } catch {
      fail();
    }

    return () => {
      active = false;
      clearTimeout(watchdog);
      cancelAnimationFrame(frame);
      element.removeEventListener('timeupdate', progress);
      element.removeEventListener('waiting', stall);
      element.removeEventListener('stalled', stall);
      element.removeEventListener('error', fail);
      element.removeEventListener('ended', ended);
      element.pause();
    };
  }, [finish, onProgress, onSettle, reducedMotion, startVideo, wantsVideo]);

  const showingVideo = wantsVideo && (playback === 'playing' || playback === 'finished');
  const showPoster = poster === 'ready' && (!showingVideo || playback === 'finished');

  useLayoutEffect(() => {
    if (!layer.current || reducedMotion || !showPoster || !showingVideo) return;
    const tween = gsap.fromTo(layer.current, { opacity: 0 }, {
      opacity: 1, duration: scene.fadeSeconds, ease: 'power1.inOut', clearProps: 'opacity',
    });
    return () => { tween.revert(); };
  }, [reducedMotion, scene.fadeSeconds, showPoster, showingVideo]);

  return (
    <div className="scene" aria-hidden="true" style={{
      '--scene-position': scene.position.desktop,
      '--scene-position-mobile': scene.position.mobile,
    } as CSSProperties}>
      {wantsVideo && (
        <video ref={video} src={assetUrl(scene.video!)} muted playsInline preload={scene.preload}
          data-playback={playback} className={showingVideo ? '' : 'scene-hidden'} />
      )}
      <div ref={layer} className={`scene-poster ${showPoster ? '' : 'scene-hidden'}`}>
        <img src={assetUrl(scene.image)} alt="" decoding="async" onLoad={(event) => {
          event.currentTarget.decode().then(() => setPoster('ready'), () => setPoster('missing'));
        }} onError={() => setPoster('missing')} />
      </div>
    </div>
  );
}
