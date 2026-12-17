import { FeatureShell } from '../layouts/CinematicShell';
import type { Feature } from '../routes';

export default function MapWorkspace(props: Feature & { group: string }) {
  return <FeatureShell {...props} workspace />;
}
