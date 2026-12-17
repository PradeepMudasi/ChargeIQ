import type { Feature, FeatureCollection, Geometry, LineString } from 'geojson';
import type { StyleSpecification } from 'maplibre-gl';
import { feature } from 'topojson-client';
import type { GeometryCollection, Topology } from 'topojson-specification';
import atlasUrl from 'world-atlas/countries-50m.json?url';

export const customMapStyle = import.meta.env.VITE_STATION_MAP_STYLE_URL?.trim() || undefined;
export const detailGridId = 'chargeiq-detail-grid';

const graticule: FeatureCollection<LineString> = {
  type: 'FeatureCollection',
  features: [],
};

function gridLine(coordinates: number[][]): Feature<LineString> {
  return { type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates } };
}

for (let latitude = -80; latitude <= 80; latitude += 10) {
  graticule.features.push(gridLine([[-180, latitude], [180, latitude]]));
}
for (let longitude = -180; longitude < 180; longitude += 10) {
  graticule.features.push(gridLine([[longitude, -84], [longitude, 84]]));
}

export function detailGrid(west: number, south: number, east: number, north: number): FeatureCollection<LineString> {
  const features: Feature<LineString>[] = [];
  const step = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5]
    .find((value) => value >= Math.max(east - west, north - south) / 10) ?? 10;
  for (let longitude = Math.ceil(west / step) * step; longitude <= east; longitude += step) {
    features.push(gridLine([[longitude, south], [longitude, north]]));
  }
  for (let latitude = Math.ceil(south / step) * step; latitude <= north; latitude += step) {
    features.push(gridLine([[west, latitude], [east, latitude]]));
  }
  return { type: 'FeatureCollection', features };
}

export async function offlineMapStyle(signal: AbortSignal): Promise<StyleSpecification> {
  let countries: FeatureCollection<Geometry> | undefined;
  try {
    const response = await fetch(atlasUrl, { signal });
    if (response.ok) {
      const atlas = await response.json() as Topology<{ countries: GeometryCollection }>;
      countries = feature(atlas, atlas.objects.countries);
    }
  } catch (error) {
    if (signal.aborted) throw error;
  }

  return {
    version: 8,
    sources: {
      grid: { type: 'geojson', data: graticule },
      [detailGridId]: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
      ...(countries && {
        land: {
          type: 'geojson', data: countries,
          attribution: 'Natural Earth · offline basemap',
        },
      }),
    },
    layers: [
      { id: 'water', type: 'background', paint: { 'background-color': '#101d25' } },
      ...(countries ? [
        { id: 'land', type: 'fill', source: 'land', paint: { 'fill-color': '#233336' } },
        { id: 'borders', type: 'line', source: 'land', paint: { 'line-color': '#425958', 'line-width': 0.8 } },
      ] as const : []),
      { id: 'grid', type: 'line', source: 'grid', maxzoom: 8, paint: { 'line-color': '#557273', 'line-opacity': 0.28 } },
      { id: detailGridId, type: 'line', source: detailGridId, minzoom: 8, paint: { 'line-color': '#628181', 'line-opacity': 0.26 } },
    ],
  };
}
