import { serveBuiltFrontend } from './built-frontend';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import path from 'node:path';

const live = process.env.CHARGEIQ_TEST_LIVE_INTELLIGENCE === '1';
const capture = process.env.CHARGEIQ_CAPTURE_ENGINEERING === '1';
const output = path.resolve(process.env.CHARGEIQ_TEST_CAPTURE_DIR ?? 'verification', 'phase11b3');
const views = [['architecture', 'System architecture'], ['benchmarks', 'Benchmarks'], ['data-models', 'Data and models']] as const;

async function localOnly(context: BrowserContext) {
  const external: string[] = [];
  await context.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.hostname === '127.0.0.1' && !url.pathname.startsWith('/api/v1/drive/')) return serveBuiltFrontend(route);
    external.push(url.origin + url.pathname);
    return route.abort();
  });
  return external;
}

const nav = (page: Page) => page.getByRole('navigation', { name: 'Engineering workspaces' });
const graph = (page: Page) => page.getByRole('region', { name: 'Interactive architecture diagram' });
const medians = (page: Page) => page.getByRole('table', { name: 'Benchmark medians' });

async function ready(page: Page, view: typeof views[number]) {
  await expect(page.getByRole('heading', { name: view[1], exact: true })).toBeVisible();
  if (view[0] === 'architecture') {
    await expect(graph(page).getByRole('button', { name: /Spark preprocessing/ })).toBeVisible();
  } else if (view[0] === 'benchmarks') {
    await expect(medians(page)).toBeVisible();
    await expect(page.getByRole('table', { name: 'Spark experiment timings' })).toBeVisible();
  } else {
    await expect(page.getByText('Published partitions', { exact: true })).toHaveCount(0);
    await expect(page.getByRole('table', { name: 'Reconciled artifacts' })).toBeVisible();
  }
  await expect(page.getByRole('status').filter({ hasText: 'Loading archive observations' })).toHaveCount(0);
}

test.describe('Phase 11B.3 against the validated archive', () => {
  test.skip(!live, 'Set CHARGEIQ_TEST_LIVE_INTELLIGENCE=1 and start providers-disabled FastAPI.');

  test('explores independent engine dependencies and provider paths by keyboard', async ({ context, page, request }) => {
    const outside = await localOnly(context);
    const readiness = await (await request.get('/api/v1/ready')).json();
    expect(readiness.providers.nlr.enabled).toBe(false);
    expect(readiness.providers.ors.enabled).toBe(false);
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.goto('/engineering/architecture');
    await ready(page, views[0]);
    await expect(page.locator('.en-connections').getByRole('button', { name: /Hadoop MapReduce/ })).toBeVisible();
    await expect(page.locator('.en-connections').getByRole('button', { name: /Hive analytics/ })).toBeVisible();
    await expect(page.locator('.en-connections').getByRole('button', { name: /Spark analytics/ })).toBeVisible();
    const hive = graph(page).getByRole('button', { name: /Hive analytics/ });
    await hive.focus();
    await hive.press('Enter');
    await expect(hive).toHaveAttribute('aria-pressed', 'true');
    await expect(page.locator('.en-connections').getByRole('button', { name: /Spark preprocessing/ })).toBeVisible();
    await expect(page.locator('.en-connections').getByRole('button', { name: /Hadoop MapReduce/ })).toHaveCount(0);
    await expect(page.locator('.en-connection-active').first()).toHaveCSS('animation-name', 'none');
    await graph(page).getByRole('button', { name: /Serving snapshot/ }).click();
    await expect(page.getByText(/20 datasets · 5.56 MB/)).toBeVisible();
    await page.getByRole('button', { name: 'Transportation integration', exact: true }).click();
    await expect(graph(page).getByRole('button', { name: /OpenRouteService/ })).toBeVisible();
    await graph(page).getByRole('button', { name: /Historical matching/ }).click();
    await expect(page.locator('.en-connections').getByRole('button', { name: /Historical site catalog/ })).toBeVisible();
    await expect(page.getByText('AFDC disabled · ORS disabled')).toBeVisible();
    await nav(page).getByRole('link', { name: 'Benchmarks' }).click();
    await ready(page, views[1]);
    expect(outside).toEqual([]);
  });

  test('matches all 12 medians, counts trials, and inspects warm-ups and throughput', async ({ context, page }) => {
    const outside = await localOnly(context);
    await page.goto('/engineering/benchmarks');
    await ready(page, views[1]);
    const counts = page.locator('.en-benchmark-counts');
    for (const value of ['36', '4', '12']) await expect(counts.getByText(value, { exact: true })).toBeVisible();
    const results = [
      ['50000', '27.042', '45.106', '12.151', '11.925'],
      ['100000', '26.713', '45.131', '12.194', '11.782'],
      ['259411', '27.768', '45.416', '12.219', '11.861'],
    ];
    const engines = ['Hadoop Streaming', 'Hive MapReduce', 'Spark RDD', 'Spark DataFrame'];
    for (const [size, ...expected] of results) {
      await page.getByRole('combobox', { name: 'Dataset size' }).selectOption(size!);
      for (const [index, engine] of engines.entries()) {
        await expect(medians(page).getByRole('row', { name: new RegExp('^' + engine) }).getByRole('cell').first()).toHaveText(expected[index]!);
      }
    }
    await expect(medians(page).getByRole('row', { name: /Hadoop Streaming/ })).toContainText('2.34×');
    await expect(medians(page).getByRole('row', { name: /Hive MapReduce/ })).toContainText('3.83×');
    await page.getByRole('button', { name: 'Records per second', exact: true }).click();
    await expect(page.getByRole('slider', { name: 'Inspect engine comparison' })).toHaveAttribute('aria-valuetext', /records\/s/);
    await page.getByRole('checkbox', { name: 'Hive MapReduce' }).uncheck();
    await expect(medians(page).getByRole('row', { name: /Hive MapReduce/ })).toHaveCount(0);
    await page.getByRole('combobox', { name: 'Dataset size' }).selectOption('50000');
    await page.getByRole('combobox', { name: 'Trial engine' }).selectOption('mapreduce');
    const trials = page.getByRole('table', { name: 'Published benchmark trials' });
    await expect(trials.locator('tbody tr')).toHaveCount(3);
    await page.getByRole('checkbox', { name: 'Include warm-ups' }).check();
    await expect(trials.locator('tbody tr')).toHaveCount(4);
    await trials.getByRole('button', { name: 'Hadoop Streaming · warm-up' }).click();
    await expect(page.getByText(/4 map tasks and 1 reduce tasks/)).toBeVisible();
    expect(outside).toEqual([]);
  });

  test('shows separate Spark optimization and historical HTTP admission results', async ({ context, page }) => {
    const outside = await localOnly(context);
    await page.goto('/engineering/benchmarks');
    await ready(page, views[1]);
    const spark = page.getByRole('table', { name: 'Spark experiment timings' });
    await expect(spark).toContainText('445.468');
    await expect(spark).toContainText('316.247');
    await page.getByRole('button', { name: 'Caching', exact: true }).click();
    await expect(spark).toContainText('571.440');
    await expect(spark).toContainText('121.640');
    await page.getByRole('button', { name: 'Partition pruning', exact: true }).click();
    await expect(page.getByText(/selected 1 of 114 source partition files/)).toBeVisible();
    await expect(spark).toContainText('87.841');
    await expect(spark).toContainText('339.606');
    const http = page.getByRole('table', { name: 'HTTP admission comparison' });
    await expect(http.getByRole('row', { name: /HTTP errors/ }).getByRole('cell')).toHaveText(['80%', '0%']);
    await expect(http).toContainText('84.25');
    await page.getByRole('combobox', { name: 'HTTP workload' }).selectOption('rankings');
    await expect(http).toContainText('285.24');
    await page.getByRole('combobox', { name: 'Synchronized clients' }).selectOption('1');
    await expect(http).toContainText('15.31');
    expect(outside).toEqual([]);
  });

  test('reconciles quality, timeline selection, leakage and snapshot checksums', async ({ context, page }) => {
    const outside = await localOnly(context);
    await page.goto('/engineering/data-models');
    await ready(page, views[2]);
    for (const value of ['259,415', '259,411', '83', '139', '13', '2,216,493.714656']) {
      await expect(page.locator('.en-audit-metrics').getByText(value, { exact: true })).toBeVisible();
    }
    await page.getByRole('button', { name: 'Partitioned publication' }).click();
    await expect(page.locator('.en-transform')).toContainText('114');
    await page.getByText('Retained quality issues', { exact: true }).click();
    await expect(page.getByRole('table', { name: 'Published quality observations' })).toContainText('236,588');
    await page.getByRole('button', { name: 'ML methodology' }).click();
    const timeline = page.getByRole('group', { name: 'Forecast timeline' });
    await timeline.getByRole('button', { name: /Validation fold 2/ }).click();
    await expect(page.locator('.en-transform')).toContainText('December 31, 2019 was withheld');
    await timeline.getByRole('button', { name: /Historical cutoff/ }).click();
    await expect(page.locator('.en-transform')).toContainText('303.507');
    await expect(page.locator('.en-transform')).toContainText('29.141');
    const audit = page.locator('.en-leakage-figure');
    await expect(audit).toContainText('232.641');
    await page.getByRole('button', { name: 'Finalized label later' }).click();
    await expect(audit).toContainText('315.425');
    await page.getByText('How the corrected forecast prevents leakage').click();
    await expect(page.getByText(/verified real-time ingestion timestamps are unavailable/)).toBeVisible();
    const score = page.getByRole('table', { name: 'Validation and held-out comparison' });
    await expect(score).toContainText('11.880');
    await expect(score).toContainText('16.934');
    await expect(score).toContainText('11.164');
    await page.getByRole('button', { name: 'Provenance' }).click();
    await expect(page.getByText('5.58 MB', { exact: true })).toBeVisible();
    const catalog = page.getByRole('table', { name: 'Snapshot datasets' });
    await expect(catalog.locator('tbody tr')).toHaveCount(20);
    await page.getByRole('searchbox', { name: 'Find a published dataset' }).fill('daily');
    await catalog.getByRole('button', { name: 'daily demand', exact: true }).click();
    const detail = page.locator('.en-dataset-detail');
    await expect(detail.locator('code').last()).toHaveText(/^[0-9a-f]{64}$/);
    await detail.getByText('Physical schema', { exact: true }).click();
    await expect(page.getByRole('table', { name: 'Dataset physical schema' })).toContainText('DECIMAL(34,12)');
    expect(outside).toEqual([]);
  });

  test('keeps the precise energy audit on one line at a narrow viewport', async ({ page, context }) => {
    const outside = await localOnly(context);
    await page.setViewportSize({ width: 320, height: 740 });
    await page.goto('/engineering/data-models');
    const energy = page.locator('data.en-exact-energy');
    await expect(energy).toHaveText('2,216,493.714656');
    expect(await energy.evaluate(element => {
      const range = document.createRange();
      range.selectNodeContents(element);
      return range.getClientRects().length;
    })).toBe(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
    expect(outside).toEqual([]);
  });

  test('keeps a stable loading region and handles empty results and retry', async ({ context, page }) => {
    const outside = await localOnly(context);
    let release!: () => void;
    const hold = new Promise<void>(resolve => { release = resolve; });
    const url = '**/api/v1/engineering/benchmarks/summary?*';
    await page.route(url, async route => { await hold; await route.abort(); }, { times: 1 });
    await page.goto('/engineering/benchmarks');
    await expect(page.locator('.en-reserved').getByRole('status').first()).toContainText('Loading archive observations');
    release();
    await expect(page.getByRole('alert')).toContainText('could not reach the API');
    const retry = page.getByRole('button', { name: 'Retry' });
    await page.route(url, async route => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), rows: [] } });
    }, { times: 1 });
    await retry.click();
    await expect(page.getByText('No published benchmark groups are available.')).toBeVisible();
    expect(outside).toEqual([]);
  });

  for (const [label, viewport] of [['desktop', { width: 1440, height: 1000 }], ['mobile', { width: 390, height: 844 }]] as const) {
    test('fits the Engineering workspaces on ' + label, async ({ context, page }) => {
      const outside = await localOnly(context);
      await page.setViewportSize(viewport);
      for (const view of views) {
        await page.goto('/engineering/' + view[0]);
        await ready(page, view);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(viewport.width);
        if (capture) {
          await page.evaluate(() => document.fonts.ready);
          await page.screenshot({ path: path.join(output, view[0] + '-' + label + '.png'), fullPage: true, animations: 'disabled' });
        }
      }
      expect(outside).toEqual([]);
    });
  }

  test('records architecture, benchmarks and the ML timeline', async ({ browser, baseURL }, info) => {
    test.skip(!capture, 'Set CHARGEIQ_CAPTURE_ENGINEERING=1 to record.');
    const context = await browser.newContext({ baseURL, viewport: { width: 1280, height: 900 },
      recordVideo: { dir: info.outputPath('video'), size: { width: 1280, height: 900 } } });
    const outside = await localOnly(context);
    const page = await context.newPage();
    try {
      await page.goto('/engineering/architecture');
      await ready(page, views[0]);
      await graph(page).getByRole('button', { name: /Spark MLlib forecasting/ }).click();
      await page.waitForTimeout(1400);
      await page.getByRole('button', { name: 'Transportation integration' }).click();
      await graph(page).getByRole('button', { name: /Historical matching/ }).click();
      await page.waitForTimeout(1100);
      await nav(page).getByRole('link', { name: 'Benchmarks' }).click();
      await ready(page, views[1]);
      await page.getByRole('combobox', { name: 'Dataset size' }).selectOption('100000');
      await page.getByRole('button', { name: 'Records per second' }).click();
      await page.getByRole('slider', { name: 'Inspect engine comparison' }).press('ArrowLeft');
      await page.waitForTimeout(1200);
      await nav(page).getByRole('link', { name: 'Data and models' }).click();
      await ready(page, views[2]);
      await page.getByRole('button', { name: 'ML methodology' }).click();
      await page.getByRole('group', { name: 'Forecast timeline' }).getByRole('button', { name: /Historical cutoff/ }).click();
      await expect(page.locator('.en-transform')).toContainText('303.507');
      await page.getByRole('button', { name: 'Finalized label later' }).click();
      await expect(page.locator('.en-leakage-figure')).toContainText('315.425');
      await page.waitForTimeout(1500);
    } finally {
      const video = page.video();
      await context.close();
      await video?.saveAs(path.join(output, 'engineering-interactions.webm'));
    }
    expect(outside).toEqual([]);
  });
});
