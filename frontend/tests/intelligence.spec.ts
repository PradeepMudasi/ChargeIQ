import { serveBuiltFrontend } from './built-frontend';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import path from 'node:path';

const live = process.env.CHARGEIQ_TEST_LIVE_INTELLIGENCE === '1';
const capture = process.env.CHARGEIQ_CAPTURE_INTELLIGENCE === '1';
const artifacts = path.resolve(process.env.CHARGEIQ_TEST_CAPTURE_DIR ?? 'verification', 'phase11b2a');
const api = 'http://127.0.0.1:8000/api/v1';
const headings = ['Network overview', 'Demand analytics', 'Station analytics', 'Occupancy analytics'];
const views = ['overview', 'demand', 'stations', 'occupancy'];

async function localOnly(context: BrowserContext) {
  await context.route('**/*', route => new URL(route.request().url()).hostname === '127.0.0.1'
    ? serveBuiltFrontend(route) : route.abort());
}

async function ready(page: Page, view: string) {
  if (view === 'overview') {
    await expect(page.getByText('259,411', { exact: true })).toBeVisible();
    await expect(page.getByRole('slider', { name: 'Inspect day type' })).toBeVisible();
  } else if (view === 'demand') {
    await expect(page.getByText('3444 observed days', { exact: false })).toBeVisible();
    await expect(page.getByRole('slider', { name: 'Inspect hour of day' })).toBeVisible();
  } else if (view === 'stations') {
    await expect(page.getByRole('table', { name: 'Ranked device directory' })).toBeVisible();
  } else {
    await expect(page.getByRole('region', { name: /Occupancy heatmap/ })).toBeVisible();
    await expect(page.getByRole('slider', { name: 'Inspect recorded occupancy hour' })).toBeVisible();
  }
}

test.describe('Intelligence using the local validated snapshot', () => {
  test.skip(!live, 'Set CHARGEIQ_TEST_LIVE_INTELLIGENCE=1 and start FastAPI on port 8000.');
  test.beforeEach(async ({ context }) => { await localOnly(context); });

  test('reconciles the overview and shows dataset coverage', async ({ page, request }) => {
    const readiness = await (await request.get(api + '/ready')).json();
    expect(readiness.providers.nlr.enabled).toBe(false);
    expect(readiness.providers.ors.enabled).toBe(false);
    const evidence = await (await request.get(api + '/engineering/reconciliation')).json();
    expect(evidence).toMatchObject({ status: 'reconciled', sessions: 259411, daily_rows: 3444, stations: 83, sites: 13, network_peak_occupied_ports: 45 });
    expect(Number(evidence.total_energy_kwh)).toBe(2216493.714656);
    const hourly = await (await request.get(api + '/intelligence/demand/hourly')).json();
    expect(hourly.rows).toHaveLength(24);
    expect(hourly.rows.reduce((count: number, row: { sessions: number }) => count + row.sessions, 0)).toBe(evidence.sessions);
    const external: string[] = [];
    await page.route('**/*', route => {
      if (new URL(route.request().url()).hostname === '127.0.0.1') return serveBuiltFrontend(route);
      external.push(route.request().url());
      return route.abort();
    });
    await page.goto('/intelligence/overview');
    await ready(page, 'overview');
    for (const value of ['2,216,493.71', '83', '139', '13']) await expect(page.getByText(value, { exact: true })).toBeVisible();
    await expect(page.getByText('Jul 29, 2011 – Dec 31, 2020 · Pacific time')).toBeVisible();
    await page.getByText('Coverage and provenance').click();
    await expect(page.getByText('2,216,493.714656 kWh', { exact: true })).toBeVisible();
    await expect(page.getByText('3,444 daily groups · 24 hourly groups', { exact: false })).toBeVisible();
    expect(external).toEqual([]);
  });

  test('filters demand, switches metric, zooms and inspects a bucket', async ({ page }) => {
    await page.goto('/intelligence/demand');
    await ready(page, 'demand');
    await page.getByRole('button', { name: 'Energy (kWh)', exact: true }).first().click();
    const trend = page.getByRole('slider', { name: 'Inspect charging activity' });
    await expect(trend).toHaveAttribute('aria-valuetext', /Energy \(kWh\)/);
    await page.getByRole('button', { name: 'Zoom in' }).click();
    await expect(page.getByRole('button', { name: 'Reset zoom' })).toBeEnabled();
    await trend.press('ArrowLeft');
    await page.getByRole('button', { name: 'Monthly', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Monthly charging activity' })).toBeVisible();
    await page.getByRole('button', { name: 'Yearly', exact: true }).click();
    await expect(page.getByText('10 observed years', { exact: false })).toBeVisible();
    await page.getByLabel('From date').fill('2019-10-01');
    await page.getByLabel('Through date').fill('2019-10-07');
    await page.getByRole('button', { name: 'Apply dates' }).click();
    await page.getByRole('button', { name: 'Daily', exact: true }).click();
    await expect(page.getByText('7 observed days', { exact: false })).toBeVisible();
    const station = page.getByLabel('Device record');
    await station.selectOption({ index: 1 });
    await expect(page.getByRole('heading', { name: 'Monthly charging activity' })).toBeVisible();
    await expect(page.getByRole('slider', { name: 'Inspect charging activity' })).toBeVisible();
    await page.getByLabel('From month').fill('2030-01');
    await page.getByLabel('Through month').fill('2030-02');
    await page.getByRole('button', { name: 'Apply dates' }).click();
    await expect(page.getByText('No observations in this selection.').first()).toBeVisible();
  });

  test('compares identifiable device records and opens the selected archive record', async ({ page }) => {
    await page.goto('/intelligence/stations');
    await ready(page, 'stations');
    const directory = page.getByRole('table', { name: 'Ranked device directory' });
    await directory.getByRole('checkbox').nth(0).check();
    await directory.getByRole('checkbox').nth(1).check();
    const comparison = page.getByRole('table', { name: 'Selected records' });
    await expect(comparison.locator('tbody tr')).toHaveCount(2);
    await expect(comparison.getByText(/\d+ (h| min)/).first()).toBeVisible();
    const link = comparison.getByRole('link', { name: 'Open in Explorer' }).first();
    const target = await link.getAttribute('href');
    const station = await comparison.locator('tbody tr th strong').first().textContent();
    expect(target).toMatch(/archive=[a-f\d]{60,}/);
    await link.click();
    await expect(page).toHaveURL(/drive\/stations\?archive=/);
    await expect(page.getByRole('heading', { name: station! }).first()).toBeVisible();
    await page.goBack();
    await page.getByRole('searchbox').fill('no such device');
    await expect(page.getByText('No device records match this search.')).toBeVisible();
  });

  test('inspects seasonal heatmap evidence and applies occupancy filters', async ({ page }) => {
    await page.goto('/intelligence/occupancy');
    await ready(page, 'occupancy');
    await expect(page.getByText('45', { exact: true })).toBeVisible();
    const cell = page.locator('[data-cell="12"]');
    await cell.click();
    await cell.press('ArrowRight');
    await expect(page.locator('[data-cell="13"]')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByText('Mon · 13:00 Pacific')).toBeVisible();
    await page.getByLabel('Season').selectOption('winter');
    await expect(page.locator('[data-cell="12"]')).toBeVisible();
    await page.getByLabel('Device record').selectOption({ index: 1 });
    await page.getByLabel('From date').fill('2019-10-01');
    await page.getByLabel('Through date').fill('2019-10-03');
    await page.getByRole('button', { name: 'Apply dates' }).click();
    await expect(page.getByText('Oct 1, 2019 – Oct 3, 2019 · Pacific time')).toBeVisible();
    const sparse = page.locator('button.iq-heat-sparse, button.iq-heat-missing').first();
    await sparse.click();
    await expect(page.locator('.iq-cell-detail')).toContainText(/Insufficient evidence|Missing observation/);
  });

  test('shows loading, failure, retry and reduced motion', async ({ page }) => {
    await page.emulateMedia({ reducedMotion: 'reduce' });
    let release!: () => void;
    const hold = new Promise<void>(resolve => { release = resolve; });
    const overview = '**/api/v1/intelligence/overview?*';
    await page.route(overview, async route => { await hold; await route.abort(); }, { times: 1 });
    await page.goto('/intelligence/overview');
    await expect(page.getByRole('status').filter({ hasText: 'Loading archive observations' }).first()).toBeVisible();
    release();
    await expect(page.getByRole('alert')).toContainText('could not reach the API');
    await page.getByRole('button', { name: 'Retry' }).click();
    await ready(page, 'overview');
    await expect(page.locator('.iq-entry')).toHaveCSS('animation-name', 'none');
  });

  for (const [name, body] of [
    ['malformed JSON', '{'],
    ['unexpected archive shape', JSON.stringify({
      dataset: 'overview', content_id: 'audit-fixture', coverage: {}, rows: [null], next_offset: null,
    })],
  ]) {
    test('recovers from ' + name + ' in an otherwise successful response', async ({ page }) => {
      await page.route('**/api/v1/intelligence/overview?*', route => route.fulfill({
        status: 200, contentType: 'application/json', body,
      }), { times: 1 });
      await page.goto('/intelligence/overview');
      await expect(page.getByRole('alert')).toContainText('The archive returned an unexpected response.');
      await page.getByRole('button', { name: 'Retry' }).click();
      await ready(page, 'overview');
    });
  }

  for (const [label, viewport] of [['desktop', { width: 1440, height: 1000 }], ['mobile', { width: 390, height: 844 }]] as const) {
    test('fits all four workspaces on ' + label, async ({ page }) => {
      test.setTimeout(90_000);
      await page.setViewportSize(viewport);
      for (const [index, view] of views.entries()) {
        await page.goto('/intelligence/' + view);
        await expect(page.getByRole('heading', { name: headings[index], exact: true })).toBeVisible();
        await ready(page, view);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(viewport.width);
        if (capture) {
          if (view === 'stations') {
            const directory = page.getByRole('table', { name: 'Ranked device directory' });
            await directory.getByRole('checkbox').first().check();
            await directory.getByRole('checkbox').nth(1).check();
            await expect(page.getByRole('table', { name: 'Selected records' }).getByText(/\d+ h/).first()).toBeVisible();
          }
          await expect(page.getByRole('status').filter({ hasText: 'Loading archive observations' })).toHaveCount(0);
          await page.evaluate(() => document.fonts.ready.then(() => window.scrollTo(0, 0)));
          await page.screenshot({ path: path.join(artifacts, view + '-' + label + '.png'), fullPage: true, animations: 'disabled' });
        }
      }
    });
  }

  test('records navigation and analytical interactions', async ({ browser, baseURL }, testInfo) => {
    test.skip(!capture, 'Enable CHARGEIQ_CAPTURE_INTELLIGENCE to record.');
    test.setTimeout(90_000);
    const context = await browser.newContext({
      baseURL, viewport: { width: 1280, height: 900 },
      recordVideo: { dir: testInfo.outputPath('video'), size: { width: 1280, height: 900 } },
    });
    await localOnly(context);
    const page = await context.newPage();
    try {
      await page.goto('/intelligence/overview');
      await ready(page, 'overview');
      const nav = page.getByRole('navigation', { name: 'Intelligence workspaces' });
      await page.getByRole('heading', { name: 'Annual charging activity' }).scrollIntoViewIfNeeded();
      await page.waitForTimeout(1000);
      await nav.getByRole('link', { name: 'Demand analytics' }).click();
      await ready(page, 'demand');
      await page.waitForTimeout(800);
      await page.getByRole('button', { name: 'Energy (kWh)', exact: true }).first().click();
      await page.getByRole('button', { name: 'Zoom in' }).click();
      await page.getByRole('slider', { name: 'Inspect charging activity' }).press('ArrowLeft');
      await page.waitForTimeout(1100);
      await nav.getByRole('link', { name: 'Station analytics' }).click();
      await ready(page, 'stations');
      await page.getByRole('checkbox').first().check();
      await page.getByRole('checkbox').nth(1).check();
      await page.getByRole('heading', { name: 'Compare device records' }).scrollIntoViewIfNeeded();
      await expect(page.getByRole('table', { name: 'Selected records' }).getByText(/\d+ h/).first()).toBeVisible();
      await page.waitForTimeout(1200);
      await nav.getByRole('link', { name: 'Occupancy' }).click();
      await ready(page, 'occupancy');
      await page.getByLabel('Season').selectOption('winter');
      await page.locator('[data-cell="84"]').click();
      await expect(page.getByText('Thu · 12:00 Pacific')).toBeVisible();
      await page.locator('.iq-cell-detail').scrollIntoViewIfNeeded();
      await page.waitForTimeout(1100);
    } finally {
      const video = page.video();
      await context.close();
      await video?.saveAs(path.join(artifacts, 'intelligence-interactions.webm'));
    }
  });
});
