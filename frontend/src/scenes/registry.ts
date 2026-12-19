export type SceneId = 'home' | 'drive' | 'intelligence' | 'engineering';

type Scene = {
  widths: readonly [number, number];
  position: { desktop: string; mobile: string };
  scale: number;
  drift: number;
  video?: { path: string; stallMs: number };
};

export const cinematicTiming = {
  scene: 0.62,
  camera: 1.75,
  reveal: 0.4,
  videoIn: 0.24,
  videoOut: 0.32,
} as const;

export const scenes: Record<SceneId, Scene> = {
  home: {
    widths: [1280, 1920],
    position: { desktop: 'center center', mobile: '65% center' },
    scale: 1,
    drift: 0,
    video: { path: 'scenes/home/construction.mp4', stallMs: 5000 },
  },
  drive: {
    widths: [960, 1671],
    position: { desktop: 'center 60%', mobile: '72% 67%' },
    scale: 1.045,
    drift: -0.5,
  },
  intelligence: {
    widths: [960, 1920],
    position: { desktop: 'center 67%', mobile: '72% 78%' },
    scale: 1.035,
    drift: -0.35,
  },
  engineering: {
    widths: [960, 1920],
    position: { desktop: 'center 48%', mobile: '70% 57%' },
    scale: 1.025,
    drift: 0.3,
  },
};

export const sections = [
  { id: 'drive', label: 'Drive', path: '/drive/vehicle-calculator' },
  { id: 'intelligence', label: 'Intelligence', path: '/intelligence/overview' },
  { id: 'engineering', label: 'Engineering', path: '/engineering/architecture' },
] as const;

export function assetUrl(path: string) {
  return `${import.meta.env.BASE_URL}${path}`;
}

export function sceneImage(id: SceneId) {
  const widths = scenes[id].widths;
  const url = (width: number) => assetUrl(`scenes/${id}/scene-${width}.webp`);
  return {
    src: url(widths[1]),
    srcSet: widths.map((width) => `${url(width)} ${width}w`).join(', '),
    sizes: id === 'home' ? '100vw' : '(max-width: 700px) 100vw, 69vw',
  };
}

const prepared = new Set<SceneId>();

export function prepareScene(id: SceneId) {
  if (prepared.has(id)) return;
  prepared.add(id);
  const image = new Image();
  const { src, srcSet, sizes } = sceneImage(id);
  image.fetchPriority = 'low';
  image.sizes = sizes;
  image.srcset = srcSet;
  image.src = src;
  image.onerror = () => { prepared.delete(id); };
}
