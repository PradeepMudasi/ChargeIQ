import { serveBuiltFrontend } from './built-frontend';
import { expect, test, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';

const samples: typeof import('./calculator-fixtures.json') =
  JSON.parse(readFileSync(new URL('./calculator-fixtures.json', import.meta.url), 'utf8'));
const calculationPath = '/api/v1/drive/vehicle-calculations';
const mapStyle = 'https://tiles.openfreemap.org/styles/dark';
const calculate = (page: Page) => page.getByRole('button', { name: 'Calculate estimates' });

test.beforeEach(async ({ context, baseURL }) => {
  await context.route('**/*', (route) => {
    const url = new URL(route.request().url());
    if (url.origin === baseURL) {
      if (url.pathname === '/api/v1/drive/vehicles') return route.fulfill({ json: samples.presets });
      if (url.pathname === calculationPath) {
        const request = route.request().postDataJSON();
        const reference = request.distance_m === 300000 ? samples.shortfall : request.distance_m === 0 ? samples.boundary
          : request.vehicle.usable_capacity_kwh === 78 ? samples.transferred : samples.default;
        expect(request).toMatchObject(reference.request);
        return route.fulfill({ json: reference.response });
      }
      if (url.pathname.startsWith('/api/')) return route.abort();
      return serveBuiltFrontend(route);
    }
    if (url.href === mapStyle) return route.fulfill({ json: { version: 8, sources: {}, layers: [] } });
    return route.abort();
  });
});

test('uses backend reference values and clearly marks a missing charging price', async ({ page }) => {
  await page.goto('/drive/vehicle-calculator');
  await expect(page.getByRole('heading', { name: 'Vehicle calculator' })).toBeVisible();
  await expect(page.getByText('205.9 km', { exact: true })).toBeVisible();
  await expect(page.getByText(/235.3 km to empty/)).toBeVisible();
  await expect(page.getByText('37.5%', { exact: true })).toBeVisible();
  await expect(page.getByText('5 kWh', { exact: true })).toBeVisible();
  await expect(page.getByText('Unknown', { exact: true })).toBeVisible();
  await page.getByLabel('Journey distance (km)').fill('300');
  await page.getByLabel('Electricity price (USD/kWh)').fill('0.36');
  await calculate(page).click();
  await expect(page.getByText('Charging needed to arrive with reserve')).toBeVisible();
  await expect(page.getByText('Depleted before arrival')).toBeVisible();
  await expect(page.getByText('16 kWh', { exact: true })).toBeVisible();
  await expect(page.getByText('$2.00', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Reset' }).click();
  await expect(page.getByLabel('Journey distance (km)')).toHaveValue('125');
  await expect(page.getByText('37.5%', { exact: true })).toBeVisible();
});

test('validates custom settings, accepts zero-distance and reserve equality, and transfers the vehicle', async ({ page }) => {
  const providers: string[] = [];
  page.on('request', (request) => {
    if (request.url().includes('/drive/itineraries') || request.url().includes('/drive/geocode')) providers.push(request.url());
  });
  await page.goto('/drive/vehicle-calculator');
  await page.getByLabel('Vehicle profile').selectOption('touring');
  await expect(page.getByLabel('Usable battery (kWh)')).toHaveValue('78');
  await page.getByLabel('Starting charge (%)').fill('85');
  await page.getByLabel('Minimum reserve (%)').fill('86');
  await calculate(page).click();
  await expect(page.getByText('Reserve must be at or below the starting charge.')).toBeVisible();
  await page.getByLabel('Minimum reserve (%)').fill('85');
  await page.getByLabel('Journey distance (km)').fill('0');
  await page.getByLabel('Electricity price (USD/kWh)').fill('0');
  await calculate(page).click();
  await expect(page.getByText('Meets the minimum reserve')).toBeVisible();
  await expect(page.getByText('Starting charge already meets this target.')).toBeVisible();
  await expect(page.getByText('$0.00', { exact: true })).toBeVisible();
  await page.getByRole('link', { name: 'Use vehicle in Trip Planner' }).click();
  await expect(page.getByLabel('Usable battery (kWh)')).toHaveValue('78');
  await expect(page.getByLabel('Minimum reserve (%)')).toHaveValue('85');
  await page.getByRole('link', { name: 'Open in vehicle calculator' }).click();
  await expect(page.getByText('Vehicle settings imported from Trip Planner.')).toBeVisible();
  await expect(page.getByLabel('Minimum reserve (%)')).toHaveValue('85');
  expect(providers).toEqual([]);
});

test('fits the mobile viewport and disables estimate animation for reduced motion', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/drive/vehicle-calculator');
  const range = page.getByText('205.9 km', { exact: true });
  await expect(range).toBeVisible();
  await expect(range).toHaveCSS('animation-name', 'none');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});
