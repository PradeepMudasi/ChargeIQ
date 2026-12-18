import { useEffect, useMemo, useRef } from 'react';
import { LngLatBounds, type ExpressionSpecification, type GeoJSONSource, type Map as MapLibre, type MapMouseEvent } from 'maplibre-gl';
import type { FeatureCollection, Point, Polygon } from 'geojson';
import { useReducedMotion } from '../../../scenes/motion';
import { BasemapControl } from '../../maps/BasemapControl';
import { useWorkspaceMap } from '../../maps/useWorkspaceMap';
import type { Candidate, Site } from './data';

const cellSource = 'chargeiq-assessment-cells';
const cellFill = 'chargeiq-cell-fill';
const cellPin = 'chargeiq-cell-center';
const cellSelection = 'chargeiq-cell-selected';
const cellPinSelection = 'chargeiq-cell-center-selected';
const siteSource = 'chargeiq-assessment-sites';
const empty: FeatureCollection = { type: 'FeatureCollection', features: [] };
const color: ExpressionSpecification = ['case', ['get', 'eligible'], '#58a58e', '#aaa39a'];

function cellFeatures(cells: Candidate[]): FeatureCollection<Point | Polygon> {
  // Recover the published lattice spacing from different row and column centroids.
  // Draw the assessment grid, which is distinct from the evidence catchment radius.
  const indexed = cells.map(cell => {
    const [size, row, column] = cell.cell_id.split(':').map(Number);
    return { cell, size, row, column };
  });
  const halfSteps = new Map<number, [number, number]>();
  for (const entry of indexed) {
    const { size, row, column, cell } = entry;
    if (size !== cell.grid_m || row === undefined || column === undefined || !Number.isInteger(row) || !Number.isInteger(column) || halfSteps.has(size)) continue;
    const rowNeighbor = indexed.find(item => item.size === size && item.row === row + 1 && item.column === column);
    const colNeighbor = indexed.find(item => item.size === size && item.row === row && item.column === column + 1);
    if (rowNeighbor && colNeighbor) {
      halfSteps.set(size, [(colNeighbor.cell.longitude - cell.longitude) / 2, (rowNeighbor.cell.latitude - cell.latitude) / 2]);
    }
  }
  return {
    type: 'FeatureCollection',
    features: indexed.map(({ cell, size }) => {
      const steps = size === cell.grid_m ? halfSteps.get(size) : undefined;
      const { latitude, longitude } = cell;
      let geometry: Point | Polygon = { type: 'Point', coordinates: [longitude, latitude] };
      if (steps) {
        const [dx, dy] = steps;
        const west = longitude - dx;
        const east = longitude + dx;
        const south = latitude - dy;
        const north = latitude + dy;
        geometry = { type: 'Polygon', coordinates: [[[west, south], [east, south], [east, north], [west, north], [west, south]]] };
      }
      return { type: 'Feature', geometry, properties: { id: cell.cell_id, eligible: cell.rank !== null } };
    }),
  };
}

function siteFeatures(sites: Site[]): FeatureCollection<Point> {
  return { type: 'FeatureCollection', features: sites.flatMap(site => site.latitude === null || site.longitude === null || !site.site_id
    ? [] : [{ type: 'Feature', geometry: { type: 'Point', coordinates: [site.longitude, site.latitude] }, properties: { id: site.site_id } }]) };
}

function addLayers(map: MapLibre) {
  map.addSource(cellSource, { type: 'geojson', data: empty });
  map.addSource(siteSource, { type: 'geojson', data: empty });
  map.addLayer({ id: cellFill, type: 'fill', source: cellSource,
    paint: { 'fill-color': color, 'fill-opacity': 0.47, 'fill-outline-color': '#1c2927' } });
  map.addLayer({ id: cellPin, type: 'circle', source: cellSource,
    filter: ['==', ['geometry-type'], 'Point'],
    paint: { 'circle-radius': 7, 'circle-color': color, 'circle-stroke-width': 1, 'circle-stroke-color': '#1c2927' } });
  map.addLayer({ id: cellSelection, type: 'line', source: cellSource, filter: ['==', ['get', 'id'], ''],
    paint: { 'line-color': '#ffd397', 'line-width': 3 } });
  map.addLayer({ id: cellPinSelection, type: 'circle', source: cellSource, filter: ['==', ['get', 'id'], ''],
    paint: { 'circle-radius': 10, 'circle-opacity': 0, 'circle-stroke-color': '#ffd397', 'circle-stroke-width': 3 } });
  map.addLayer({ id: siteSource, type: 'circle', source: siteSource, paint: {
    'circle-radius': 5.5, 'circle-color': '#ece6d9', 'circle-stroke-color': '#433b31', 'circle-stroke-width': 1.8,
  } });
}

export default function CandidateMap({ cells, sites, selected, camera, selectCell, selectSite }: {
  cells: Candidate[]; sites: Site[]; selected: string | null; camera: Candidate | null;
  selectCell: (id: string) => void; selectSite: (id: string) => void;
}) {
  const reduced = useReducedMotion();
  const first = cells[0]!;
  const center = useRef<[number, number]>([first.longitude, first.latitude]);
  const handlers = useRef({ selectCell, selectSite });
  useEffect(() => { handlers.current = { selectCell, selectSite }; }, [selectCell, selectSite]);

  const { containerRef, mapRef, styleRevision, state, switchBasemap } = useWorkspaceMap({
    center: center.current, initialZoom: 12.6, canvasLabel: 'Expansion candidate map. Use the candidate directory for keyboard selection.',
    installOverlays: addLayers,
    configureMap: map => {
      function hit(event: MapMouseEvent) {
        if (!map.getLayer(cellFill)) return;
        return map.queryRenderedFeatures(event.point, { layers: [siteSource, cellFill, cellPin] })[0];
      }
      map.on('mousemove', event => { map.getCanvas().style.cursor = hit(event) ? 'pointer' : ''; });
      map.on('click', event => {
        const picked = hit(event);
        const id = picked?.properties.id;
        if (!picked || typeof id !== 'string') return;
        if (picked.layer.id === siteSource) handlers.current.selectSite(id);
        else handlers.current.selectCell(id);
      });
    },
  });
  const cellsGeo = useMemo(() => cellFeatures(cells), [cells]);
  const sitesGeo = useMemo(() => siteFeatures(sites), [sites]);
  const previousCamera = useRef<Candidate | null>(null);
  const fitted = useRef(false);
  const bounds = useMemo(() => {
    const box = new LngLatBounds();
    for (const cell of cells) box.extend([cell.longitude, cell.latitude]);
    return box;
  }, [cells]);

  useEffect(() => {
    const map = mapRef.current;
    const source = map?.getSource<GeoJSONSource>(cellSource);
    if (!map || !source) return;
    void source.setData(cellsGeo).catch(() => {});
    if (!fitted.current) {
      map.fitBounds(bounds, { padding: 42, maxZoom: 15, duration: 0 });
      fitted.current = true;
    }
  }, [cellsGeo, bounds, mapRef, styleRevision]);
  useEffect(() => {
    void mapRef.current?.getSource<GeoJSONSource>(siteSource)?.setData(sitesGeo).catch(() => {});
  }, [sitesGeo, mapRef, styleRevision]);
  useEffect(() => {
    const map = mapRef.current;
    if (!map?.getLayer(cellSelection)) return;
    map.setFilter(cellSelection, ['all', ['==', ['geometry-type'], 'Polygon'], ['==', ['get', 'id'], selected ?? '']]);
    map.setFilter(cellPinSelection, ['all', ['==', ['geometry-type'], 'Point'], ['==', ['get', 'id'], selected ?? '']]);
    if (camera && camera !== previousCamera.current) map.easeTo({
      center: [camera.longitude, camera.latitude], zoom: Math.max(13.5, map.getZoom()), duration: reduced ? 0 : 380,
    });
    previousCamera.current = camera;
  }, [mapRef, styleRevision, selected, camera, reduced]);

  return <div className="workspace-map iq-candidate-map" data-selected-cell={selected ?? ''}>
    <div ref={containerRef} className="workspace-map-canvas" />
    <BasemapControl {...state} onChange={switchBasemap} />
    <button className="iq-map-fit" type="button" onClick={() => mapRef.current?.fitBounds(bounds, { padding: 42, maxZoom: 15, duration: reduced ? 0 : 380 })}>Fit candidate grid</button>
  </div>;
}
