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
      if (url.origin === baseURL) return route.continue();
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
const apiOrigin = 'http://127.0.0.1:4173/api/v1';
const cors = { 'Access-Control-Allow-Origin': 'http://127.0.0.1:4173', 'Access-Control-Allow-Methods': 'GET, POST', 'Access-Control-Allow-Headers': 'content-type' };

test.beforeEach(async ({ page }) => {
  await page.route(`${apiOrigin}/intelligence/stations?**`, (route) => route.fulfill({ json: archivePage, headers: cors }));
  await page.route(streetStyle, (route) => route.fulfill({ headers: cors, json: {
    version: 8,
    center: [0, 0], zoom: 1,
    sources: { roads: { type: 'geojson', attribution: 'Test street tiles', data: { type: 'FeatureCollection', features: [] } } },
    layers: [{ id: 'background', type: 'background', paint: { 'background-color': '#191b20' } },
      { id: 'roads', type: 'line', source: 'roads' }],
  } }));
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
  await expect(page.getByText('120', { exact: true })).toBeVisible();
  await expect(page.getByText('Reported connector matches', { exact: true })).toBeVisible();
  await expect(page.getByText('Live availability, pricing, and charging speed are unverified.', { exact: false })).toBeVisible();
  expect([searches, details]).toEqual([1, 1]);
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
  await page.getByRole('button', { name: /Library Archive/ }).click();
  await expect(page.getByRole('heading', { name: 'Library Archive' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Search', exact: true })).toBeHidden();
  await page.getByRole('button', { name: 'Close station details' }).click();
  await page.getByRole('link', { name: 'ChargeIQ home' }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole('link', { name: 'Station explorer' })).toBeVisible();
});
