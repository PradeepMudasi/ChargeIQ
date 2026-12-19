import { serveBuiltFrontend } from './built-frontend';
import { expect, test as base, type Page, type Route } from '@playwright/test';
import { readFileSync } from 'node:fs';

const multi: typeof import('./trip-multi-fixture.json') =
  JSON.parse(readFileSync(new URL('./trip-multi-fixture.json', import.meta.url), 'utf8'));
const fixtures: typeof import('./trip-fixtures.json') =
  JSON.parse(readFileSync(new URL('./trip-fixtures.json', import.meta.url), 'utf8'));

const origin = process.env.CHARGEIQ_TEST_BASE_URL ?? 'http://127.0.0.1:4173';
const api = origin + '/api/v1';
const style = 'https://tiles.openfreemap.org/styles/dark';
const cors = {
  'Access-Control-Allow-Origin': origin,
  'Access-Control-Allow-Methods': 'GET, POST',
  'Access-Control-Allow-Headers': 'content-type',
};
const test = base.extend<{ intercepted: string[] }>({
  intercepted: [async ({ context, baseURL }, use) => {
    const unexpected: string[] = [];
    await context.route('**/*', (route) => {
      const url = route.request().url();
      if (url === `${api}/drive/vehicles`) {
        return route.fulfill({ headers: cors, json: { compact: multi.data.vehicle } });
      }
      if (new URL(url).origin === baseURL && !new URL(url).pathname.startsWith('/api/v1/')) return serveBuiltFrontend(route);
      if (url === style) {
        return route.fulfill({ headers: cors, json: {
          version: 8, sources: {}, layers: [{ id: 'background', type: 'background', paint: { 'background-color': '#1c2631' } }],
        } });
      }
      unexpected.push(url);
      return route.abort();
    });
    await use(unexpected);
    expect(unexpected).toEqual([]);
  }, { auto: true }],
});

test.use({ launchOptions: { args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] } });

const plan = (page: Page) => page.getByRole('button', { name: 'Plan journey', exact: true });
const results = (page: Page) => page.getByRole('complementary', { name: 'Journey results' });

async function fixture(page: Page, respond: (route: Route) => Promise<void>) {
  await page.route(`${api}/drive/itineraries`, (route) => route.request().method() === 'OPTIONS'
    ? route.fulfill({ status: 204, headers: cors }) : respond(route));
}

async function fillTrip(page: Page) {
  await page.getByLabel('Origin', { exact: true }).fill('0, 0');
  await page.getByLabel('Destination', { exact: true }).fill('3, 0');
}

async function routePixels(page: Page) {
  const screenshot = await page.locator('.maplibregl-canvas').screenshot();
  return page.evaluate(async (data) => {
    const image = new Image();
    image.src = `data:image/png;base64,${data}`;
    await image.decode();
    const canvas = document.createElement('canvas');
    canvas.width = image.width;
    canvas.height = image.height;
    const ctx = canvas.getContext('2d')!;
    ctx.drawImage(image, 0, 0);
    const pixels = ctx.getImageData(0, 0, image.width, image.height).data;
    // Exact route paint, distinct from marker faces, the basemaps and controls.
    let count = 0;
    for (let offset = 0; offset < pixels.length; offset += 4) {
      if (pixels[offset] === 236 && pixels[offset + 1] === 173 && pixels[offset + 2] === 119) count++;
    }
    return count;
  }, screenshot.toString('base64'));
}

test('offers offline cities, swaps endpoints and fills example journeys without planning', async ({ page }) => {
  await page.goto('/drive/trips');
  const origin = page.getByRole('combobox', { name: 'Origin', exact: true });
  const destination = page.getByRole('combobox', { name: 'Destination', exact: true });
  await expect(origin).toHaveValue('San Francisco, CA');
  await expect(destination).toHaveValue('San Jose, CA');
  await origin.fill('Palo');
  await expect(page.getByRole('option', { name: 'Palo Alto, CA' })).toBeVisible();
  await origin.press('ArrowDown');
  await origin.press('Enter');
  await expect(origin).toHaveValue('Palo Alto, CA');
  await page.getByRole('button', { name: 'Swap origin and destination' }).click();
  await expect(origin).toHaveValue('San Jose, CA');
  await expect(destination).toHaveValue('Palo Alto, CA');
  await page.getByRole('button', { name: 'Seattle → Portland', exact: true }).click();
  await expect(origin).toHaveValue('Seattle, WA');
  await expect(destination).toHaveValue('Portland, OR');
  await page.getByRole('button', { name: 'Clear origin' }).click();
  await expect(origin).toHaveValue('');
});

test('validates inputs before making any provider-dependent request', async ({ page }) => {
  let submissions = 0;
  await fixture(page, (route) => {
    submissions++;
    return route.fulfill({ json: fixtures.direct, headers: cors });
  });
  await page.goto('/drive/trips');
  await page.getByLabel('Origin', { exact: true }).fill('200, 0');
  await page.getByRole('button', { name: 'Clear destination' }).click();
  await page.getByLabel('Starting charge (%)', { exact: true }).fill('5');
  await page.getByLabel('Usable battery (kWh)', { exact: true }).fill('0');
  await page.getByText('Charging and search options').click();
  await page.getByRole('checkbox', { name: 'J1772', exact: true }).uncheck();
  await page.getByRole('checkbox', { name: 'CCS1' }).uncheck();
  await page.getByLabel('Maximum stops', { exact: true }).fill('7');
  expect(submissions).toBe(0);
  await plan(page).click();
  await expect(page.getByRole('alert')).toContainText('Review the highlighted trip inputs');
  await expect(page.getByText('Reserve must be at or below the starting charge.')).toBeVisible();
  await expect(page.getByText('Select at least one compatible connector.')).toBeVisible();
  await expect(page.getByText('Enter a whole number from 0 to 6.')).toBeVisible();
  await expect(page.getByLabel('Origin', { exact: true })).toHaveAttribute('aria-invalid', 'true');
  await expect(page.getByLabel('Destination', { exact: true })).toHaveAttribute('aria-invalid', 'true');
  await expect(page.getByLabel('Usable battery (kWh)', { exact: true })).toHaveAttribute('aria-invalid', 'true');
  expect(submissions).toBe(0);
});

test('renders a direct journey and sends edited vehicle assumptions only on submit', async ({ page }) => {
  let submissions = 0;
  await fixture(page, (route) => {
    submissions++;
    expect(route.request().postDataJSON()).toMatchObject({
      origin: [0, 0], destination: [3, 0],
      vehicle: { usable_capacity_kwh: 50, charging_efficiency: 0.9, compatible_connectors: ['J1772', 'J1772COMBO'] },
      options: { max_stops: 4, corridor_miles: 2 },
    });
    return route.fulfill({ json: fixtures.direct, headers: cors });
  });
  await page.goto('/drive/trips');
  await fillTrip(page);
  await expect(page.getByText('Street basemap', { exact: true })).toBeVisible();
  expect(submissions).toBe(0);
  await plan(page).click();
  await expect(results(page).getByText('Provider result · cached routing')).toBeVisible();
  await expect(results(page).locator('.trip-total').getByText('200 km', { exact: true })).toBeVisible();
  await expect(results(page).getByText('34 kWh', { exact: true })).toBeVisible();
  await expect(results(page).locator('.trip-total').getByText('0 charging stops', { exact: true })).toBeVisible();
  await expect(results(page).getByRole('img', { name: /80%, 12%/ })).toBeVisible();
  await expect(page.getByRole('img', { name: 'Origin marker' })).toBeVisible();
  await expect(page.getByRole('img', { name: 'Destination marker' })).toBeVisible();
  await expect.poll(() => routePixels(page)).toBeGreaterThan(250);
  expect(submissions).toBe(1);
});

test('selects stops and registry candidates, preserving the road and selection across basemap switches', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await fixture(page, (route) => route.fulfill({ json: fixtures.single, headers: cors }));
  await page.goto('/drive/trips');
  await fillTrip(page);
  await plan(page).click();
  const stop = page.getByRole('button', { name: /^Stop 1:/ });
  await stop.click();
  await expect(stop).toHaveAttribute('aria-pressed', 'true');
  await expect(results(page).getByRole('region', { name: 'Journey timeline' }).getByText('1 charging stop', { exact: true })).toBeVisible();
  await expect(results(page).getByText('Registry candidates (3)')).toBeVisible();
  await expect(results(page).getByText('Access hours unknown', { exact: false })).toBeVisible();
  await expect.poll(() => routePixels(page)).toBeGreaterThan(250);
  const original = await page.locator('.maplibregl-canvas').elementHandle();
  for (const mode of ['offline', 'street']) {
    await page.getByRole('combobox', { name: 'Basemap' }).selectOption(mode);
    await expect(page.getByText(mode === 'street' ? 'Street basemap' : 'Offline basemap', { exact: true })).toBeVisible();
    await expect(stop).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByRole('img', { name: 'Origin marker' })).toBeVisible();
    await expect.poll(() => routePixels(page)).toBeGreaterThan(250);
    expect(await original?.evaluate((node) => node.isConnected)).toBe(true);
  }
  await page.getByLabel('Registry candidates (3)').selectOption('30');
  await expect(page.getByRole('region', { name: 'Selected registry candidate' })).toBeVisible();
  await page.getByRole('combobox', { name: 'Itinerary' }).selectOption('1');
  await expect(page.getByRole('button', { name: 'Stop 1: East Crossing', exact: true })).toHaveAttribute('aria-pressed', 'false');
  await expect(page.getByText('Unknown', { exact: true })).toBeVisible();
  await expect(results(page).getByText(/Ask host/)).toHaveCount(0);
  await page.getByRole('button', { name: 'Stop 1: East Crossing', exact: true }).click();
  await expect(results(page).getByText(/Ask host/)).toBeVisible();
});

test('refits an existing itinerary when the map switches from desktop to mobile', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await fixture(page, (route) => route.fulfill({ json: fixtures.single, headers: cors }));
  await page.goto('/drive/trips');
  await fillTrip(page);
  await plan(page).click();
  await expect(page.getByRole('heading', { name: 'Journey itinerary' })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: 'Map', exact: true }).click();
  const region = page.getByRole('region', { name: 'Journey map' });
  await expect.poll(async () => {
    const frame = await region.boundingBox();
    const markers = await Promise.all([
      region.getByRole('img', { name: 'Origin marker' }).boundingBox(),
      region.getByRole('img', { name: 'Destination marker' }).boundingBox(),
      region.getByRole('button', { name: /^Stop 1:/ }).boundingBox(),
    ]);
    return frame !== null && markers.every((marker) => marker !== null
      && marker.x >= frame.x && marker.x + marker.width <= frame.x + frame.width
      && marker.y >= frame.y && marker.y + marker.height <= frame.y + frame.height);
  }).toBe(true);
  await expect(region.getByText(fixtures.single.data.plan.itineraries[0]!.routing_attribution)).toBeVisible();
});

test('recovers a failed style swap with a warmed offline atlas and after reconnecting', async ({ page, context }) => {
  let fail = false;
  let calls = 0;
  await page.route(style, (route) => {
    calls++;
    return fail ? route.abort('internetdisconnected') : route.fallback();
  });
  await page.goto('/drive/trips');
  const basemap = page.getByRole('combobox', { name: 'Basemap' });
  await expect(page.getByText('Street basemap', { exact: true })).toBeVisible();
  expect(calls).toBe(1);
  await basemap.selectOption('offline');
  await expect(page.getByText('Offline basemap', { exact: true })).toBeVisible();
  fail = true;
  await basemap.selectOption('street');
  await expect(page.getByText('Street map unavailable. Using offline basemap.')).toBeVisible();
  await expect(basemap).toHaveValue('offline');
  fail = false;
  await context.setOffline(true);
  await context.setOffline(false);
  await expect(page.getByText('Street basemap', { exact: true })).toBeVisible();
  expect(calls).toBe(3);
  await basemap.selectOption('offline');
  await expect(page.getByText('Offline basemap', { exact: true })).toBeVisible();
  await context.setOffline(true);
  await context.setOffline(false);
  await expect(page.getByText('Offline basemap', { exact: true })).toBeVisible();
  expect(calls).toBe(3);
});

test('shows infeasibility and missing station power without inventing a timed charging stop', async ({ page }) => {
  let next = fixtures.infeasible;
  await fixture(page, (route) => route.fulfill({ json: next, headers: cors }));
  await page.goto('/drive/trips');
  await fillTrip(page);
  await plan(page).click();
  await expect(page.getByRole('heading', { name: 'Journey infeasible' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Reference road route' })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Stop 1:/ })).toHaveCount(0);
  next = fixtures.unknownPower;
  await page.getByRole('button', { name: 'Expand journey configuration' }).click();
  await plan(page).click();
  await expect(page.getByRole('heading', { name: 'Insufficient journey data' })).toBeVisible();
  await expect(results(page).getByText(/Compatible charging power is unknown/)).toBeVisible();
  await expect(page.getByRole('region', { name: 'Journey timeline' })).toHaveCount(0);
});

test('shows 503 and upstream errors without a provider retry or automatic demo', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  let calls = 0;
  await fixture(page, (route) => {
    calls++;
    if (calls === 3) return route.abort('failed');
    return route.fulfill({ status: calls === 1 ? 503 : 502, headers: cors, json: { error: calls === 1
      ? { code: 'providers_disabled', message: 'Disabled.' }
      : { code: 'provider_unavailable', message: 'The external service could not complete the operation.' } } });
  });
  await page.goto('/drive/trips');
  await fillTrip(page);
  await plan(page).click();
  await expect(page.getByRole('heading', { name: 'Live planning disabled' })).toBeVisible();
  await expect(page.getByRole('alert')).toContainText('Trip planning providers are disabled');
  await expect(page.getByText('Recorded offline example', { exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'Expand journey configuration' }).click();
  await plan(page).click();
  await expect(page.getByRole('alert')).toContainText('The external service could not complete the operation.');
  await page.getByRole('button', { name: 'Expand journey configuration' }).click();
  await plan(page).click();
  await expect(page.getByRole('heading', { name: 'Connection failed' })).toBeVisible();
  expect(calls).toBe(3);
});

test('cancels an in-flight submission and ignores its late response', async ({ page }) => {
  let calls = 0;
  let release: () => void = () => {};
  const wait = new Promise<void>((resolve) => { release = resolve; });
  await fixture(page, async (route) => {
    calls++;
    if (calls === 1) {
      await wait;
      await route.fulfill({ json: fixtures.infeasible, headers: cors }).catch(() => {});
    } else {
      await route.fulfill({ json: fixtures.direct, headers: cors });
    }
  });
  await page.goto('/drive/trips');
  await fillTrip(page);
  try {
    await plan(page).click();
    await expect.poll(() => calls).toBe(1);
    await expect(page.getByRole('button', { name: 'Planning journey…' })).toBeDisabled();
    await page.getByLabel('Destination', { exact: true }).press('Enter');
    expect(calls).toBe(1);
    await page.getByRole('button', { name: 'Cancel request' }).click();
    await plan(page).click();
    release();
    await expect(page.getByRole('heading', { name: 'Journey itinerary' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Journey infeasible' })).toHaveCount(0);
    expect(calls).toBe(2);
  } finally {
    release();
  }
});

test('keeps multi-stop provider fixtures on the journey timeline', async ({ page }) => {
  await fixture(page, (route) => route.fulfill({ json: multi, headers: cors }));
  await page.goto('/drive/trips');
  await fillTrip(page);
  await plan(page).click();
  await expect(results(page).getByRole('region', { name: 'Journey timeline' }).getByText('2 charging stops', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Stop 1: Synthetic station 101', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Stop 2: Synthetic station 102', exact: true })).toBeVisible();
});

test('opens the recorded schematic without displaying a road or making a planning request', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/drive/trips');
  await expect(page.getByText('Street basemap', { exact: true })).toBeVisible();
  await page.context().setOffline(true);
  await page.getByRole('button', { name: 'Open offline demo', exact: true }).click();
  await expect(page.getByText('Recorded offline example', { exact: true })).toBeVisible();
  await expect(page.getByText('Sequence only · not to scale')).toBeVisible();
  await expect(results(page).getByText('1 charging stop', { exact: true })).toBeVisible();
  await expect(page.locator('.maplibregl-canvas')).toHaveCount(0);
  await page.getByRole('button', { name: 'Vehicle assumptions' }).click();
  await expect(results(page).getByText('32% / 10%', { exact: true })).toBeVisible();
  await results(page).getByText('Recorded inputs', { exact: true }).click();
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: 'verification/trip-planner-desktop.png', fullPage: true, animations: 'disabled' });
});

test('keeps configuration, map and timeline usable on mobile and captures the journey', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/drive/trips');
  await expect(page.getByRole('region', { name: 'Journey map' })).toBeInViewport();
  await page.getByRole('button', { name: 'Expand journey configuration' }).click();
  await expect(plan(page)).toBeVisible();
  await page.getByRole('button', { name: 'Open offline demo', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Expand journey configuration' })).toBeVisible();
  await expect(page.locator('#trip-config-content')).toHaveAttribute('inert', '');
  await expect(plan(page)).toHaveCount(0);
  await expect(results(page).getByText('1 charging stop', { exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: 'verification/trip-planner-mobile.png', fullPage: true, animations: 'disabled' });
  await page.getByRole('button', { name: 'Route diagram', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Recorded itinerary diagram' })).toBeVisible();
  await page.getByRole('button', { name: 'Vehicle assumptions' }).click();
  await expect(results(page).getByText('32% / 10%', { exact: true })).toBeVisible();
  await page.getByRole('link', { name: 'ChargeIQ home' }).click();
  await expect(page.getByRole('link', { name: 'Trip planner', exact: true })).toBeVisible();
});
