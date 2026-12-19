import { serveBuiltFrontend } from './built-frontend';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import path from 'node:path';

const live = process.env.CHARGEIQ_TEST_LIVE_INTELLIGENCE === '1';
const capture = process.env.CHARGEIQ_CAPTURE_ADVANCED === '1';
const artifacts = path.resolve(process.env.CHARGEIQ_TEST_CAPTURE_DIR ?? 'verification', 'phase11b2b');
const api = 'http://127.0.0.1:8000/api/v1';
const views = [
  ['forecasting', 'Forecasting', 'Inspect forecast date'],
  ['network', 'Network evolution', 'Inspect observed network period'],
  ['anomalies', 'Anomaly detection', 'Inspect anomaly date'],
  ['sustainability', 'Sustainability & recorded economics', 'Inspect energy year'],
] as const;

async function restrictToLocal(context: BrowserContext) {
  const unexpected: string[] = [];
  await context.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.hostname === '127.0.0.1' && !url.pathname.startsWith('/api/v1/drive/')) return serveBuiltFrontend(route);
    unexpected.push(url.origin + url.pathname);
    return route.abort();
  });
  return unexpected;
}

async function ready(page: Page, view: typeof views[number]) {
  await expect(page.getByRole('heading', { name: view[1], exact: true })).toBeVisible();
  await expect(page.getByRole('slider', { name: view[2] })).toBeVisible();
  await expect(page.getByRole('status').filter({ hasText: 'Loading archive observations' })).toHaveCount(0);
}

test.describe('Advanced Intelligence using the validated local archive', () => {
  test.skip(!live, 'Set CHARGEIQ_TEST_LIVE_INTELLIGENCE=1 and run providers-disabled FastAPI on port 8000.');

  test('reconciles both corrected test outcomes, cutoff forecasts, and evaluation periods', async ({ context, page, request }) => {
    const unexpected = await restrictToLocal(context);
    const readiness = await (await request.get(api + '/ready')).json();
    expect(readiness.providers.nlr.enabled).toBe(false);
    expect(readiness.providers.ors.enabled).toBe(false);
    await page.goto('/intelligence/forecasting');
    await ready(page, views[0]);
    const energy = page.getByRole('region', { name: 'Energy held-out outcome' });
    const sessions = page.getByRole('region', { name: 'Session count held-out outcome' });
    for (const text of ['Ridge Linear Regression', '113.391', '130.913', '13.38% lower']) await expect(energy).toContainText(text);
    for (const text of ['Random Forest', '16.934', '11.164', '51.68% higher']) await expect(sessions).toContainText(text);
    await expect(page.getByRole('heading', { name: 'Historical cutoff forecast' })).toBeVisible();
    for (const text of ['Jan 1, 2021', '303.507', '29.141']) await expect(page.getByText(text, { exact: true })).toBeVisible();

    const model = page.getByLabel('Forecast model');
    await expect(model).toHaveValue('linear_regression');
    await page.getByRole('button', { name: 'Sessions', exact: true }).click();
    await expect(model).toHaveValue('random_forest');
    await model.selectOption('seasonal_naive');
    await expect(page.getByRole('slider', { name: 'Inspect forecast date' })).toHaveAttribute('aria-valuetext', /Seasonal naïve/);
    await page.getByRole('button', { name: 'Residuals', exact: true }).click();
    await expect(page.getByRole('slider', { name: 'Inspect forecast residual' })).toHaveAttribute('aria-valuetext', /Prediction minus actual/);
    await page.getByRole('button', { name: 'Validation', exact: true }).click();
    const validation = page.getByRole('table', { name: 'Validation model metrics' });
    await expect(validation.getByRole('row', { name: /Random Forest/ })).toContainText('11.88');
    await expect(page.getByText(/pooled folds, 2018–2019 · 729 scored days/)).toBeVisible();
    await page.getByRole('button', { name: 'Held-out test', exact: true }).click();
    await expect(page.getByRole('table', { name: 'Held-out test model metrics' }).getByRole('row', { name: /Random Forest/ })).toContainText('16.934');
    await page.getByText('Model selection and observation availability', { exact: true }).click();
    await expect(page.getByText(/verified completion before the origin/)).toBeVisible();
    expect(unexpected).toEqual([]);
  });

  test('compares 2019 and 2020 and filters monthly network activity', async ({ context, page }) => {
    const unexpected = await restrictToLocal(context);
    await page.goto('/intelligence/network');
    await ready(page, views[1]);
    const comparison = page.getByRole('table', { name: 'Historical period comparison' });
    for (const [measure, first, second] of [
      ['Observed active devices', '37', '49'], ['Observed active ports', '65', '76'], ['Sessions', '47,731', '20,097'],
    ]) {
      const row = comparison.getByRole('row', { name: new RegExp('^' + measure) });
      await expect(row.getByRole('cell').nth(0)).toHaveText(first!);
      await expect(row.getByRole('cell').nth(1)).toHaveText(second!);
    }
    await page.getByRole('button', { name: 'Site observation dates' }).click();
    await expect(page.getByRole('table', { name: 'Archived geographical sites' }).locator('tbody tr')).toHaveCount(13);
    await page.getByRole('button', { name: 'Monthly', exact: true }).click();
    await page.getByLabel('From month').fill('2019-10');
    await page.getByLabel('Through month').fill('2019-12');
    await page.getByRole('button', { name: 'Apply dates' }).click();
    await expect(page.getByRole('slider', { name: 'Inspect observed network period' })).toHaveAttribute('max', '2');
    await page.getByLabel('Comparison period A').selectOption('2019-10-01');
    await expect(comparison.getByRole('columnheader', { name: 'Period A · 2019-10' })).toBeVisible();
    await page.getByLabel('From month').fill('2030-01');
    await page.getByLabel('Through month').fill('2030-02');
    await page.getByRole('button', { name: 'Apply dates' }).click();
    await expect(page.getByText('No observations in this selection.', { exact: true })).toBeVisible();
    expect(unexpected).toEqual([]);
  });

  test('reconciles spikes and drops and inspects a date-filtered historical reference', async ({ context, page }) => {
    const unexpected = await restrictToLocal(context);
    await page.goto('/intelligence/anomalies');
    await ready(page, views[2]);
    const metrics = page.locator('.iq-anomaly-metrics');
    await expect(metrics.getByText('100', { exact: true })).toBeVisible();
    await expect(metrics.getByText('115', { exact: true })).toBeVisible();
    await page.getByRole('button', { name: 'Sessions', exact: true }).click();
    await expect(metrics.getByText('83', { exact: true })).toBeVisible();
    await expect(metrics.getByText('121', { exact: true })).toBeVisible();
    await page.getByLabel('From date').fill('2019-12-01');
    await page.getByLabel('Through date').fill('2019-12-31');
    await page.getByRole('button', { name: 'Apply dates' }).click();
    await page.getByLabel('Classification').selectOption('drop');
    await page.getByRole('searchbox', { name: 'Search observations' }).fill('2019-12-25');
    const table = page.getByRole('table', { name: 'Published anomaly records' });
    await expect(table.locator('tbody tr')).toHaveCount(1);
    await table.getByRole('button', { name: 'Inspect Dec 25, 2019' }).click();
    const detail = page.locator('.iq-anomaly-inspection');
    for (const text of ['Dec 25, 2019', 'Drop', '158', '20', '-23.27']) await expect(detail).toContainText(text);
    await page.getByRole('slider', { name: 'Inspect anomaly date' }).press('ArrowLeft');
    await expect(detail.getByRole('heading')).toHaveText('Dec 24, 2019');
    await page.getByRole('searchbox').fill('no match');
    await expect(page.getByText('No records match these filters.')).toBeVisible();
    expect(unexpected).toEqual([]);
  });

  test('reconciles sustainability units, separates currencies, and opens the legacy fees route', async ({ context, page }) => {
    const unexpected = await restrictToLocal(context);
    await page.goto('/intelligence/revenue');
    await expect(page).toHaveURL(/intelligence\/sustainability$/);
    await ready(page, views[3]);
    const estimates = page.getByRole('region', { name: 'Archive environmental totals' });
    for (const text of ['930,927.336', 'kg of reported GHG savings', '278,169.771', 'US gallons']) await expect(estimates).toContainText(text);
    const table = page.getByRole('table', { name: 'Recorded fee groups' });
    for (const [name, amount] of [['USD', '284,555.67'], ['CAD', '0.00'], ['EUR', '4.08'], ['MXN', '5.47'], ['Missing currency', '—']]) {
      await expect(table.getByRole('row', { name: new RegExp('^' + name + ' ') }).getByRole('cell').first()).toHaveText(amount!);
    }
    await page.getByLabel('Inspect currency group').selectOption('missing_currency');
    await expect(page.locator('.iq-fee-feature')).toContainText('Total unavailable');
    await page.getByLabel('Device record').selectOption({ index: 1 });
    await expect(page.getByRole('table', { name: 'Device delivered energy' }).locator('tr.iq-selected')).toHaveCount(1);
    expect(unexpected).toEqual([]);
  });

  test('reports a failed archive read and honors reduced motion while retrying', async ({ context, page }) => {
    const unexpected = await restrictToLocal(context);
    await page.emulateMedia({ reducedMotion: 'reduce' });
    let release!: () => void;
    const hold = new Promise<void>(resolve => { release = resolve; });
    await page.route('**/api/v1/intelligence/anomalies?*', async route => { await hold; await route.abort(); }, { times: 1 });
    await page.goto('/intelligence/anomalies');
    await expect(page.getByRole('status').filter({ hasText: 'Loading archive observations' })).toBeVisible();
    release();
    await expect(page.getByRole('alert')).toContainText('could not reach the API');
    await page.getByRole('button', { name: 'Retry' }).click();
    await ready(page, views[2]);
    await expect(page.locator('.iq-entry')).toHaveCSS('animation-name', 'none');
    expect(unexpected).toEqual([]);
  });

  for (const [label, viewport] of [['desktop', { width: 1440, height: 1000 }], ['mobile', { width: 390, height: 844 }]] as const) {
    test('fits all advanced workspaces on ' + label, async ({ context, page }) => {
      test.setTimeout(90_000);
      const unexpected = await restrictToLocal(context);
      await page.setViewportSize(viewport);
      for (const view of views) {
        await page.goto('/intelligence/' + view[0]);
        await ready(page, view);
        if (viewport.width < 1241) await page.getByRole('button', { name: 'Intelligence', exact: true }).click();
        const navigation = page.getByRole('navigation', { name: 'Intelligence workspaces' });
        await expect(navigation.getByRole('link')).toHaveCount(11);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(viewport.width);
        if (capture) {
          await page.evaluate(() => document.fonts.ready);
          await page.screenshot({ path: path.join(artifacts, view[0] + '-' + label + '.png'), fullPage: true, animations: 'disabled' });
        }
      }
      expect(unexpected).toEqual([]);
    });
  }

  test('records advanced analytical interactions', async ({ browser, baseURL }, testInfo) => {
    test.skip(!capture, 'Set CHARGEIQ_CAPTURE_ADVANCED=1 to record.');
    const context = await browser.newContext({
      baseURL, viewport: { width: 1280, height: 900 },
      recordVideo: { dir: testInfo.outputPath('video'), size: { width: 1280, height: 900 } },
    });
    const unexpected = await restrictToLocal(context);
    const page = await context.newPage();
    try {
      await page.goto('/intelligence/forecasting');
      await ready(page, views[0]);
      const nav = page.getByRole('navigation', { name: 'Intelligence workspaces' });
      await page.waitForTimeout(1000);
      await page.getByRole('button', { name: 'Sessions', exact: true }).click();
      await page.getByLabel('Forecast model').selectOption('seasonal_naive');
      await page.getByRole('button', { name: 'Residuals', exact: true }).click();
      const residual = page.getByRole('slider', { name: 'Inspect forecast residual' });
      await residual.press('ArrowLeft');
      await page.waitForTimeout(1000);
      await nav.getByRole('link', { name: 'Network evolution', exact: true }).click();
      await ready(page, views[1]);
      await page.getByLabel('Comparison period A').selectOption('2018-01-01');
      await page.getByRole('table', { name: 'Historical period comparison' }).scrollIntoViewIfNeeded();
      await page.waitForTimeout(1000);
      await nav.getByRole('link', { name: 'Anomalies', exact: true }).click();
      await ready(page, views[2]);
      await page.getByLabel('Classification').selectOption('drop');
      await page.getByRole('table', { name: 'Published anomaly records' }).getByRole('button').first().click();
      await page.waitForTimeout(1000);
      await nav.getByRole('link', { name: 'Sustainability', exact: true }).click();
      await ready(page, views[3]);
      await page.getByLabel('Inspect currency group').selectOption('EUR');
      await expect(page.locator('.iq-fee-feature')).toContainText('4.08');
      await page.waitForTimeout(1200);
    } finally {
      const video = page.video();
      await context.close();
      await video?.saveAs(path.join(artifacts, 'advanced-intelligence-interactions.webm'));
    }
    expect(unexpected).toEqual([]);
  });
});
