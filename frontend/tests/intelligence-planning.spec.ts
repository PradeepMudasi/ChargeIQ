import { serveBuiltFrontend } from './built-frontend';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { readFile } from 'node:fs/promises';
import path from 'node:path';

const live = process.env.CHARGEIQ_TEST_LIVE_INTELLIGENCE === '1';
const capture = process.env.CHARGEIQ_CAPTURE_PLANNING === '1';
const artifacts = path.resolve(process.env.CHARGEIQ_TEST_CAPTURE_DIR ?? 'verification', 'phase11b2c');
const api = '/api/v1/intelligence/infrastructure';
const routes = [
  ['infrastructure', 'Infrastructure planning'],
  ['simulator', 'Scenario simulator'],
  ['reports', 'Reports'],
] as const;

async function offlineMaps(context: BrowserContext) {
  const unexpected: string[] = [];
  await context.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.hostname === '127.0.0.1' && !url.pathname.startsWith('/api/v1/drive/')) return serveBuiltFrontend(route);
    if (url.hostname !== 'tiles.openfreemap.org') unexpected.push(url.origin + url.pathname);
    return route.abort();
  });
  return unexpected;
}

const navigation = (page: Page) => page.getByRole('navigation', { name: 'Intelligence workspaces' });
const capacity = (page: Page) => page.getByRole('region', { name: 'Selected scenario capacity' }).or(page.locator('[aria-label="Selected scenario capacity"]')).first();
const directory = (page: Page) => page.getByRole('table', { name: 'Ranked candidate directory' });

async function candidateMapReady(page: Page) {
  await expect(page.getByText(/Using offline basemap|Offline basemap/, { exact: false })).toBeVisible();
  await expect(page.locator('.iq-candidate-map canvas')).toBeVisible();
}

async function simulateExample(page: Page) {
  const submit = page.getByRole('button', { name: 'Run simulation' });
  const finished = page.waitForResponse(response => response.url().endsWith(api + '/simulations') && response.request().method() === 'POST' && response.ok());
  await submit.click();
  await finished;
  await expect(submit).toBeEnabled();
  await expect(page.getByRole('heading', { name: 'Scenario comparison', exact: true })).toBeVisible();
  await expect(page.getByRole('slider', { name: 'Inspect scenario comparison' })).toBeVisible();
}

function csvCells(text: string) {
  return text.trimEnd().split(/\r?\n/).map(line =>
    [...line.matchAll(/(?:^|,)(?:"((?:[^"]|"")*)"|([^",]*))/g)].map(match =>
      match[1] === undefined ? match[2] : match[1].replaceAll('""', '"')));
}

function pdfText(bytes: Buffer) {
  return [...bytes.toString('latin1').matchAll(/\(((?:\\.|[^\\)])*)\)\s*Tj/g)].map(match => match[1]).join(' ');
}

test.describe('Phase 11B.2C with the validated local snapshot', () => {
  test.skip(!live, 'Set CHARGEIQ_TEST_LIVE_INTELLIGENCE=1 and start providers-disabled FastAPI.');

  test('reconciles ranking, synchronizes map selection and compares weight cases', async ({ page, context, request }) => {
    const unexpected = await offlineMaps(context);
    await page.emulateMedia({ reducedMotion: 'reduce' });
    const ready = await (await request.get('/api/v1/ready')).json();
    expect(ready.providers.nlr.enabled).toBe(false);
    expect(ready.providers.ors.enabled).toBe(false);
    await page.goto('/intelligence/infrastructure');
    await candidateMapReady(page);
    for (const text of ['150', '59', '91', '0.6775']) await expect(page.locator('.iq-planning-metrics').getByText(text, { exact: true })).toBeVisible();
    await expect(page.getByText('Applied 25%', { exact: true }).first()).toBeVisible();
    const map = page.locator('.iq-candidate-map');
    const zoom = map.getByRole('button', { name: 'Zoom in', exact: true });
    await zoom.focus();
    await expect(zoom).toHaveCSS('outline-color', 'rgb(240, 181, 129)');
    await expect(zoom).toHaveCSS('outline-offset', '-3px');
    await expect(map).toHaveAttribute('data-selected-cell', '400:0:-4');
    await directory(page).getByRole('button', { name: '400:1:-3', exact: true }).click();
    await expect(map).toHaveAttribute('data-selected-cell', '400:1:-3');
    await expect(page.getByRole('heading', { name: 'Cell 400:1:-3', exact: true })).toBeVisible();
    await page.getByRole('checkbox', { name: 'Archived sites' }).uncheck();
    await page.getByRole('button', { name: 'Fit candidate grid' }).click();
    const canvas = map.locator('canvas');
    const box = await canvas.boundingBox();
    expect(box).toBeTruthy();
    await canvas.click({ position: { x: Math.round(box!.width * 0.5), y: Math.round(box!.height * 0.5) } });
    await expect(map).not.toHaveAttribute('data-selected-cell', '400:1:-3');
    const picked = await map.getAttribute('data-selected-cell');
    await expect(page.getByRole('heading', { name: 'Cell ' + picked, exact: true })).toBeVisible();
    await page.getByLabel('Compare weight case').selectOption('demand_down');
    await expect(directory(page).locator('tbody tr').first()).toContainText('400:1:-3');
    await page.getByRole('combobox', { name: 'Eligibility', exact: true }).selectOption('insufficient');
    await directory(page).getByRole('button').first().click();
    await expect(page.locator('.iq-cell-assessment')).toContainText('Insufficient evidence');

    const demand = page.getByRole('slider', { name: 'Historical demand', exact: true });
    await demand.press('End');
    await expect(page.getByText('Draft changes', { exact: true })).toBeVisible();
    const rerank = page.waitForResponse(response => response.url().includes(api + '/rankings') && response.request().method() === 'POST' && response.ok());
    await page.getByRole('button', { name: 'Apply ranking weights' }).click();
    await rerank;
    await expect(page.locator('.iq-weight-form')).toContainText('Applied 57.14%');
    await page.getByRole('button', { name: 'Reset to published' }).click();
    await expect(demand).toHaveValue('25');
    await page.getByRole('searchbox', { name: 'Search cell ID' }).fill('no such cell');
    await expect(page.getByText('No candidate cells match these filters.')).toBeVisible();
    expect(unexpected).toEqual([]);
  });

  test('validates inputs, prevents duplicate submissions, and reconciles the reference simulation', async ({ page, context }) => {
    const unexpected = await offlineMaps(context);
    let requests = 0;
    let captureRequest!: () => void;
    const requestStarted = new Promise<void>(resolve => { captureRequest = resolve; });
    let release!: () => void;
    const hold = new Promise<void>(resolve => { release = resolve; });
    await page.route('**' + api + '/simulations', async route => {
      requests++;
      captureRequest();
      await hold;
      await route.continue();
    });
    await page.goto('/intelligence/simulator');
    await expect(page.locator('.iq-planning-metrics')).toContainText('47,731');
    await expect(page.locator('.iq-planning-metrics')).toContainText('437,690.279');
    await expect(page.locator('.iq-planning-metrics')).toContainText('65');
    const existing = page.getByLabel('Assumed existing ports');
    const start = page.getByRole('button', { name: 'Run simulation' });
    await expect(existing).toHaveValue('55');
    await existing.fill('-1');
    await start.click();
    expect(requests).toBe(0);
    await expect(existing).toBeFocused();
    await existing.fill('55');
    await start.click();
    await requestStarted;
    await expect(start).toBeDisabled();
    await start.evaluate((element: HTMLButtonElement) => element.click());
    expect(requests).toBe(1);
    release();
    await expect(capacity(page)).toContainText('95,462');
    await expect(capacity(page)).toContainText('84,486.57');
    await expect(capacity(page)).toContainText('Required ports63');
    await expect(capacity(page)).toContainText('Capacity shortfall8');
    await expect(page.getByText('Unavailable · No installation outlay')).toBeVisible();
    await page.getByText('Scenario comparison table', { exact: true }).click();
    const table = page.getByRole('table', { name: 'Capacity comparison' });
    const plus12 = table.getByRole('row', { name: /Growth with 12 added ports/ });
    const plus24 = table.getByRole('row', { name: /Growth with 24 added ports/ });
    for (const [row, ports, years] of [[plus12, '67', '11.44'], [plus24, '79', '31.17']] as const) {
      await expect(row.getByRole('cell').nth(1)).toHaveText('95,462');
      await expect(row.getByRole('cell').nth(2)).toHaveText(ports);
      await expect(row.getByRole('cell').last()).toHaveText(years);
    }
    await page.getByRole('combobox', { name: 'Inspect scenario', exact: true }).selectOption('2');
    await expect(page.getByText('USD 154,000')).toBeVisible();
    await page.getByRole('combobox', { name: 'Inspect scenario', exact: true }).selectOption('3');
    await expect(page.getByText('USD 298,000')).toBeVisible();
    await page.getByRole('button', { name: 'Stress cases' }).click();
    await expect(page.getByRole('slider', { name: 'Inspect scenario comparison' })).toHaveAttribute('aria-valuetext', /72 required ports/);
    expect(unexpected).toEqual([]);
  });

  test('labels negative margins and unavailable incremental payback', async ({ context, page }) => {
    const unexpected = await offlineMaps(context);
    await page.goto('/intelligence/simulator');
    await page.getByText('Hypothetical economics', { exact: true }).click();
    await page.getByLabel('Charging tariff / delivered kWh').fill('0');
    await simulateExample(page);
    await page.getByRole('combobox', { name: 'Inspect scenario', exact: true }).selectOption('2');
    const payback = page.getByText('Unavailable · Incremental margin is zero or negative');
    await expect(payback).toBeVisible();
    await expect(page.locator('.iq-evidence-values').getByText(/USD -/).first()).toBeVisible();
    await page.getByLabel('Electricity tariff / grid kWh').fill('0');
    await page.getByLabel('Annual maintenance / port').fill('0');
    await page.getByLabel('Annual fixed operating expenses').fill('0');
    await simulateExample(page);
    await page.getByRole('combobox', { name: 'Inspect scenario', exact: true }).selectOption('2');
    await expect(page.locator('.iq-evidence-values > div').filter({ has: page.getByText('Operating margin', { exact: true }) })).toHaveText('Operating marginUSD 0');
    await expect(payback).toBeVisible();
    expect(unexpected).toEqual([]);
  });

  test('carries custom assumptions into real PDF and CSV downloads', async ({ page, context }, testInfo) => {
    const unexpected = await offlineMaps(context);
    await page.goto('/intelligence/infrastructure');
    await expect(page.getByRole('slider', { name: 'Historical demand' })).toBeVisible();
    await page.getByRole('slider', { name: 'Historical demand' }).press('End');
    const rankResponse = page.waitForResponse(response => response.url().includes(api + '/rankings') && response.request().method() === 'POST' && response.ok());
    await page.getByRole('button', { name: 'Apply ranking weights' }).click();
    const ranking = await (await rankResponse).json();
    await expect(page.locator('.iq-weight-form')).toContainText('Applied 57.14%');
    await navigation(page).getByRole('link', { name: 'Scenario simulator', exact: true }).click();
    await page.getByLabel('Assumed existing ports').fill('56');
    await page.getByLabel('Edit scenario').selectOption('2');
    await page.getByLabel('Scenario name').fill('Configured growth');
    const simulation = page.waitForResponse(response => response.url().endsWith(api + '/simulations') && response.ok());
    await simulateExample(page);
    const simulated = (await (await simulation).json()).scenarios[2];
    await page.getByRole('combobox', { name: 'Inspect scenario', exact: true }).selectOption('2');
    await expect(capacity(page)).toContainText('Assumed available ports68');
    await navigation(page).getByRole('link', { name: 'Reports', exact: true }).click();
    await expect(page.getByLabel('Scenario configuration')).toHaveValue('current');
    await expect(page.getByLabel('Ranking configuration')).toHaveValue('current');
    await expect(page.getByRole('table', { name: 'Included report scenarios' })).toContainText('Configured growth');
    for (const format of ['pdf', 'csv'] as const) {
      const response = page.waitForResponse(reply => reply.url().endsWith(api + '/reports/' + format));
      const download = page.waitForEvent('download');
      await page.getByRole('button', { name: format === 'pdf' ? 'Generate PDF' : 'Download CSV' }).click();
      const reply = await response;
      expect(reply.ok()).toBe(true);
      expect(reply.headers()['content-type']).toContain(format === 'pdf' ? 'application/pdf' : 'text/csv');
      expect(reply.request().postDataJSON()).toMatchObject({ capacity: { existing_ports: 56 }, ranking: { weights: { demand: 1 } } });
      const file = await download;
      expect(file.suggestedFilename()).toBe('chargeiq-infrastructure.' + format);
      const target = capture ? path.join(artifacts, file.suggestedFilename()) : testInfo.outputPath(file.suggestedFilename());
      await file.saveAs(target);
      const bytes = await readFile(target);
      if (format === 'pdf') {
        expect(bytes.subarray(0, 5).toString()).toBe('%PDF-');
        const extracted = pdfText(bytes);
        for (const text of ['Configured growth', '56 existing ports', '95,462 served of 95,462', 'demand 57%', 'USD 154,000']) expect(extracted).toContain(text);
      } else {
        const records = csvCells(bytes.toString('utf8'));
        expect(records[0]).toEqual(['section', 'record', 'metric', 'value', 'unit']);
        const value = (section: string, record: string, metric: string) => records.find(row => row[0] === section && row[1] === record && row[2] === metric)?.[3];
        for (const key of ['modeled_ports', 'served_sessions', 'required_ports']) {
          expect(Number(value('scenario', 'Configured growth', 'estimate.' + key))).toBe(simulated.estimate[key]);
        }
        expect(Number(value('scenario', 'Configured growth', 'economics.simple_payback_years'))).toBeCloseTo(simulated.economics.simple_payback_years, 10);
        expect(Number(value('ranking', 'policy', 'weight_cases[1].weights.demand'))).toBeCloseTo(ranking.assessment.weight_cases[0].weights.demand, 10);
      }
    }
    expect(unexpected).toEqual([]);
  });

  test('shows API failure, retry, and report generation errors', async ({ page, context }) => {
    const unexpected = await offlineMaps(context);
    await page.route('**' + api + '/rankings?*', route => route.abort(), { times: 1 });
    await page.goto('/intelligence/reports');
    await expect(page.getByRole('alert')).toContainText('could not reach the API');
    await page.getByRole('button', { name: 'Retry', exact: true }).click();
    const download = page.getByRole('button', { name: 'Generate PDF' });
    await expect(download).toBeEnabled();
    await page.route('**' + api + '/reports/pdf', route => route.fulfill({
      status: 503, json: { error: { code: 'report_unavailable', message: 'The report archive is unavailable.' } },
    }));
    await download.click();
    await expect(page.getByRole('alert')).toContainText('The report archive is unavailable.');
    await expect(download).toBeEnabled();
    expect(unexpected).toEqual([]);
  });

  for (const [label, viewport] of [['desktop', { width: 1440, height: 1000 }], ['mobile', { width: 390, height: 844 }]] as const) {
    test('fits all planning workspaces on ' + label, async ({ page, context }) => {
      const unexpected = await offlineMaps(context);
      await page.setViewportSize(viewport);
      await page.goto('/intelligence/infrastructure');
      for (const [key, heading] of routes) {
        if (key !== 'infrastructure') {
          if (viewport.width < 1241) await page.getByRole('button', { name: 'Intelligence', exact: true }).click();
          await navigation(page).getByRole('link', { name: key === 'simulator' ? 'Scenario simulator' : 'Reports', exact: true }).click();
        }
        await expect(page.getByRole('heading', { name: heading, exact: true })).toBeVisible();
        if (key === 'infrastructure') await candidateMapReady(page);
        if (key === 'simulator') await simulateExample(page);
        if (key === 'reports') await expect(page.getByRole('button', { name: 'Generate PDF' })).toBeEnabled();
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(viewport.width);
        if (capture) {
          await page.evaluate(() => document.fonts.ready.then(() => window.scrollTo(0, 0)));
          await page.screenshot({ path: path.join(artifacts, key + '-' + label + '.png'), fullPage: true, animations: 'disabled' });
        }
      }
      expect(unexpected).toEqual([]);
    });
  }

  test('records candidate selection, a changed simulation, and report generation', async ({ browser, baseURL }, info) => {
    test.skip(!capture, 'Set CHARGEIQ_CAPTURE_PLANNING=1 to record.');
    const context = await browser.newContext({ baseURL, viewport: { width: 1280, height: 900 },
      recordVideo: { dir: info.outputPath('video'), size: { width: 1280, height: 900 } } });
    const unexpected = await offlineMaps(context);
    const page = await context.newPage();
    try {
      await page.goto('/intelligence/infrastructure');
      await candidateMapReady(page);
      await directory(page).getByRole('button', { name: '400:1:-3', exact: true }).click();
      await page.getByRole('heading', { name: 'Cell 400:1:-3' }).scrollIntoViewIfNeeded();
      await page.waitForTimeout(900);
      await navigation(page).getByRole('link', { name: 'Scenario simulator', exact: true }).click();
      await page.getByLabel('Assumed existing ports').fill('56');
      await simulateExample(page);
      await page.getByRole('button', { name: 'Ports', exact: true }).click();
      await page.getByRole('slider', { name: 'Inspect scenario comparison' }).press('ArrowRight');
      await page.waitForTimeout(1000);
      await navigation(page).getByRole('link', { name: 'Reports', exact: true }).click();
      const download = page.waitForEvent('download');
      await page.getByRole('button', { name: 'Generate PDF' }).click();
      await download;
      await expect(page.getByText(/Download started/)).toBeVisible();
      await page.waitForTimeout(1200);
    } finally {
      const video = page.video();
      await context.close();
      await video?.saveAs(path.join(artifacts, 'planning-interactions.webm'));
    }
    expect(unexpected).toEqual([]);
  });
});
