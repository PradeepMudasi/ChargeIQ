import { gsap } from 'gsap';
import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react';
import { assetUrl, cinematicTiming, sceneImage, scenes, type SceneId } from './registry';

type ImageStatus = 'loading' | 'ready' | 'missing';
type Playback = 'starting' | 'playing' | 'ended' | 'failed';

function HomeVideo({ posterReady, onSettle, onProgress }: { posterReady: boolean; onSettle: () => void; onProgress: (progress: number) => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [playback, setPlayback] = useState<Playback>('starting');
  const [retired, setRetired] = useState(false);
  const media = scenes.home.video!;

  useEffect(() => {
    const element = video.current!;
    let active = true;
    let lastTime = 0;
    let watchdog: ReturnType<typeof setTimeout>;
    let frame: number | undefined;

    const finish = (result: 'ended' | 'failed') => {
      if (!active) return;
      active = false;
      clearTimeout(watchdog);
      if (frame !== undefined) element.cancelVideoFrameCallback(frame);
      if (result === 'failed') element.pause();
      setPlayback(result);
      onSettle();
    };
    const fail = () => finish('failed');
    const end = () => finish('ended');
    const pause = () => {
      if (element.ended) end();
      else if (element.paused) fail();
    };
    const watch = () => {
      clearTimeout(watchdog);
      watchdog = setTimeout(fail, media.stallMs);
    };
    const reportProgress = (time: number) => {
      if (Number.isFinite(element.duration) && element.duration > 0) onProgress(time / element.duration);
    };
    const progress = () => {
      if (active && element.currentTime > lastTime) {
        lastTime = element.currentTime;
        watch();
        if (!element.requestVideoFrameCallback) reportProgress(lastTime);
      }
    };
    const paintFrame: VideoFrameRequestCallback = (_, metadata) => {
      if (!active) return;
      reportProgress(metadata.mediaTime);
      frame = element.requestVideoFrameCallback(paintFrame);
    };
    const playing = () => {
      if (frame !== undefined) return;
      if (element.requestVideoFrameCallback) {
        frame = element.requestVideoFrameCallback((now, metadata) => {
          if (!active) return;
          setPlayback('playing');
          paintFrame(now, metadata);
        });
      } else {
        setPlayback('playing');
      }
    };

    element.muted = true;
    element.addEventListener('playing', playing);
    element.addEventListener('timeupdate', progress);
    element.addEventListener('ended', end);
    element.addEventListener('error', fail);
    element.addEventListener('pause', pause);
    watch();
    try {
      element.play()?.catch(fail);
    } catch {
      fail();
    }

    return () => {
      active = false;
      clearTimeout(watchdog);
      if (frame !== undefined) element.cancelVideoFrameCallback(frame);
      element.removeEventListener('playing', playing);
      element.removeEventListener('timeupdate', progress);
      element.removeEventListener('ended', end);
      element.removeEventListener('error', fail);
      element.removeEventListener('pause', pause);
      element.pause();
    };
  }, [media, onSettle, onProgress]);

  useLayoutEffect(() => {
    if (retired || playback === 'starting') return;
    const visible = playback === 'playing' || (playback === 'ended' && !posterReady);
    const tween = gsap.to(video.current, {
      opacity: visible ? 1 : 0,
      duration: visible ? cinematicTiming.videoIn : cinematicTiming.videoOut,
      ease: 'power1.inOut',
      onComplete: () => { if (!visible) setRetired(true); },
    });
    return () => { tween.kill(); };
  }, [playback, posterReady, retired]);

  if (retired) return null;
  return <video ref={video} src={assetUrl(media.path)} muted playsInline preload="auto" data-playback={playback} />;
}

export function SceneEngine({ id, videoRun, reducedMotion, cinematicOpening, onSettle, onProgress }: {
  id: SceneId;
  videoRun: number | null;
  reducedMotion: boolean;
  cinematicOpening: boolean;
  onSettle: () => void;
  onProgress: (progress: number) => void;
}) {
  const [layers, setLayers] = useState<SceneId[]>([id]);
  const [images, setImages] = useState<Partial<Record<SceneId, ImageStatus>>>({});
  const elements = useRef<Partial<Record<SceneId, HTMLDivElement | null>>>({});
  const status = images[id];

  useLayoutEffect(() => {
    if (layers.includes(id)) return;
    setImages((current) => ({ ...current, [id]: 'loading' }));
    setLayers((current) => [...current, id]);
  }, [id, layers]);

  useLayoutEffect(() => {
    const incoming = elements.current[id];
    if (!incoming || !status || status === 'loading') return;
    const outgoing = layers.filter((layer) => layer !== id);
    const layersAbove = layers.slice(layers.indexOf(id) + 1).map((layer) => elements.current[layer]).filter(Boolean);
    if (reducedMotion || !outgoing.length) {
      gsap.set(incoming, { opacity: 1 });
      if (outgoing.length) setLayers([id]);
      return;
    }
    const timeline = gsap.timeline({
      defaults: { duration: cinematicTiming.scene, ease: 'power1.inOut' },
      onComplete: () => { if (outgoing.length) setLayers([id]); },
    });
    timeline.to(incoming, { opacity: 1 }, 0);
    if (layersAbove.length) timeline.to(layersAbove, { opacity: 0 }, 0);
    return () => { timeline.kill(); };
  }, [id, layers, reducedMotion, status]);

  useLayoutEffect(() => {
    const image = elements.current[id]?.querySelector('img');
    if (!image) return;
    if (reducedMotion || cinematicOpening) {
      image.style.removeProperty('transform');
      return;
    }
    if (id === 'home' || status !== 'ready') return;
    const { scale, drift } = scenes[id];
    const tween = gsap.fromTo(image, { scale: 1, xPercent: 0 }, {
      scale, xPercent: drift, duration: cinematicTiming.camera, ease: 'power2.out',
    });
    return () => { tween.kill(); };
  }, [id, reducedMotion, cinematicOpening, status]);

  // A video can supply the Home scene while the still is loading or unavailable.
  const homeVideo = id === 'home' && videoRun !== null && !reducedMotion;
  return (
    <div className="scene" data-surface={id} aria-hidden="true">
      {layers.map((layer) => {
        const scene = scenes[layer];
        const imageStatus = images[layer];
        const position = (cinematicOpening && scene.openingPosition) || scene.position;
        return (
          <div key={layer} ref={(node) => { elements.current[layer] = node; }} className="scene-layer"
            data-scene={layer} data-status={imageStatus ?? 'loading'}
            style={{
              '--scene-position': position.desktop,
              '--scene-position-mobile': position.mobile,
            } as CSSProperties}>
            <div className="scene-poster">
              <img {...sceneImage(layer, cinematicOpening)} alt="" decoding="async" fetchPriority={layer === id ? 'high' : 'auto'}
                onLoad={({ currentTarget }) => {
                  currentTarget.decode().then(
                    () => { if (currentTarget.isConnected) setImages((current) => ({ ...current, [layer]: 'ready' })); },
                    () => { if (currentTarget.isConnected) setImages((current) => ({ ...current, [layer]: 'missing' })); },
                  );
                }}
                onError={() => setImages((current) => ({ ...current, [layer]: 'missing' }))} />
            </div>
            {layer === 'home' && homeVideo && <HomeVideo key={videoRun} posterReady={imageStatus === 'ready'} onSettle={onSettle} onProgress={onProgress} />}
          </div>
        );
      })}
    </div>
  );
}
