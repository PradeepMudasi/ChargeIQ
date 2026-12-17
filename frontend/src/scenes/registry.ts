export type Scene = {
  image: string;
  video?: string;
  position: { desktop: string; mobile: string };
  fadeSeconds: number;
  preload: 'none' | 'metadata' | 'auto';
};

export const scenes = {
  home: {
    video: 'scenes/home/construction.mp4',
    image: 'scenes/home/final.jpg',
    position: { desktop: 'center center', mobile: '65% center' },
    fadeSeconds: 0.55,
    preload: 'auto',
  },
} satisfies Record<string, Scene>;

export type SceneId = keyof typeof scenes;

export function assetUrl(path: string) {
  return `${import.meta.env.BASE_URL}${path}`;
}
