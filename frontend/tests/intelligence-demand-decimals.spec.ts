import { expect, test } from '@playwright/test';
import { createServer } from 'vite';
import type { groupDemand as aggregateDemand } from '../src/workspaces/intelligence/data';
import { serveBuiltFrontend } from './built-frontend';

test('aggregates archive energy exactly at 12 decimal places', async () => {
  const vite = await createServer({ configFile: false, server: { middlewareMode: true, ws: false } });
  try {
    const { groupDemand } = await vite.ssrLoadModule('/src/workspaces/intelligence/data.ts') as {
      groupDemand: typeof aggregateDemand;
    };
    const rows = [
      { label: 'exact', sessions: 1, total_energy_kwh: '9007199254740993.123456789012' },
      { label: 'exact', sessions: 2, total_energy_kwh: '-9007199254740993.123456789011' },
      { label: 'exact', sessions: null, total_energy_kwh: '20e-13' },
      { label: 'negative', sessions: 1, total_energy_kwh: '-1.25E+1' },
      { label: 'negative', sessions: 1, total_energy_kwh: '0.1' },
      { label: 'zero', sessions: 0, total_energy_kwh: '0E-12' },
      { label: 'zero', sessions: null, total_energy_kwh: '-0.000' },
      { label: 'missing', sessions: null, total_energy_kwh: null },
    ];

    expect(groupDemand(rows, row => row.label)).toEqual([
      { label: 'exact', sessions: 3, total_energy_kwh: '0.000000000003' },
      { label: 'negative', sessions: 2, total_energy_kwh: '-12.400000000000' },
      { label: 'zero', sessions: 0, total_energy_kwh: '0.000000000000' },
      { label: 'missing', sessions: null, total_energy_kwh: null },
    ]);
    expect(() => groupDemand([
      { sessions: 1, total_energy_kwh: '1E-13' },
    ], () => 'sub-scale')).toThrow('The archive returned an unexpected response.');
  } finally {
    await vite.close();
  }
});

const profile = [
  { weekday: 1, hour: 8, arrivals: 2, arrival_energy_kwh: '0E-12' },
  { weekday: 1, hour: 9, arrivals: 3, arrival_energy_kwh: '1.25E+1' },
  { weekday: 7, hour: 8, arrivals: 1, arrival_energy_kwh: null },
];

test.describe('archive charts with scientific notation', () => {
  test.beforeEach(async ({ baseURL, context }) => {
    const origin = new URL(baseURL!).origin;
    const prefix = '/api/v1/intelligence/';
    await context.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.origin !== origin) return route.abort();
      if (url.pathname === '/api/v1/engineering/provenance') {
        return route.fulfill({ json: { content_id: 'decimal-fixture', datasets: {} } });
      }
      if (!url.pathname.startsWith(prefix)) {
        return url.pathname.startsWith('/api/') ? route.abort() : serveBuiltFrontend(route);
      }
      const dataset = url.pathname.slice(prefix.length);
      return route.fulfill({ json: {
        dataset, content_id: 'decimal-fixture', coverage: {}, next_offset: null,
        rows: dataset === 'occupancy/profiles' ? profile : [],
      } });
    });
  });

  test('Demand displays aggregated weekday energy', async ({ page }) => {
    await page.goto('/intelligence/demand');
    await page.getByRole('group', { name: 'Demand metric' }).getByRole('button', { name: 'Energy (kWh)' }).click();
    const chart = page.getByRole('slider', { name: 'Inspect weekday' });
    await chart.press('Home');
    await expect(chart).toHaveAttribute('aria-valuetext', 'Mon, Energy (kWh) 12.5 kWh');
  });

  test('Overview displays aggregated weekday arrivals', async ({ page }) => {
    await page.goto('/intelligence/overview');
    const chart = page.getByRole('slider', { name: 'Inspect day type' });
    await chart.press('Home');
    await expect(chart).toHaveAttribute('aria-valuetext', 'Weekdays, Arrivals 5 sessions');
  });
});
