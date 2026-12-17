import { useEffect, useRef, useState } from 'react';
import { AttributionControl, LngLatBounds, Map, NavigationControl, ScaleControl, setWorkerUrl,
  type GeoJSONSource, type MapMouseEvent } from 'maplibre-gl';
import type { FeatureCollection, Point } from 'geojson';
import 'maplibre-gl/dist/maplibre-gl.css';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';
import { useReducedMotion } from '../../scenes/motion';
import { customMapStyle, detailGrid, detailGridId, offlineMapStyle } from './mapStyle';
import type { Coordinates, Station } from './data';

setWorkerUrl(workerUrl);

const sourceId = 'chargeiq-stations';
const clusterLayer = 'chargeiq-clusters';
const stationLayer = 'chargeiq-pins';
const selectionSource = 'chargeiq-selection';
export const archiveCenter: Coordinates = [-122.14, 37.44];

function stationFeatures(stations: Station[]): FeatureCollection<Point> {
  return {
    type: 'FeatureCollection',
    features: stations.flatMap((station) => station.point ? [{
      type: 'Feature', geometry: { type: 'Point', coordinates: station.point },
      properties: { key: station.key, archive: station.mode === 'archive' },
    }] : []),
  };
}

function addLayers(map: Map) {
  map.addSource(sourceId, {
    type: 'geojson', data: stationFeatures([]), cluster: true, clusterRadius: 32, clusterMaxZoom: 15,
  });
  map.addLayer({
    id: clusterLayer, type: 'circle', source: sourceId, filter: ['has', 'point_count'],
    paint: { 'circle-color': '#183c3d', 'circle-radius': 19, 'circle-stroke-color': '#78e2d5', 'circle-stroke-width': 1.5 },
  });
  map.addLayer({
    id: 'chargeiq-cluster-count', type: 'symbol', source: sourceId, filter: ['has', 'point_count'],
    layout: {
      'icon-image': ['concat', 'chargeiq-count-', ['to-string', ['get', 'point_count_abbreviated']]],
      'icon-allow-overlap': true, 'icon-ignore-placement': true,
    },
  });
  map.addLayer({
    id: stationLayer, type: 'circle', source: sourceId, filter: ['!', ['has', 'point_count']],
    paint: {
      'circle-color': ['case', ['get', 'archive'], '#b4d5ca', '#78e2d5'],
      'circle-radius': 7, 'circle-stroke-color': '#0b1519', 'circle-stroke-width': 2,
    },
  });
  map.addSource(selectionSource, { type: 'geojson', data: stationFeatures([]) });
  map.addLayer({
    id: selectionSource, type: 'circle', source: selectionSource,
    paint: { 'circle-color': 'rgba(0, 0, 0, 0)', 'circle-radius': 12,
      'circle-stroke-color': '#e6fbf7', 'circle-stroke-width': 2 },
  });
}

export function StationMap({ stations, selected, searchCenter, centerRef, onSelect }: {
  stations: Station[];
  selected: string | null;
  searchCenter: Coordinates | null;
  centerRef: { current: Coordinates };
  onSelect: (key: string) => void;
}) {
  const element = useRef<HTMLDivElement>(null);
  const instance = useRef<Map | null>(null);
  const [revision, setRevision] = useState(0);
  const [mapState, setMapState] = useState<'starting' | 'offline' | 'configured' | 'unavailable'>('starting');
  const reduced = useReducedMotion();
  const handlers = useRef({ onSelect, reduced });
  useEffect(() => { handlers.current = { onSelect, reduced }; }, [onSelect, reduced]);

  useEffect(() => {
    const container = element.current;
    if (!container) return;
    const controller = new AbortController();
    let map: Map | undefined;
    let usingOffline = !customMapStyle;
    let hasFailed = false;

    const start = async () => {
      try {
        const style = customMapStyle ?? await offlineMapStyle(controller.signal);
        if (controller.signal.aborted) return;
        map = new Map({
          container, style, center: archiveCenter, zoom: 9, maxZoom: 19,
          attributionControl: false, dragRotate: false, pitchWithRotate: false,
        });
        instance.current = map;
        map.touchZoomRotate.disableRotation();
        map.addControl(new NavigationControl({ showCompass: false }), 'bottom-right');
        map.addControl(new ScaleControl({ unit: 'imperial' }), 'bottom-left');
        map.addControl(new AttributionControl({ compact: true }), 'bottom-left');
        map.getCanvas().setAttribute('aria-label', 'Charging station map. Use the results list to select stations by keyboard.');

        map.on('error', () => {
          if (usingOffline || controller.signal.aborted) return;
          usingOffline = true;
          void offlineMapStyle(controller.signal).then((fallback) => {
            if (!controller.signal.aborted) map?.setStyle(fallback, { diff: false });
          }).catch(() => {});
        });
        map.on('webglcontextlost', () => setMapState('unavailable'));
        map.on('webglcontextrestored', () => setMapState(usingOffline ? 'offline' : 'configured'));
        map.on('style.load', () => {
          if (!map || hasFailed) return;
          addLayers(map);
          setMapState(usingOffline ? 'offline' : 'configured');
          setRevision((previous) => previous + 1);
        });
        map.setMissingStyleImageResolver((id) => {
          const count = /^chargeiq-count-([\d.km]+)$/.exec(id)?.[1];
          if (!map || !count) return;
          const canvas = document.createElement('canvas');
          canvas.width = 64;
          canvas.height = 40;
          const context = canvas.getContext('2d');
          if (!context) return;
          context.font = 'bold 24px sans-serif';
          context.textAlign = 'center';
          context.textBaseline = 'middle';
          context.fillStyle = '#e6fbf7';
          context.fillText(count, 32, 20);
          map.addImage(id, context.getImageData(0, 0, 64, 40), { pixelRatio: 2 });
        });
        map.on('moveend', () => {
          if (!map) return;
          const { lng, lat } = map.getCenter().wrap();
          centerRef.current = [lng, lat];
          const grid = map.getSource<GeoJSONSource>(detailGridId);
          if (grid && map.getZoom() >= 8) {
            const bounds = map.getBounds();
            void grid.setData(detailGrid(bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth())).catch(() => {});
          }
        });

        function hit(event: MapMouseEvent) {
          if (!map?.getLayer(stationLayer)) return;
          return map.queryRenderedFeatures(event.point, { layers: [stationLayer, clusterLayer] })[0];
        }

        map.on('mousemove', (event) => {
          if (map) map.getCanvas().style.cursor = hit(event) ? 'pointer' : '';
        });
        map.on('click', (event) => {
          const picked = hit(event);
          if (!map || !picked || picked.geometry.type !== 'Point') return;
          if (picked.layer.id === stationLayer) {
            handlers.current.onSelect(String(picked.properties.key));
            return;
          }
          const source = map.getSource<GeoJSONSource>(sourceId);
          const center = picked.geometry.coordinates as Coordinates;
          void source?.getClusterExpansionZoom(Number(picked.properties.cluster_id)).then((zoom) => {
            if (!controller.signal.aborted) {
              map?.easeTo({ center, zoom, duration: handlers.current.reduced ? 0 : 330 });
            }
          }).catch(() => {});
        });
      } catch {
        if (!controller.signal.aborted) {
          hasFailed = true;
          setMapState('unavailable');
        }
      }
    };
    void start();

    return () => {
      controller.abort();
      instance.current = null;
      map?.remove();
    };
  }, [centerRef]);

  useEffect(() => {
    const map = instance.current;
    const source = map?.getSource<GeoJSONSource>(sourceId);
    if (!map || !source) return;
    const data = stationFeatures(stations);
    void source.setData(data).catch(() => {});
    const points = data.features.map(({ geometry }) => geometry.coordinates as Coordinates);
    if (points.length > 1) {
      const bounds = new LngLatBounds();
      for (const location of points) bounds.extend(location);
      const narrow = map.getContainer().clientWidth <= 700;
      map.fitBounds(bounds.adjustAntiMeridian(), {
        padding: narrow ? { top: 105, right: 35, bottom: 70, left: 35 }
          : { top: 55, right: 100, bottom: 65, left: 365 },
        maxZoom: 14, duration: reduced ? 0 : 420,
      });
    } else if (points[0] || searchCenter) {
      map.easeTo({ center: points[0] ?? searchCenter!, zoom: points.length ? 13 : 10,
        offset: map.getContainer().clientWidth <= 700 ? [0, 56] : [145, 0], duration: reduced ? 0 : 350 });
    }
  }, [revision, searchCenter, stations, reduced]);

  useEffect(() => {
    const map = instance.current;
    const source = map?.getSource<GeoJSONSource>(selectionSource);
    if (!map || !source) return;
    const station = stations.find(({ key }) => key === selected);
    void source.setData(stationFeatures(station ? [station] : [])).catch(() => {});
    if (station?.point && map.getContainer().clientWidth <= 700) {
      map.easeTo({ center: station.point, offset: [0, -105], duration: reduced ? 0 : 300 });
    }
  }, [revision, selected, stations, reduced]);

  return (
    <div className="station-map">
      <div ref={element} className="station-map-canvas" aria-label="Station map" />
      {mapState === 'unavailable' ? (
        <p className="station-map-note" role="status">Map rendering is unavailable. Use the station results list.</p>
      ) : (
        <p className="station-map-note">{mapState === 'starting' ? 'Loading map…'
          : mapState === 'offline' ? 'Offline basemap' : 'Configured basemap'}</p>
      )}
    </div>
  );
}
