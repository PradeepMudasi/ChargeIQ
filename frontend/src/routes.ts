export type Feature = {
  path: string;
  title: string;
  description: string;
  workspace?: boolean;
};

export const featureGroups = [
  {
    title: 'Drive',
    primary: [
      { path: '/drive/stations', title: 'Station explorer', workspace: true, description: 'Find charging stations and inspect registry listings.' },
      { path: '/drive/trips', title: 'Trip planner', workspace: true, description: 'Plan electric journeys and evaluate charging stops.' },
      { path: '/drive/vehicle-calculator', title: 'Vehicle calculator', workspace: true, description: 'Estimate energy use, range, and charging time.' },
    ],
  },
  {
    title: 'Intelligence',
    primary: [
      { path: '/intelligence/demand', title: 'Demand analytics', description: 'Explore historical charging demand and arrival patterns.' },
      { path: '/intelligence/forecasting', title: 'Forecasting', description: 'Review historical forecasts and held-out model predictions.' },
      { path: '/intelligence/infrastructure', title: 'Infrastructure planning', description: 'Explore archived evidence and model capacity scenarios.' },
    ],
    additional: [
      { path: '/intelligence/stations', title: 'Station performance', description: 'Compare archived activity across stations.' },
      { path: '/intelligence/geography', title: 'Site geography', workspace: true, description: 'Explore the geography of archived charging sites.' },
      { path: '/intelligence/occupancy', title: 'Occupancy and activity', description: 'Review connected-port occupancy and recurring activity patterns.' },
      { path: '/intelligence/network', title: 'Network evolution', description: 'Follow changes in the historical charging network.' },
      { path: '/intelligence/anomalies', title: 'Anomalies', description: 'Explore unusual patterns in the archived observations.' },
      { path: '/intelligence/sustainability', title: 'Sustainability', description: 'Review source-reported environmental estimates and coverage.' },
      { path: '/intelligence/revenue', title: 'Revenue', description: 'Review historical fees by currency and coverage.' },
    ],
  },
  {
    title: 'Engineering',
    primary: [
      { path: '/engineering/architecture', title: 'System architecture', description: 'Trace the analytical pipeline and serving architecture.' },
      { path: '/engineering/benchmarks', title: 'Benchmarks', description: 'Explore engine trials and Spark optimization measurements.' },
      { path: '/engineering/data-models', title: 'Data and models', description: 'Review provenance, data quality, reconciliation, and model evaluation.' },
    ],
  },
] satisfies { title: string; primary: Feature[]; additional?: Feature[] }[];

export const features = featureGroups.flatMap(({ title, primary, additional }) =>
  [...primary, ...(additional ?? [])].map((feature: Feature) => ({ ...feature, group: title })),
);
