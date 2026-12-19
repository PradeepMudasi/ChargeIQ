import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import type { components } from '../src/api/schema';
import { serveBuiltFrontend } from './built-frontend';

type Schema = components['schemas'];
const api = '/api/v1';
const externalBasemap = 'https://tiles.openfreemap.org';
const pathOf = (url: string) => new URL(url).pathname;

async function get<T>(request: APIRequestContext, path: string): Promise<T> {
  const response = await request.get(api + path);
  expect(response.ok()).toBe(true);
  return response.json();
}

function responseFor(page: Page, path: string) {
  return page.waitForResponse(response => pathOf(response.url()) === api + path);
}

test.use({
  reducedMotion: 'reduce',
  serviceWorkers: 'block',
  launchOptions: { args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] },
});

test.describe('Drive with the local FastAPI backend', () => {
  test.skip(process.env.CHARGEIQ_TEST_LIVE_INTELLIGENCE !== '1', 'Requires the providers-disabled local API.');
  test.beforeEach(async ({ baseURL, context, request }) => {
    const origin = new URL(baseURL!).origin;
    await context.route('**/*', route => new URL(route.request().url()).origin === origin
      ? serveBuiltFrontend(route) : route.abort());
    const ready = await get<Schema['Readiness']>(request, '/ready');
    expect(ready.status).toBe('ready');
    expect(ready.providers.nlr?.enabled).toBe(false);
    expect(ready.providers.ors?.enabled).toBe(false);
  });

  test('matches archived station details to the published directory and occupancy profile', async ({ page, request }) => {
    const directory = await get<{ rows: Schema['StationsRow'][]; content_id: string }>(
      request, '/intelligence/stations?filter=geo_eligible%3Dtrue&limit=500',
    );
    const namesakes = directory.rows.filter(row => row.station_name === 'PALO ALTO CA / RINCONADA LIB 1');
    expect(namesakes).toHaveLength(2);
    const station = namesakes.find(row => row.sessions === 4895)!;
    const directoryResponse = responseFor(page, '/intelligence/stations');
    await page.goto('/drive/stations');
    expect((await directoryResponse).ok()).toBe(true);
    const results = page.getByRole('region', { name: 'Station results' });
    await expect(results.getByRole('status')).toHaveText(directory.rows.length + ' stations');
    const search = page.getByRole('combobox', { name: 'Station, city or coordinates' });
    await search.fill('No such archived station');
    await page.getByRole('button', { name: 'Search', exact: true }).click();
    await expect(results.getByText('No stations match this search.')).toBeVisible();
    await search.fill(station.station_name!);
    await page.getByRole('button', { name: 'Search', exact: true }).click();
    for (const row of namesakes) {
      await expect(results.getByRole('button', { name: new RegExp('Device ' + row.station_id!.slice(0, 12)) })).toBeVisible();
    }
    const profileResponse = responseFor(page, '/intelligence/occupancy/profiles');
    await results.getByRole('button', { name: new RegExp('Device ' + station.station_id!.slice(0, 12)) }).click();
    const profile = await profileResponse;
    expect(profile.ok()).toBe(true);
    expect(new URL(profile.url()).searchParams.getAll('filter')).toContain('station_id=' + station.station_id);
    const body: { rows: Schema['ActivityProfilesRow'][]; content_id: string } = await profile.json();
    expect(body.content_id).toBe(directory.content_id);
    const history = page.getByRole('region', { name: 'Historical station intelligence' });
    const recordedSessions = history.locator('div')
      .filter({ has: page.getByText('Recorded sessions', { exact: true }) }).locator('dd');
    await expect(recordedSessions).toHaveText('4,895');
    await expect(history.getByText('49,160.7 kWh', { exact: true })).toBeVisible();
    await expect(history.getByText(/do not indicate current charger availability/)).toBeVisible();
    await history.getByRole('button', { name: 'Arrivals', exact: true }).click();
    await history.getByText('Inspect a weekday and hour').click();
    const cell = body.rows.find(row => row.sufficient_coverage && row.average_arrivals_per_observed_day != null)!;
    await history.getByRole('combobox', { name: 'Day', exact: true }).selectOption(String(cell.weekday));
    await history.getByRole('combobox', { name: 'Hour', exact: true }).selectOption(String(cell.hour));
    const arrivals = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 }).format(cell.average_arrivals_per_observed_day!);
    await expect(history.getByText(arrivals + ' arrivals per observed day', { exact: true })).toBeVisible();

    await page.getByRole('button', { name: 'Close station details' }).click();
    await page.getByRole('button', { name: 'External registry', exact: true }).click();
    await page.getByRole('combobox', { name: 'Place or coordinates' }).fill('-122.138863, 37.445496');
    const registryResponse = responseFor(page, '/drive/stations/nearby');
    await page.getByRole('button', { name: 'Search', exact: true }).click();
    const registry = await registryResponse;
    expect(registry.status()).toBe(503);
    expect(await registry.json()).toMatchObject({ error: { code: 'providers_disabled' } });
    await expect(results.getByText('External station registry providers are disabled.')).toBeVisible();
  });

  test('uses real vehicle estimates and transfers the configured vehicle to Trip Planner', async ({ page }) => {
    const firstResponse = responseFor(page, '/drive/vehicle-calculations');
    await page.goto('/drive/vehicle-calculator');
    const first = await firstResponse;
    expect(first.ok()).toBe(true);
    expect(await first.json()).toMatchObject({
      data_kind: 'vehicle_estimate',
      trip: { driving_energy_kwh: 21.25, no_stop_arrival_soc_percent: 37.5 },
      charging: { battery_energy_added_kwh: 5, cost_usd: null },
    });
    await expect(page.getByText('205.9 km', { exact: true })).toBeVisible();
    await expect(page.getByText('37.5%', { exact: true })).toBeVisible();
    await expect(page.getByText('Unknown', { exact: true })).toBeVisible();
    await page.getByLabel('Journey distance (km)').fill('300');
    await page.getByLabel('Electricity price (USD/kWh)').fill('0.36');
    const nextResponse = responseFor(page, '/drive/vehicle-calculations');
    await page.getByRole('button', { name: 'Calculate estimates' }).click();
    const next = await nextResponse;
    expect(next.request().postDataJSON()).toMatchObject({ distance_m: 300_000, rate_usd_per_kwh: 0.36 });
    const { trip } = await next.json();
    expect(trip.no_stop_feasible).toBe(false);
    expect(trip.reserve_shortfall_kwh).toBeCloseTo(16, 12);
    await expect(page.getByText('16 kWh', { exact: true })).toBeVisible();
    await expect(page.getByText('$2.00', { exact: true })).toBeVisible();
    await page.getByLabel('Vehicle profile').selectOption('touring');
    await expect(page.getByLabel('Usable battery (kWh)')).toHaveValue('78');
    await page.getByRole('link', { name: 'Use vehicle in Trip Planner' }).click();
    await expect(page.getByLabel('Usable battery (kWh)')).toHaveValue('78');
  });

  test('validates trip coordinates and keeps the recorded itinerary accessible offline', async ({ page, context }, info) => {
    const providerPaths: string[] = [];
    const browserBasemapAttempts: string[] = [];
    page.on('request', request => {
      const url = new URL(request.url());
      if (url.origin === externalBasemap) browserBasemapAttempts.push(url.pathname);
      if (url.pathname.startsWith(api + '/drive/') && url.pathname !== api + '/drive/vehicles') providerPaths.push(url.pathname);
    });
    const presetsResponse = responseFor(page, '/drive/vehicles');
    await page.goto('/drive/trips');
    expect((await presetsResponse).ok()).toBe(true);
    const origin = page.getByLabel('Origin', { exact: true });
    const destination = page.getByLabel('Destination', { exact: true });
    const plan = page.getByRole('button', { name: 'Plan journey', exact: true });
    await origin.fill('181, 0');
    await destination.fill('-121.883844, 37.354559');
    await plan.click();
    await expect(page.getByText(/longitude.*latitude/i).first()).toBeVisible();
    expect(providerPaths).toEqual([]);
    await origin.fill('-122.431272, 37.778008');
    const planResponse = responseFor(page, '/drive/itineraries');
    await plan.click();
    const response = await planResponse;
    expect(response.request().postDataJSON()).toMatchObject({
      origin: [-122.431272, 37.778008], destination: [-121.883844, 37.354559],
    });
    expect(response.status()).toBe(503);
    expect(await response.json()).toMatchObject({ error: { code: 'providers_disabled' } });
    await expect(page.getByRole('heading', { name: 'Live planning disabled' })).toBeVisible();
    await context.setOffline(true);
    await page.getByRole('button', { name: 'Open offline demonstration', exact: true }).click();
    await expect(page.getByRole('region', { name: 'Recorded itinerary diagram' })).toContainText('AFDC 236309');
    await expect(page.getByRole('img', { name: /Battery progression/ }).getByText('77.6 km', { exact: true })).toBeVisible();
    await expect(page.getByText('Recorded offline example', { exact: true })).toBeVisible();
    expect(providerPaths).toEqual([api + '/drive/itineraries']);
    await info.attach('request-accounting', { contentType: 'application/json', body: JSON.stringify({
      blockedBasemapAttempts: browserBasemapAttempts, localProviderRequests: providerPaths,
    }) });
  });
});
