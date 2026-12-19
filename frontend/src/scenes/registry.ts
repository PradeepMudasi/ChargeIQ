export type SceneId = 'home' | 'drive' | 'intelligence' | 'engineering';

type ScenePosition = { desktop: string; mobile: string };

type Scene = {
  widths: readonly [number, number];
  position: ScenePosition;
  openingPosition?: ScenePosition;
  scale: number;
  drift: number;
  video?: { path: string; stallMs: number };
};

export const cinematicTiming = {
  scene: 0.62,
  camera: 1.75,
  reveal: 0.4,
  workspaceReveal: 0.6,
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
    position: { desktop: 'center 58%', mobile: '72% 63%' },
    openingPosition: { desktop: 'center 56%', mobile: '72% center' },
    scale: 1.045,
    drift: -0.5,
  },
  intelligence: {
    widths: [960, 1920],
    position: { desktop: 'center 67%', mobile: '77% 72%' },
    openingPosition: { desktop: 'center 64%', mobile: '73% 65%' },
    scale: 1.035,
    drift: -0.35,
  },
  engineering: {
    widths: [960, 1920],
    position: { desktop: 'center 47%', mobile: '78% 52%' },
    openingPosition: { desktop: 'center 53%', mobile: '77% center' },
    scale: 1.025,
    drift: 0.3,
  },
};

export const sections = [
  { id: 'drive', label: 'Drive' },
  { id: 'intelligence', label: 'Intelligence' },
  { id: 'engineering', label: 'Engineering' },
] as const;

export function assetUrl(path: string) {
  return `${import.meta.env.BASE_URL}${path}`;
}

export function sceneImage(id: SceneId, cinematicOpening = false) {
  const widths = scenes[id].widths;
  const url = (width: number) => assetUrl(`scenes/${id}/scene-${width}.webp`);
  return {
    src: url(widths[1]),
    srcSet: widths.map((width) => `${url(width)} ${width}w`).join(', '),
    sizes: id === 'home' || cinematicOpening ? '100vw' : '(max-width: 700px) 100vw, 69vw',
  };
}

const prepared = new Set<string>();

export function prepareScene(id: SceneId, cinematicOpening = false) {
  const { src, srcSet, sizes } = sceneImage(id, cinematicOpening);
  const key = src + ' ' + sizes;
  if (prepared.has(key)) return;
  prepared.add(key);
  const image = new Image();
  image.onerror = () => { prepared.delete(key); };
  image.fetchPriority = 'low';
  image.sizes = sizes;
  image.srcset = srcSet;
  image.src = src;
}
