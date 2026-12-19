import { serveBuiltFrontend } from './built-frontend';
import { expect, test as base } from '@playwright/test';
import { archivePage, registryEnvelope, registrySource, registryStation } from './station-fixtures';

const test = base.extend<{ externalRequests: string[] }>({
  externalRequests: [async ({ context, baseURL }, use) => {
    const blocked: string[] = [];
    await context.route('**/*', async (route) => {
      const url = new URL(route.request().url());
      if (url.origin === baseURL && url.pathname.startsWith('/api/v1/')) {
        return route.fulfill({ status: 500, json: { error: { code: 'unexpected_fixture_request', message: 'Unexpected local API request.' } } });
      }
      if (url.origin === baseURL) return serveBuiltFrontend(route);
      blocked.push(url.origin);
      return route.abort();
    });
    await use(blocked);
    expect(blocked).toEqual([]);
  }, { auto: true }],
});

test.use({ launchOptions: { args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] } });

const explorer = '/drive/stations';
const streetStyle = 'https://tiles.openfreemap.org/styles/dark';
const tileFailureStyle = {
  version: 8,
  sources: { street: { type: 'raster', tiles: ['https://tiles.openfreemap.org/test/{z}/{x}/{y}.png'], tileSize: 256 } },
  layers: [{ id: 'street', type: 'raster', source: 'street' }],
};
const origin = process.env.CHARGEIQ_TEST_BASE_URL ?? 'http://127.0.0.1:4173';
const apiOrigin = origin + '/api/v1';
const cors = { 'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Methods': 'GET, POST', 'Access-Control-Allow-Headers': 'content-type' };

test.beforeEach(async ({ page }) => {
  await page.route(`${apiOrigin}/intelligence/stations?**`, (route) => route.fulfill({ json: archivePage, headers: cors }));
  await page.route(`${apiOrigin}/intelligence/occupancy/profiles?**`, (route) => {
    const params = new URL(route.request().url()).searchParams;
    expect(params.getAll('filter')).toContain('season=all');
    expect(params.getAll('filter')).toContain('scope=station');
    return route.fulfill({ headers: cors, json: {
      ...archivePage, dataset: 'activity_profiles', next_offset: null,
      rows: [{ weekday: 1, hour: 12, arrivals: 20, average_arrivals_per_observed_day: 1,
        arrival_sample_days: 20, occupancy_sample_days: 20, occupancy_sample_hours: 20,
        average_observed_occupied_ports: 1.5, sufficient_coverage: true, activity_band: 'busier',
        valid_connection_count: 20, average_connection_seconds: '1800' }],
    } });
  });
  await page.route(streetStyle, (route) => route.fulfill({ headers: cors, json: {
    version: 8,
    center: [0, 0], zoom: 1,
    sources: { roads: { type: 'geojson', attribution: 'Test street tiles', data: { type: 'FeatureCollection', features: [] } } },
    layers: [{ id: 'background', type: 'background', paint: { 'background-color': '#191b20' } },
      { id: 'roads', type: 'line', source: 'roads' }],
  } }));
});

test('charts archived occupancy and arrivals with archive dates and sampled duration', async ({ page }) => {
  await page.goto(explorer);
  await page.getByRole('button', { name: /Depot Archive/ }).click();
  const history = page.getByRole('region', { name: 'Historical station intelligence' });
  await expect(history.getByRole('img', { name: /Observed occupancy by weekday and hour/ })).toBeVisible();
  await expect(history.getByText('30 min', { exact: true })).toBeVisible();
  await expect(history.getByText(/2011-07-29 to 2020-12-31/)).toBeVisible();
  await expect(history.getByText(/do not indicate current charger availability/)).toBeVisible();
  await history.getByRole('button', { name: 'Arrivals', exact: true }).click();
  await expect(history.getByRole('img', { name: /Observed arrivals by weekday and hour/ })).toBeVisible();
  await history.getByText('Inspect a weekday and hour').click();
  await expect(history.getByText('1 arrivals per observed day', { exact: true })).toBeVisible();
  await history.getByRole('combobox', { name: 'Hour', exact: true }).selectOption('1');
  await expect(history.getByText('Insufficient evidence for this period.')).toBeVisible();
});

test('selects a qualified offline city and matches the archived state', async ({ page }) => {
  await page.goto(explorer);
  const location = page.getByRole('combobox', { name: 'Station, city or coordinates' });
  await location.fill('Palo');
  await page.getByRole('option', { name: 'Palo Alto, CA' }).click();
  await expect(location).toHaveValue('Palo Alto, CA');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await expect(page.getByRole('button', { name: /Depot Archive/ })).toBeVisible();
});

test('searches the archive by coordinates, filters observed equipment, and selects a map marker', async ({ page }) => {
  await page.goto(explorer);
  await page.getByRole('combobox', { name: 'Basemap' }).selectOption('offline');
  await expect(page.getByText('Offline basemap', { exact: true })).toBeVisible();
  await expect(page.getByText('3 stations', { exact: true })).toBeVisible();

  await page.getByLabel('Station, city or coordinates').fill('-122.081, 37.45');
  await page.getByLabel('Radius (mi)').fill('1');
  await page.getByText('Filters', { exact: true }).click();
  await page.getByRole('combobox', { name: 'Connector', exact: true }).selectOption('NEMA 5-20R');
  await page.getByRole('combobox', { name: 'Observed technology' }).selectOption('Level 1');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await expect(page.getByText('1 station', { exact: true })).toBeVisible();

  const canvas = page.locator('.maplibregl-canvas');
  const bounds = (await canvas.boundingBox())!;
  const x = bounds.x + bounds.width / 2 + 145;
  const y = bounds.y + bounds.height / 2;
  let movement = 0;
  await expect.poll(async () => {
    await page.mouse.move(x + (movement++ % 2), y);
    return canvas.evaluate((node) => node.style.cursor);
  }).toBe('pointer');
  await page.mouse.click(x, y);
  await expect(page.getByRole('heading', { name: 'Depot Archive' })).toBeVisible();
  await expect(page.getByText('Recorded sessions')).toBeVisible();
  await expect(page.getByText('Archive observations only.', { exact: false })).toBeVisible();

  await page.getByRole('button', { name: 'Collapse search panel' }).click();
  await expect(page.getByRole('button', { name: 'Expand search panel' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Search', exact: true })).toBeHidden();
});

test('switches basemaps without moving the viewport or losing a selected marker', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto(explorer);
  await expect(page.getByText('Street basemap', { exact: true })).toBeVisible();
  await expect(page.getByText('Test street tiles')).toBeVisible();
  await page.getByRole('combobox', { name: 'Station, city or coordinates' }).fill('Depot');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await page.getByRole('button', { name: /Depot Archive/ }).click();
  const canvas = page.locator('.maplibregl-canvas');
  const originalCanvas = await canvas.elementHandle();
  const scale = page.locator('.maplibregl-ctrl-scale');
  const initialScale = await scale.textContent();
  await page.getByRole('button', { name: 'Zoom out' }).click();
  await expect(scale).not.toHaveText(initialScale!);
  const zoomedScale = await scale.textContent();
  const center = page.getByRole('combobox', { name: 'Station, city or coordinates' });
  await page.getByRole('button', { name: 'Use map center' }).click();
  const savedCenter = await center.inputValue();

  for (const mode of ['offline', 'street']) {
    await page.getByRole('combobox', { name: 'Basemap' }).selectOption(mode);
    await expect(page.getByText(mode === 'street' ? 'Street basemap' : 'Offline basemap', { exact: true })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Depot Archive' })).toBeVisible();
    await expect(scale).toHaveText(zoomedScale!);
    await page.getByRole('button', { name: 'Use map center' }).click();
    await expect(center).toHaveValue(savedCenter);
    expect(await originalCanvas?.evaluate((node) => node.isConnected)).toBe(true);
  }

  await page.getByRole('button', { name: 'Close station details' }).click();
  const bounds = (await canvas.boundingBox())!;
  const x = bounds.x + bounds.width / 2 + 72.5;
  const y = bounds.y + bounds.height / 2;
  let movement = 0;
  await expect.poll(async () => {
    await page.mouse.move(x + (movement++ % 2), y);
    return canvas.evaluate((node) => node.style.cursor);
  }).toBe('pointer');
  await page.mouse.click(x, y);
  await expect(page.getByRole('heading', { name: 'Depot Archive' })).toBeVisible();
});

test('falls back to the offline basemap when a street tile fails', async ({ page }) => {
  await page.route('https://tiles.openfreemap.org/test/**', (route) => route.abort('internetdisconnected'));
  await page.route(streetStyle, (route) => route.fulfill({ headers: cors, json: tileFailureStyle }));
  await page.goto(explorer);
  await expect(page.getByText('Street map unavailable. Using offline basemap.')).toBeVisible();
  await expect(page.getByRole('combobox', { name: 'Basemap' })).toHaveValue('offline');
  await expect(page.getByText('Natural Earth · offline basemap')).toBeVisible();
  await page.getByRole('button', { name: /Library Archive/ }).click();
  await expect(page.getByRole('heading', { name: 'Library Archive' })).toBeVisible();
});

test('zooms into a cluster when it is selected', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto(explorer);
  await page.getByText('Filters', { exact: true }).click();
  await page.getByRole('combobox', { name: 'Connector', exact: true }).selectOption('J1772');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await expect(page.getByText('2 stations', { exact: true })).toBeVisible();

  const canvas = page.locator('.maplibregl-canvas');
  const bounds = (await canvas.boundingBox())!;
  const x = bounds.x + bounds.width / 2 + (365 - 100) / 2;
  const y = bounds.y + bounds.height / 2 + (55 - 65) / 2;
  let movement = 0;
  await expect.poll(async () => {
    await page.mouse.move(x + (movement++ % 2), y);
    return canvas.evaluate((node) => node.style.cursor);
  }).toBe('pointer');
  const scale = page.locator('.maplibregl-ctrl-scale');
  const before = await scale.textContent();
  await page.mouse.click(x, y);
  await expect(scale).not.toHaveText(before!);
  await expect(page.getByRole('complementary', { name: /Archive$/ })).toHaveCount(0);
});

test('submits supported registry filters and separates listing details from archived observations', async ({ page }) => {
  let searches = 0;
  let details = 0;
  await page.route(`${apiOrigin}/drive/stations/nearby`, async (route) => {
    if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors });
    searches++;
    expect(route.request().postDataJSON()).toMatchObject({
      location: 'Palo Alto', radius_miles: 12, vehicle: 'touring',
      filters: { connector: 'J1772COMBO', level: 'dc_fast', access: 'public', status: 'E' },
    });
    return route.fulfill({ headers: cors, json: registryEnvelope({
      source: registrySource, total_results: 2,
      stations: [registryStation, { ...registryStation, station_id: 901002, name: 'Unverified Registry', compatibility: 'unknown' }],
    }) });
  });
  await page.route(`${apiOrigin}/drive/stations/901001`, (route) => {
    details++;
    return route.fulfill({ headers: cors, json: registryEnvelope({
      source: registrySource, station: { ...registryStation, access_hours: 'Weekdays, 8 AM–6 PM', compatibility: 'not_evaluated' },
    }) });
  });

  await page.goto(explorer);
  await page.getByRole('button', { name: 'External registry' }).click();
  expect(searches).toBe(0);
  await page.getByLabel('Place or coordinates').fill('Palo Alto');
  await page.getByLabel('Radius (mi)').fill('12');
  await page.getByText('Filters', { exact: true }).click();
  await page.getByRole('combobox', { name: 'Connector', exact: true }).selectOption('J1772COMBO');
  await page.getByRole('combobox', { name: 'Charging level' }).selectOption('dc_fast');
  await page.getByRole('combobox', { name: 'Vehicle connector compatibility' }).selectOption('touring');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await expect(page.getByRole('button', { name: /Civic Center Registry/ })).toBeVisible();
  await expect(page.getByRole('button', { name: /Unverified Registry/ })).toHaveCount(0);
  expect(details).toBe(0);
  await page.getByRole('button', { name: /Civic Center Registry/ }).click();
  await expect(page.getByRole('heading', { name: 'Civic Center Registry' })).toBeVisible();
  await expect(page.getByText('Weekdays, 8 AM–6 PM')).toBeVisible();
  await expect(page.getByText('Historical observations', { exact: true })).toBeVisible();
  await expect(page.getByRole('img', { name: /Observed occupancy by weekday and hour/ })).toBeVisible();
  await expect(page.getByText('120', { exact: true })).toBeVisible();
  await expect(page.getByText('Reported connector matches', { exact: true })).toBeVisible();
  await expect(page.getByText('Live availability, pricing, and charging speed are unverified.', { exact: false })).toBeVisible();
  expect([searches, details]).toEqual([1, 1]);
});

test('leaves unmatched and ambiguous registry listings without an archive profile', async ({ page }) => {
  await page.route(`${apiOrigin}/drive/stations/nearby`, (route) => route.fulfill({ headers: cors, json: registryEnvelope({
    total_results: 2, source: registrySource, stations: [registryStation,
      { ...registryStation, station_id: 901002, name: 'Second Registry' }],
  }) }));
  for (const [id, status] of [[901001, 'unmatched'], [901002, 'ambiguous']] as const) {
    await page.route(`${apiOrigin}/drive/stations/${id}`, (route) => route.fulfill({ headers: cors, json: registryEnvelope({
      source: registrySource, station: { ...registryStation, station_id: id, historical: {
        ...registryStation.historical, status, match: { status, confidence: null, site_id: null, reason: 'fixture', candidates: [] },
      } },
    }) }));
  }
  await page.goto(explorer);
  await page.getByRole('button', { name: 'External registry' }).click();
  await page.getByLabel('Place or coordinates').fill('-122.14, 37.44');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await page.getByRole('button', { name: /Civic Center Registry/ }).click();
  await expect(page.getByText('No verified match to the charging archive.')).toBeVisible();
  await page.getByRole('button', { name: 'Close station details' }).click();
  await page.getByRole('button', { name: /Second Registry/ }).click();
  await expect(page.getByText('Multiple historical sites matched. No profile is shown.')).toBeVisible();
  await expect(page.getByRole('img', { name: /Observed occupancy by weekday and hour/ })).toHaveCount(0);
});

test('handles empty, error, and provider-disabled registry responses', async ({ page }) => {
  let response: 'empty' | 'error' | 'disabled' = 'empty';
  await page.route(`${apiOrigin}/drive/stations/nearby`, (route) => {
    if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors });
    if (response === 'empty') return route.fulfill({ headers: cors, json: registryEnvelope({
      source: registrySource, total_results: 0, stations: [],
    }) });
    return route.fulfill({ status: response === 'disabled' ? 503 : 502, headers: cors, json: {
      error: response === 'disabled' ? { code: 'providers_disabled', message: 'Disabled.' }
        : { code: 'provider_unavailable', message: 'The external service could not complete the operation.' },
    } });
  });
  await page.goto(explorer);
  await page.getByRole('button', { name: 'External registry' }).click();
  await page.getByLabel('Place or coordinates').fill('-122.14, 37.44');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await expect(page.getByText('No stations match this search.')).toBeVisible();
  response = 'error';
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await expect(page.getByText('The external service could not complete the operation.')).toBeVisible();
  response = 'disabled';
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect(page.getByText('External station registry providers are disabled.')).toBeVisible();
  await page.getByRole('button', { name: 'Browse historical archive' }).click();
  await expect(page.getByText('3 stations', { exact: true })).toBeVisible();
});

test('keeps the map usable on mobile with the archive and homepage navigation', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto(explorer);
  await expect(page.getByRole('heading', { name: 'Station explorer' })).toBeVisible();
  await expect(page.getByText('Street basemap', { exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  const result = page.getByRole('button', { name: /Library Archive/ });
  await result.focus();
  await result.press('Enter');
  await expect(page.getByRole('heading', { name: 'Library Archive' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Search', exact: true })).toBeHidden();
  const close = page.getByRole('button', { name: 'Close station details' });
  await expect(close).toBeFocused();
  await close.press('Enter');
  await expect(result).toBeFocused();
  await page.getByRole('link', { name: 'ChargeIQ home' }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole('link', { name: 'Station explorer' })).toBeVisible();
});
