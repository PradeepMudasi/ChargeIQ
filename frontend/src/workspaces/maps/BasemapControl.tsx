import { Layers3 } from 'lucide-react';
import type { Basemap } from './useWorkspaceMap';
import './workspace-map.css';

export function BasemapControl({ basemap, status, fallback, onChange }: {
  basemap: Basemap; status: 'loading' | 'ready' | 'unavailable'; fallback: boolean;
  onChange: (basemap: Basemap) => void;
}) {
  return (
    <div className="workspace-basemap-control">
      <label>
        <Layers3 size={15} aria-hidden="true" />
        <select aria-label="Basemap" value={basemap} onChange={(event) => onChange(event.target.value === 'street' ? 'street' : 'offline')}>
          <option value="street">Street map</option>
          <option value="offline">Offline map</option>
        </select>
      </label>
      <p role="status">
        {status === 'unavailable' ? 'Map rendering unavailable' : status === 'loading' ? 'Loading basemap…'
          : fallback ? 'Street map unavailable. Using offline basemap.' : basemap === 'street' ? 'Street basemap' : 'Offline basemap'}
      </p>
    </div>
  );
}
