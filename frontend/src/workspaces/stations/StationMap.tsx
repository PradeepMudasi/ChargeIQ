import { useEffect, useRef } from 'react';
import { LngLatBounds, type GeoJSONSource, type Map, type MapMouseEvent } from 'maplibre-gl';
import type { FeatureCollection, Point } from 'geojson';
import { useReducedMotion } from '../../scenes/motion';
import { BasemapControl } from '../maps/BasemapControl';
import { useWorkspaceMap } from '../maps/useWorkspaceMap';
import type { Coordinates, Station } from './data';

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
    paint: { 'circle-color': '#30413c', 'circle-radius': ['step', ['get', 'point_count'], 19, 10, 21, 40, 24],
      'circle-stroke-color': '#bdcfc1', 'circle-stroke-width': 1.5 },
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
      'circle-color': ['case', ['get', 'archive'], '#c8d8c4', '#f2b780'],
      'circle-radius': 7, 'circle-stroke-color': '#0b1519', 'circle-stroke-width': 2,
    },
  });
  map.addSource(selectionSource, { type: 'geojson', data: stationFeatures([]) });
  map.addLayer({
    id: selectionSource, type: 'circle', source: selectionSource,
    paint: { 'circle-color': 'rgba(0, 0, 0, 0)', 'circle-radius': 12,
      'circle-stroke-color': '#fff6e6', 'circle-stroke-width': 2.5 },
  });
}

export function StationMap({ stations, mode, selected, searchCenter, centerRef, onSelect }: {
  stations: Station[];
  mode: Station['mode'];
  selected: string | null;
  searchCenter: Coordinates | null;
  centerRef: { current: Coordinates };
  onSelect: (key: string) => void;
}) {
  const reduced = useReducedMotion();
  const handlers = useRef({ onSelect, reduced });
  useEffect(() => { handlers.current = { onSelect, reduced }; }, [onSelect, reduced]);

  const { containerRef, mapRef, styleRevision, state, switchBasemap } = useWorkspaceMap({
    center: archiveCenter,
    canvasLabel: 'Charging station map. Use the results list to select stations by keyboard.',
    installOverlays: addLayers,
    onCenter: (longitude, latitude) => { centerRef.current = [longitude, latitude]; },
    configureMap: (map, signal) => {
      map.setMissingStyleImageResolver((id) => {
        const count = /^chargeiq-count-([\d.km]+)$/.exec(id)?.[1];
        if (!count) return;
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

      function hit(event: MapMouseEvent) {
        if (!map.getLayer(stationLayer)) return;
        return map.queryRenderedFeatures(event.point, { layers: [stationLayer, clusterLayer] })[0];
      }

      map.on('mousemove', (event) => { map.getCanvas().style.cursor = hit(event) ? 'pointer' : ''; });
      map.on('click', (event) => {
        const picked = hit(event);
        if (!picked || picked.geometry.type !== 'Point') return;
        if (picked.layer.id === stationLayer) {
          handlers.current.onSelect(String(picked.properties.key));
          return;
        }
        const source = map.getSource<GeoJSONSource>(sourceId);
        const center = picked.geometry.coordinates as Coordinates;
        void source?.getClusterExpansionZoom(Number(picked.properties.cluster_id)).then((zoom) => {
          if (!signal.aborted) map.easeTo({ center, zoom, duration: handlers.current.reduced ? 0 : 330 });
        }).catch(() => {});
      });
    },
  });

  const lastFit = useRef<{ stations: Station[]; searchCenter: Coordinates | null }>(null);
  useEffect(() => {
    const map = mapRef.current;
    const source = map?.getSource<GeoJSONSource>(sourceId);
    if (!map || !source) return;
    const data = stationFeatures(stations);
    void source.setData(data).catch(() => {});
    // A style swap restores the overlays without refitting the camera.
    if (lastFit.current?.stations === stations && lastFit.current.searchCenter === searchCenter) return;
    lastFit.current = { stations, searchCenter };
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
  }, [mapRef, styleRevision, searchCenter, stations, reduced]);

  const lastSelection = useRef<string | null>(null);
  useEffect(() => {
    const map = mapRef.current;
    const source = map?.getSource<GeoJSONSource>(selectionSource);
    if (!map || !source) return;
    const station = stations.find(({ key }) => key === selected);
    void source.setData(stationFeatures(station ? [station] : [])).catch(() => {});
    if (lastSelection.current !== selected && station?.point && map.getContainer().clientWidth <= 700) {
      map.easeTo({ center: station.point, offset: [0, -105], duration: reduced ? 0 : 300 });
    }
    lastSelection.current = selected;
  }, [mapRef, styleRevision, selected, stations, reduced]);

  return (
    <div className="workspace-map">
      <div ref={containerRef} className="workspace-map-canvas" aria-label="Station map" />
      <ul className="station-map-key" aria-label="Map legend">
        <li><span data-kind={mode} />{mode === 'archive' ? 'Historical station' : 'Registry listing'}</li>
        <li><span data-kind="cluster" />Cluster</li>
      </ul>
      <BasemapControl {...state} onChange={switchBasemap} />
    </div>
  );
}
