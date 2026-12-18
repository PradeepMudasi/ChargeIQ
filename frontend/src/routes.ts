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
      { path: '/intelligence/overview', title: 'Network overview', workspace: true, description: 'Read a historical portrait of charging activity and the infrastructure observed in the archive.' },
      { path: '/intelligence/demand', title: 'Demand analytics', workspace: true, description: 'Follow charging sessions and delivered energy across the Pacific calendar.' },
      { path: '/intelligence/forecasting', title: 'Forecasting', workspace: true, description: 'Compare day-ahead charging forecasts with actual outcomes and seasonal baselines.' },
    ],
    additional: [
      { path: '/intelligence/stations', title: 'Station analytics', workspace: true, description: 'Rank and compare individual charging device records across their observed histories.' },
      { path: '/intelligence/geography', title: 'Site geography', workspace: true, description: 'Explore the geography of archived charging sites.' },
      { path: '/intelligence/occupancy', title: 'Occupancy analytics', workspace: true, description: 'Inspect historical connected-port activity across the network and individual devices.' },
      { path: '/intelligence/infrastructure', title: 'Infrastructure planning', workspace: true, description: 'Explore archived candidate cells and compare infrastructure rankings under different assumptions.' },
      { path: '/intelligence/simulator', title: 'Scenario simulator', workspace: true, description: 'Compare hypothetical service capacity, expansion costs, and emissions under explicit planning assumptions.' },
      { path: '/intelligence/reports', title: 'Reports', workspace: true, description: 'Generate and download analytical reports with selected scenario and ranking configurations.' },
      { path: '/intelligence/network', title: 'Network evolution', workspace: true, description: 'Trace changes in observed charging devices, ports, and historical charging activity.' },
      { path: '/intelligence/anomalies', title: 'Anomaly detection', workspace: true, description: 'Inspect archived spikes and drops against earlier observations from the same weekday.' },
      { path: '/intelligence/sustainability', title: 'Sustainability & recorded economics', workspace: true, description: 'Explore delivered energy, source-estimated environmental savings, and recorded fees by currency.' },
    ],
  },
  {
    title: 'Engineering',
    primary: [
      { path: '/engineering/architecture', title: 'System architecture', workspace: true, description: 'Trace independent analytics, historical models, the validated serving layer, and external transportation data flows.' },
      { path: '/engineering/benchmarks', title: 'Benchmarks', workspace: true, description: 'Compare published engine trials, inspect Spark experiments, and explore the admission-control measurements.' },
      { path: '/engineering/data-models', title: 'Data and models', workspace: true, description: 'Inspect dataset quality, temporal leakage controls, reconciliation, and the active serving snapshot.' },
    ],
  },
] satisfies { title: string; primary: Feature[]; additional?: Feature[] }[];

export const features = featureGroups.flatMap(({ title, primary, additional }) =>
  [...primary, ...(additional ?? [])].map((feature: Feature) => ({ ...feature, group: title })),
);
