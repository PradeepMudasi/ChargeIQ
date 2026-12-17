import { useSyncExternalStore } from 'react';

const preference = window.matchMedia('(prefers-reduced-motion: reduce)');

function subscribe(callback: () => void) {
  preference.addEventListener('change', callback);
  return () => preference.removeEventListener('change', callback);
}

export function useReducedMotion() {
  return useSyncExternalStore(subscribe, () => preference.matches);
}
