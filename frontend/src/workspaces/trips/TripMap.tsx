import { useEffect, useMemo, useRef } from 'react';
import gsap from 'gsap';
import { LngLatBounds, Marker, type GeoJSONSource, type Map, type StyleSpecification } from 'maplibre-gl';
import type { FeatureCollection, LineString } from 'geojson';
import { useReducedMotion } from '../../scenes/motion';
import { BasemapControl } from '../maps/BasemapControl';
import { useWorkspaceMap, type Basemap } from '../maps/useWorkspaceMap';
import type { Coordinates, Itinerary, Station } from './data';

const center: Coordinates = [-122.06, 37.57];
const sourceId = 'chargeiq-trip-route';
const routeLayerId = 'chargeiq-trip-road';
const routeColor = '#ff6b35';
const emptyRoute: FeatureCollection<LineString> = { type: 'FeatureCollection', features: [] };

function isPoint(value: unknown): value is Coordinates {
  return Array.isArray(value) && value.length === 2
    && value.every((coord) => typeof coord === 'number' && Number.isFinite(coord));
}

function routeFeature(geometry: Record<string, unknown> | null | undefined): FeatureCollection<LineString> {
  const points = geometry?.coordinates;
  if (geometry?.type !== 'LineString' || !Array.isArray(points) || points.length < 2 || !points.every(isPoint)) return emptyRoute;
  // Unwrap across the date line so the same road renders and fits in a single world copy.
  const coordinates: Coordinates[] = [];
  for (const [lon, lat] of points) {
    const prior = coordinates.at(-1)?.[0] ?? lon;
    coordinates.push([lon + 360 * Math.round((prior - lon) / 360), lat]);
  }
  return { type: 'FeatureCollection', features: [{ type: 'Feature', properties: {},
    geometry: { type: 'LineString', coordinates } }] };
}

function installOverlays(map: Map, data: FeatureCollection<LineString>) {
  map.addSource(sourceId, { type: 'geojson', data, lineMetrics: true, tolerance: 0.35 });
  map.addLayer({
    id: routeLayerId, source: sourceId, type: 'line',
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': routeColor, 'line-width': ['interpolate', ['linear'], ['zoom'], 4, 3, 10, 5] },
  });
}

function neutralBasemap(style: StyleSpecification, basemap: Basemap): StyleSpecification {
  return {
    ...style,
    layers: style.layers.map((layer) => {
      if (layer.type === 'background') return { ...layer, paint: { ...layer.paint, 'background-color': '#151515' } };
      if (basemap === 'offline') {
        if (layer.type === 'fill') return { ...layer, paint: { ...layer.paint, 'fill-color': '#292929' } };
        if (layer.type === 'line') return { ...layer, paint: { ...layer.paint, 'line-color': '#63635e' } };
      }
      const sourceLayer = 'source-layer' in layer ? layer['source-layer'] : undefined;
      if (layer.type === 'fill') {
        const colors: Record<string, string> = { water: '#181818', building: '#3c3a37', landuse: '#2d2c29',
          landcover: '#292a27', park: '#30312d', aeroway: '#34322f' };
        const color = sourceLayer && colors[sourceLayer];
        if (color) return { ...layer, paint: { ...layer.paint, 'fill-color': color } };
      }
      return layer;
    }),
  };
}

export function TripMap({ geometry, endpoints, itinerary, candidates, selected, onSelect, reference, routingAttribution }: {
  geometry: Record<string, unknown> | null | undefined;
  endpoints: number[][] | null;
  itinerary: Itinerary | undefined;
  candidates: Station[];
  selected: number | null;
  onSelect: (id: number) => void;
  reference: boolean;
  routingAttribution?: string;
}) {
  const reduced = useReducedMotion();
  const route = useMemo(() => routeFeature(geometry), [geometry]);
  const { containerRef, mapRef, styleRevision, state, switchBasemap } = useWorkspaceMap({
    center, initialZoom: 9,
    canvasLabel: 'Trip route map',
    installOverlays: (map) => installOverlays(map, route),
    transformBasemap: neutralBasemap,
  });
  const selectRef = useRef(onSelect);
  const markerButtons = useRef(new globalThis.Map<number, HTMLButtonElement>());
  const lastDrawn = useRef<FeatureCollection<LineString> | null>(null);
  const lastFitted = useRef<{ route: typeof route; endpoints: typeof endpoints; width: number; height: number } | null>(null);
  useEffect(() => { selectRef.current = onSelect; }, [onSelect]);

  useEffect(() => {
    const map = mapRef.current;
    const source = map?.getSource<GeoJSONSource>(sourceId);
    if (!map || !source) return;
    void source.setData(route).catch(() => {});
    const animate = lastDrawn.current !== route && route.features.length > 0 && !reduced;
    lastDrawn.current = route;
    map.setPaintProperty(routeLayerId, 'line-opacity', reference ? 0.72 : 1);
    if (!animate) {
      map.setPaintProperty(routeLayerId, 'line-gradient', undefined);
      return;
    }
    const progress = { value: 0.01 };
    const draw = () => {
      if (map.getSource(sourceId) === source) {
        map.setPaintProperty(routeLayerId, 'line-gradient', ['step', ['line-progress'], routeColor,
          progress.value, 'rgba(0, 0, 0, 0)']);
      }
    };
    draw();
    const animation = gsap.to(progress, {
      value: 1, duration: 0.62, ease: 'power2.inOut', onUpdate: draw,
      onComplete: () => {
        if (map.getSource(sourceId) === source) map.setPaintProperty(routeLayerId, 'line-gradient', undefined);
      },
    });
    return () => { animation.kill(); };
  }, [route, styleRevision, reduced, reference, mapRef]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const line = route.features[0]?.geometry.coordinates;
    const endpointPositions = endpoints?.filter(isPoint) ?? [];
    const positions = line?.length ? line : endpointPositions;
    if (!positions.length) {
      if (lastFitted.current) map.stop();
      lastFitted.current = null;
      return;
    }
    const bounds = new LngLatBounds();
    for (const point of positions) bounds.extend([point[0]!, point[1]!]);
    for (const point of endpointPositions) {
      const west = bounds.getWest();
      bounds.extend([point[0] + 360 * Math.round((west - point[0]) / 360), point[1]]);
    }
    function fit(resized = false) {
      if (!map) return;
      const { clientWidth: width, clientHeight: height } = map.getContainer();
      const previous = lastFitted.current;
      if (width < 160 || height < 200 || (previous?.route === route && previous.endpoints === endpoints
        && previous.width === width && previous.height === height)) return;
      lastFitted.current = { route, endpoints, width, height };
      map.stop();
      map.fitBounds(bounds, { maxZoom: 14, linear: true, duration: reduced || resized ? 0 : 640,
        easing: (t) => t * t * (3 - 2 * t), padding: {
          top: 78, bottom: width < 600 ? 124 : 82, left: 54, right: 54,
        } });
    }
    let frame = 0;
    const onResize = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => fit(true));
    };
    fit();
    map.on('resize', onResize);
    return () => {
      cancelAnimationFrame(frame);
      map.off('resize', onResize);
    };
  }, [route, endpoints, reduced, mapRef, styleRevision]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const markers: Marker[] = [];
    const buttons = markerButtons.current;
    const stops = itinerary?.stops ?? [];
    const routeLongitude = route.features[0]?.geometry.coordinates[0]?.[0];
    function add(point: Coordinates, element: HTMLElement) {
      const lon = routeLongitude ?? point[0];
      markers.push(new Marker({ element }).setLngLat([
        point[0] + 360 * Math.round((lon - point[0]) / 360), point[1],
      ]).addTo(map!));
    }
    for (const [index, point] of (endpoints ?? []).entries()) {
      if (!isPoint(point)) continue;
      const element = document.createElement('span');
      element.className = 'trip-map-pin trip-map-endpoint';
      element.textContent = index === 0 ? 'A' : 'B';
      element.setAttribute('role', 'img');
      element.setAttribute('aria-label', index === 0 ? 'Origin marker' : 'Destination marker');
      add(point, element);
    }

    function addStation(id: number, name: string | null, point: Coordinates, index?: number) {
      const element = document.createElement('button');
      element.type = 'button';
      element.className = 'trip-map-pin';
      element.setAttribute('aria-label', index === undefined ? `Candidate: ${name ?? id}` : `Stop ${index + 1}: ${name ?? id}`);
      const face = document.createElement('span');
      face.className = index === undefined ? 'trip-pin-candidate' : 'trip-pin-stop';
      if (index !== undefined) {
        face.textContent = String(index + 1);
      }
      element.append(face);
      element.addEventListener('click', () => selectRef.current(id));
      add(point, element);
      // MapLibre uses img as a fallback role. Keep interactive marker semantics.
      element.setAttribute('role', 'button');
      buttons.set(id, element);
    }

    const recommended = new Set(stops.map((stop) => stop.station_id));
    for (const candidate of candidates) {
      if (recommended.has(candidate.station_id) || candidate.compatibility !== 'compatible'
        || candidate.longitude == null || candidate.latitude == null) continue;
      addStation(candidate.station_id, candidate.name, [candidate.longitude, candidate.latitude]);
    }
    stops.forEach((stop, index) => {
      if (isPoint(stop.coordinates)) addStation(stop.station_id, stop.name, stop.coordinates, index);
    });
    return () => {
      markers.forEach((marker) => marker.remove());
      buttons.clear();
    };
  }, [endpoints, itinerary, candidates, route, mapRef]);

  useEffect(() => {
    for (const [id, button] of markerButtons.current) button.setAttribute('aria-pressed', String(id === selected));
  }, [selected, endpoints, itinerary, candidates, route]);

  return <section className="trip-map-region" aria-label="Journey map">
    <div className="workspace-map"><div className="workspace-map-canvas" ref={containerRef} /></div>
    <BasemapControl {...state} onChange={switchBasemap} />
    {route.features.length > 0 && <div className="trip-map-legend">
      <span><i aria-hidden="true" />{reference ? 'Reference road route' : 'Routed itinerary'}</span>
      {itinerary && itinerary.stops.length > 0 && <span><b aria-hidden="true">1</b> Charging stop</span>}
      {candidates.some((candidate) => !itinerary?.stops.some((stop) => stop.station_id === candidate.station_id))
        && <span><em aria-hidden="true" /> Registry candidate</span>}
      {routingAttribution && <small className="trip-routing-credit">{routingAttribution}</small>}
    </div>}
  </section>;
}
