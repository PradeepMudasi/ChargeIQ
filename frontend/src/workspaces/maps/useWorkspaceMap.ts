import { useCallback, useEffect, useRef, useState } from 'react';
import { AttributionControl, Map, NavigationControl, ScaleControl, setWorkerUrl,
  type GeoJSONSource, type LngLatLike, type StyleSpecification } from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';
import 'maplibre-gl/dist/maplibre-gl.css';
import { detailGrid, detailGridId, offlineMapStyle } from './offlineStyle';

setWorkerUrl(workerUrl);

const defaultStreetStyle = 'https://tiles.openfreemap.org/styles/dark';
const streetStyleUrl = import.meta.env.VITE_MAP_STYLE_URL?.trim()
  || import.meta.env.VITE_STATION_MAP_STYLE_URL?.trim()
  || defaultStreetStyle;
const labelColors: Record<string, string> = {
  transportation_name: '#b3b0a9',
  place: '#cecac2',
  water_name: '#a4abae',
};
const swapKey = 'chargeiq:basemap-swap';
const streetLoadTimeout = 12_000;

export type Basemap = 'street' | 'offline';
type MapState = { basemap: Basemap; status: 'loading' | 'ready' | 'unavailable'; fallback: boolean };

export function useWorkspaceMap({ center, canvasLabel, configureMap, installOverlays, onCenter,
  transformBasemap, initialZoom = 9 }: {
  center: LngLatLike;
  canvasLabel: string;
  configureMap?: (map: Map, signal: AbortSignal) => void;
  installOverlays: (map: Map) => void;
  onCenter?: (longitude: number, latitude: number) => void;
  transformBasemap?: (style: StyleSpecification, basemap: Basemap) => StyleSpecification;
  initialZoom?: number;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<Map | null>(null);
  const switchRef = useRef<(basemap: Basemap) => void>(() => {});
  const callbacks = useRef({ configureMap, installOverlays, onCenter, transformBasemap });
  const [styleRevision, setStyleRevision] = useState(0);
  const [state, setState] = useState<MapState>({ basemap: navigator.onLine ? 'street' : 'offline', status: 'loading', fallback: !navigator.onLine });

  useEffect(() => {
    callbacks.current = { configureMap, installOverlays, onCenter, transformBasemap };
  }, [configureMap, installOverlays, onCenter, transformBasemap]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const lifetime = new AbortController();
    let map: Map;

    try {
      map = new Map({
        container, center, zoom: initialZoom, maxZoom: 19,
        attributionControl: false, dragRotate: false, pitchWithRotate: false,
      });
    } catch {
      setState({ basemap: navigator.onLine ? 'street' : 'offline', status: 'unavailable', fallback: false });
      return;
    }

    mapRef.current = map;
    map.touchZoomRotate.disableRotation();
    map.addControl(new NavigationControl({ showCompass: false }), 'bottom-right');
    map.addControl(new AttributionControl({ compact: false }), 'bottom-left');
    map.addControl(new ScaleControl({ unit: 'imperial' }), 'bottom-left');
    map.getCanvas().setAttribute('aria-label', canvasLabel);
    callbacks.current.configureMap?.(map, lifetime.signal);

    let mode: Basemap = 'street';
    let usingFallback = false;
    let generation = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let offlineLoad: AbortController | undefined;
    let offlineStyle: StyleSpecification | undefined;

    function setBasemap(next: Basemap, fallback = false) {
      clearTimeout(timer);
      offlineLoad?.abort();
      mode = next;
      usingFallback = fallback;
      const swap = ++generation;
      setState({ basemap: next, status: 'loading', fallback });

      // A transformed style swap waits for the outgoing style to finish loading.
      // Cancel an unfinished style so a failed URL or rapid toggle cannot block the next style.
      if (!map.getStyle()) map.setStyle(null, { diff: false });

      const commit = (style: string | StyleSpecification) => {
        if (swap !== generation || lifetime.signal.aborted) return;
        map.setStyle(style, { diff: false, transformStyle: (_, incoming) => {
          const metadata = incoming.metadata && typeof incoming.metadata === 'object' ? incoming.metadata : {};
          const nextStyle = { ...incoming, metadata: { ...metadata, [swapKey]: swap } };
          if (style === defaultStreetStyle) {
            nextStyle.layers = incoming.layers.map((layer) => {
              if (layer.type === 'line' && layer['source-layer'] === 'transportation'
                && /road|highway|bridge|tunnel/i.test(layer.id) && !/rail|ferry|path|pedestrian/i.test(layer.id)) {
                const color = /casing|outline/i.test(layer.id) ? '#252523'
                  : /motorway|trunk|primary|major/i.test(layer.id) ? '#a69e90' : '#79746a';
                return { ...layer, paint: { ...layer.paint, 'line-color': color } };
              }
              if (layer.type !== 'symbol' || !layer['source-layer']) return layer;
              const color = labelColors[layer['source-layer']];
              return color ? { ...layer, paint: { ...layer.paint, 'text-color': color } } : layer;
            });
          }
          // A provider's default camera belongs to its demo, not this workspace.
          delete nextStyle.center;
          delete nextStyle.zoom;
          delete nextStyle.bearing;
          delete nextStyle.pitch;
          if (style === defaultStreetStyle || next === 'offline') {
            return callbacks.current.transformBasemap?.(nextStyle, next) ?? nextStyle;
          }
          return nextStyle;
        } });
      };

      if (next === 'street') {
        timer = setTimeout(fallBack, streetLoadTimeout);
        commit(streetStyleUrl);
        return;
      }

      if (offlineStyle) {
        commit(offlineStyle);
        return;
      }
      offlineLoad = new AbortController();
      void offlineMapStyle(offlineLoad.signal).then((style) => {
        if (swap !== generation || lifetime.signal.aborted) return;
        offlineStyle = style;
        commit(style);
      }).catch(() => {
        if (swap === generation && !lifetime.signal.aborted) {
          setState({ basemap: 'offline', status: 'unavailable', fallback });
        }
      });
    }

    function fallBack() {
      if (mode === 'street') setBasemap('offline', true);
    }

    function reconnect() {
      if (mode === 'offline' && usingFallback) setBasemap('street');
    }

    function updateOfflineGrid() {
      const grid = map.getSource<GeoJSONSource>(detailGridId);
      if (!grid || map.getZoom() < 8) return;
      const bounds = map.getBounds();
      void grid.setData(detailGrid(bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth())).catch(() => {});
    }

    const currentStyle = () => (map.getStyle()?.metadata as Record<string, unknown> | undefined)?.[swapKey] === generation;
    map.on('error', (event) => {
      // Basemap resources and style errors can trigger fallback. Workspace layers are independent.
      if (!('sourceId' in event) || !String(event.sourceId).startsWith('chargeiq-')) fallBack();
    });
    map.on('style.load', () => {
      if (!currentStyle()) return;
      callbacks.current.installOverlays(map);
      updateOfflineGrid();
      setStyleRevision((previous) => previous + 1);
      if (mode === 'offline') setState({ basemap: mode, status: 'ready', fallback: usingFallback });
    });
    map.on('idle', () => {
      if (mode !== 'street' || !currentStyle()) return;
      clearTimeout(timer);
      setState((previous) => previous.status === 'ready' ? previous : { basemap: 'street', status: 'ready', fallback: false });
    });
    map.on('moveend', () => {
      const { lng, lat } = map.getCenter().wrap();
      callbacks.current.onCenter?.(lng, lat);
      updateOfflineGrid();
    });
    map.on('webglcontextlost', () => setState({ basemap: mode, status: 'unavailable', fallback: usingFallback }));
    map.on('webglcontextrestored', () => setState({ basemap: mode, status: 'ready', fallback: usingFallback }));
    window.addEventListener('offline', fallBack);
    window.addEventListener('online', reconnect);
    switchRef.current = (next) => {
      if (next === 'street' && !navigator.onLine) setBasemap('offline', true);
      else setBasemap(next);
    };
    if (navigator.onLine) setBasemap('street');
    else setBasemap('offline', true);

    return () => {
      lifetime.abort();
      offlineLoad?.abort();
      clearTimeout(timer);
      window.removeEventListener('offline', fallBack);
      window.removeEventListener('online', reconnect);
      mapRef.current = null;
      switchRef.current = () => {};
      map.remove();
    };
  }, [canvasLabel, center, initialZoom]);

  const switchBasemap = useCallback((next: Basemap) => switchRef.current(next), []);
  return { containerRef, mapRef, styleRevision, state, switchBasemap };
}
