import { serveBuiltFrontend } from './built-frontend';
import { expect, test, type Page } from '@playwright/test';

const scene = (id: string) => `.scene-layer[data-scene="${id}"]`;
const section = (page: Page, name: string) => page.getByRole('navigation', { name: name + ' workspaces' });

test.beforeEach(async ({ context, baseURL }) => {
  await context.route('**/*', (route) => {
    const url = new URL(route.request().url());
    return url.origin === baseURL && !url.pathname.startsWith('/api/') ? serveBuiltFrontend(route) : route.abort();
  });
});

test('plays the supplied intro with immediately usable navigation and a matching final frame', async ({ page }) => {
  await page.addInitScript(() => {
    document.addEventListener('ended', (event) => {
      const video = event.target;
      if (!(video instanceof HTMLVideoElement)) return;
      const image = document.querySelector<HTMLImageElement>('.scene-poster img');
      if (!image) return;
      const canvas = document.createElement('canvas');
      canvas.width = 480;
      canvas.height = 270;
      const context = canvas.getContext('2d')!;
      context.drawImage(video, 0, 0, canvas.width, canvas.height);
      const frame = context.getImageData(0, 0, canvas.width, canvas.height).data;
      context.drawImage(image, 0, 0, canvas.width, canvas.height);
      const poster = context.getImageData(0, 0, canvas.width, canvas.height).data;
      let difference = 0;
      for (let i = 0; i < frame.length; i += 4) {
        difference += Math.abs(frame[i]! - poster[i]!) + Math.abs(frame[i + 1]! - poster[i + 1]!)
          + Math.abs(frame[i + 2]! - poster[i + 2]!);
      }
      document.body.dataset.frameError = String(difference / (canvas.width * canvas.height * 3));
    }, true);
  });

  await page.goto('/');
  const video = page.locator('video');
  const navigation = page.getByRole('navigation', { name: 'ChargeIQ features' });
  await expect(page.getByRole('button', { name: 'Skip intro' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'ChargeIQ home' })).toBeVisible();
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  await expect(navigation.getByRole('link')).toHaveCount(9);
  const link = navigation.getByRole('link', { name: 'Station explorer' });
  await expect(link).toBeVisible();
  await expect.poll(() => video.evaluate((element) => element.currentTime)).toBeGreaterThan(0);
  const media = await video.evaluate((element) => ({
    duration: element.duration, muted: element.muted, inline: element.playsInline,
  }));
  expect(media).toMatchObject({ muted: true, inline: true });
  expect(media.duration).toBeGreaterThan(6);
  expect(media.duration).toBeLessThan(8);
  await expect(page.getByRole('button', { name: 'Replay scene' })).toBeVisible({ timeout: 15_000 });
  await expect(video).toHaveCount(0);
  await expect(page.locator(scene('home'))).toHaveAttribute('data-status', 'ready');
  const error = await page.locator('body').getAttribute('data-frame-error');
  expect(error).not.toBeNull();
  expect(Number(error)).toBeLessThan(3);
  await expect(link).toBeVisible();
});

test('uses a homepage link by keyboard before video can start and returns to the completed scene', async ({ page }) => {
  let release!: () => void;
  const pendingVideo = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/scenes/home/construction.mp4', async route => {
    await pendingVideo;
    await route.abort().catch(() => {});
  });
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('button', { name: 'Skip intro' })).toBeVisible();
  await expect(page.locator(scene('home'))).toHaveAttribute('data-status', 'ready');
  await expect(page.locator('video')).toHaveAttribute('data-playback', 'starting');
  await expect(page.locator('.scene-poster')).toHaveCSS('visibility', 'hidden');
  const link = page.getByRole('link', { name: 'Data and models' });
  await link.focus();
  await expect(link).toBeFocused();
  await expect(link).toHaveCSS('outline-style', 'solid');
  await link.press('Enter');
  await expect(page).toHaveURL(/\/engineering\/data-models$/);
  release();
  await expect(page.getByRole('heading', { name: 'Data and models' })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole('button', { name: 'Replay scene' })).toBeVisible();
  await expect(page.locator('video')).toHaveCount(0);
});

test('skips, replays from the beginning, and remembers the intro on reload', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Skip intro' }).click();
  await expect(page.locator('video')).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Station explorer' })).toBeVisible();
  await page.getByRole('button', { name: 'Replay scene' }).click();
  await expect(page.getByRole('button', { name: 'Skip intro' })).toBeFocused();
  await expect.poll(() => page.locator('video').evaluate((element) => element.currentTime)).toBeGreaterThan(0);
  await page.getByRole('button', { name: 'Skip intro' }).click();
  await page.reload();
  await expect(page.getByRole('button', { name: 'Replay scene' })).toBeVisible();
  await expect(page.locator('video')).toHaveCount(0);
});

test('keeps the same scene across related workspaces and a compact frame around the station map', async ({ page }) => {
  await page.goto('/engineering/data-models');
  await expect(page.getByRole('heading', { name: 'Data and models' })).toBeVisible();
  await expect(page.locator('main')).toBeFocused();
  const engineering = page.locator(scene('engineering'));
  await expect(engineering).toHaveAttribute('data-status', 'ready');
  await engineering.evaluate(element => { element.setAttribute('data-observed', 'yes'); });
  await page.getByRole('link', { name: 'Benchmarks', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Benchmarks', exact: true })).toBeVisible();
  await expect(engineering).toHaveAttribute('data-observed', 'yes');

  await page.getByRole('link', { name: 'ChargeIQ home' }).click();
  await page.getByRole('link', { name: 'Station explorer' }).click();
  await expect(page.getByRole('heading', { name: 'Station explorer' })).toBeVisible();
  await expect(page.locator('main')).toBeFocused();
  await expect(page.locator('.app')).toHaveAttribute('data-compact-header', 'true');
  expect(await page.locator('main').evaluate(element => Math.round(element.getBoundingClientRect().bottom))).toBe(900);
  await expect(page.locator(scene('drive'))).toHaveAttribute('data-status', 'ready');
});

test('only loads Home assets at startup and follows rapid section navigation, back, forward and refresh', async ({ page }) => {
  const media: string[] = [];
  page.on('request', request => {
    const pathname = new URL(request.url()).pathname;
    if (pathname.startsWith('/scenes/')) media.push(pathname);
  });
  await page.goto('/');
  await expect(page.locator(scene('home'))).toHaveAttribute('data-status', 'ready');
  expect(media.every(path => path.startsWith('/scenes/home/'))).toBe(true);
  await page.getByRole('link', { name: 'Vehicle calculator' }).click();
  await expect(section(page, 'Drive')).toBeVisible();
  const follow = (name: string) => page.getByRole('link', { name, exact: true }).evaluate(link => link.click());
  await follow('ChargeIQ home');
  await expect(page).toHaveURL(/\/$/);
  await follow('Network overview');
  await expect(page).toHaveURL(/overview$/);
  await follow('ChargeIQ home');
  await expect(page).toHaveURL(/\/$/);
  await follow('System architecture');
  await expect(page).toHaveURL(/architecture$/);
  await expect(page.locator('.scene-layer')).toHaveCount(1);
  await expect(page.locator(scene('engineering'))).toHaveAttribute('data-status', 'ready');
  await page.goBack();
  await expect(page.locator('.scene')).toHaveAttribute('data-surface', 'home');
  await page.goBack();
  await expect(page.locator('.scene')).toHaveAttribute('data-surface', 'intelligence');
  await page.goForward();
  await page.goForward();
  await expect(page.locator('.scene')).toHaveAttribute('data-surface', 'engineering');
  await page.reload();
  await expect(page.locator(scene('engineering'))).toHaveAttribute('data-status', 'ready');
  await expect(page.locator('video')).toHaveCount(0);
});

test('prefetches the same responsive scene used by the full workspace opening', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const sources = new Set<string>();
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith('/scenes/intelligence/') && path.endsWith('.webp')) sources.add(path);
  });
  await page.goto('/');
  const link = page.getByRole('link', { name: 'Network overview', exact: true });
  await link.hover();
  await expect.poll(() => [...sources]).toEqual(['/scenes/intelligence/scene-1920.webp']);
  await link.click();
  await expect(page.locator(scene('intelligence'))).toHaveAttribute('data-status', 'ready');
  expect([...sources]).toEqual(['/scenes/intelligence/scene-1920.webp']);
});

test('settles when playback is interrupted by a pause', async ({ page }) => {
  await page.goto('/');
  const video = page.locator('video');
  await expect(video).toHaveAttribute('data-playback', 'playing');
  await video.evaluate(element => element.pause());
  await expect(page.getByRole('button', { name: 'Replay scene' })).toBeVisible();
  await expect(video).toHaveCount(0);
  await expect(page.locator('.scene-poster')).toBeVisible();
});

test('falls back to the image when autoplay is rejected', async ({ page }) => {
  await page.addInitScript(() => {
    HTMLMediaElement.prototype.play = () => Promise.reject(new DOMException('Blocked', 'NotAllowedError'));
  });
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'Replay scene' })).toBeVisible();
  await expect(page.locator('.scene-poster')).toBeVisible();
  await expect(page.getByRole('navigation').getByRole('link')).toHaveCount(9);
});

test('keeps navigation usable when both media assets are missing', async ({ page }) => {
  await page.route('**/scenes/home/*', (route) => route.fulfill({ status: 404, body: '' }));
  await page.goto('/');
  await expect(page.getByRole('link', { name: 'Station explorer' })).toBeVisible();
  await expect(page.locator('.scene-poster')).toBeHidden();
  await page.getByRole('link', { name: 'Vehicle calculator' }).click();
  await expect(page.getByRole('heading', { name: 'Vehicle calculator' })).toBeVisible();
});

test('holds the final video frame if the still image is missing', async ({ page }) => {
  await page.route('**/scenes/home/scene-*.webp', (route) => route.fulfill({ status: 404, body: '' }));
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'Replay scene' })).toBeVisible({ timeout: 30_000 });
  await expect(page.locator('video')).toHaveCSS('opacity', '1');
  await expect(page.locator('video')).toHaveJSProperty('ended', true);
});

for (const [width, height] of [[1366, 768], [1440, 900], [1920, 1080]]) {
  test(`fits every primary homepage link within ${width}×${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.goto('/');
    await page.getByRole('button', { name: 'Skip intro' }).click();
    await page.evaluate(async () => { await document.fonts.ready; });

    const navigation = page.getByRole('navigation', { name: 'ChargeIQ features' });
    const primaryLinks = navigation.getByRole('link');
    await expect(primaryLinks).toHaveCount(9);
    for (const link of await primaryLinks.all()) {
      await expect(link).toBeInViewport({ ratio: 1 });
    }
    await expect(navigation.getByText('More intelligence', { exact: true })).toBeInViewport({ ratio: 1 });
    expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBe(height);
  });
}

test('short desktop and expanded navigation can scroll to the last links', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 480 });
  await page.goto('/');
  await page.getByRole('button', { name: 'Skip intro' }).click();
  expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBeGreaterThan(480);

  await page.setViewportSize({ width: 1366, height: 768 });
  await page.getByText('More intelligence', { exact: true }).click();
  const lastLink = page.getByRole('link', { name: 'Sustainability & recorded economics' });
  await lastLink.scrollIntoViewIfNeeded();
  await expect(lastLink).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
});

test('reduced motion never requests video and the mobile links fit and work', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const paths: string[] = [];
  page.on('request', (request) => paths.push(new URL(request.url()).pathname));
  await page.goto('/');
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Data and models' })).toBeVisible();
  await expect(page.locator('.scene-poster')).toBeVisible();
  expect(paths).not.toContain('/scenes/home/construction.mp4');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBeGreaterThan(844);
  await expect(page.getByRole('button', { name: 'Replay scene' })).toHaveCount(0);
  expect(await page.locator('.scene-poster img').evaluate((image: HTMLImageElement) => image.currentSrc)).toContain('scene-1280.webp');
  await page.getByText('More intelligence').click();
  await page.getByRole('link', { name: 'Network evolution' }).click();
  await expect(page.getByRole('heading', { name: 'Network evolution' })).toBeVisible();
  await expect(page.locator('.scene-layer')).toHaveCount(1);
  await expect(page.locator(scene('intelligence'))).toHaveAttribute('data-status', 'ready');
  await expect(page.locator('.scene-poster img')).toHaveCSS('transform', 'none');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

test('honors a reduced-motion change during playback', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'Skip intro' })).toBeVisible();
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await expect(page.locator('video')).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Station explorer' })).toBeVisible();
});

test('mobile section navigation discloses only local routes, supports Escape and returns Home', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 740 });
  for (const [url, name] of [['/drive/vehicle-calculator', 'Drive'], ['/engineering/architecture', 'Engineering']]) {
    await page.goto(url);
    const local = section(page, name!);
    await expect(local).toBeHidden();
    await page.getByRole('button', { name, exact: true }).click();
    await expect(local.getByRole('link')).toHaveCount(3);
  }
  await page.goto('/intelligence/demand');
  const toggle = page.getByRole('button', { name: 'Intelligence', exact: true });
  const nav = section(page, 'Intelligence');
  await expect(nav).toBeHidden();
  await toggle.press('Enter');
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await expect(nav.getByRole('link')).toHaveCount(11);
  await expect(nav.getByRole('link', { name: 'Demand analytics' })).toHaveAttribute('aria-current', 'page');
  await nav.getByRole('link', { name: 'Forecasting' }).press('Escape');
  await expect(toggle).toBeFocused();
  await expect(nav).toBeHidden();
  await toggle.click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  await nav.getByRole('link', { name: 'Forecasting' }).click();
  await expect(page).toHaveURL(/forecasting$/);
  await expect(nav).toBeHidden();
  await page.goBack();
  await expect(page).toHaveURL(/demand$/);
  await page.getByRole('link', { name: 'Return to Home' }).click();
  await expect(page).toHaveURL(/\/$/);
});

test('progressively reveals Home navigation against normalized media time', async ({ page }) => {
  await page.goto('/');
  const nav = page.locator('.home-navigation');
  const groups = nav.locator('.feature-nav > section');
  await expect(nav).toHaveAttribute('data-reveal', 'playback');
  const first = groups.first().getByRole('link').first();
  await expect(first).toHaveCSS('opacity', '0');
  await first.focus();
  await expect(first).toBeFocused();
  await expect(groups.first().locator('li').first()).toHaveCSS('outline-style', 'solid');

  const samples = await nav.evaluate(async (element) => {
    return Promise.all([0.14, 0.29, 0.45, 0.70].map(target => new Promise<number[][]>((resolve, reject) => {
      const deadline = performance.now() + 10000;
      const sample = () => {
        const progress = Number(element.style.getPropertyValue('--home-progress'));
        if (progress >= target) {
          resolve([...element.querySelectorAll('.feature-nav > section')].map(group =>
            [...group.querySelectorAll('h2, a, summary')].map(item => Number(getComputedStyle(item).opacity))));
        } else if (performance.now() > deadline) {
          reject(new Error('Playback did not reach ' + target));
        } else requestAnimationFrame(sample);
      };
      sample();
    })));
  });
  const [[earlyDrive, earlyIntelligence, earlyEngineering], [midDrive, midIntelligence, midEngineering],
    [lateDrive, lateIntelligence, lateEngineering], complete] = samples;
  expect(earlyDrive![0]).toBeGreaterThan(0);
  expect(earlyDrive![0]).toBeLessThan(1);
  expect(earlyDrive!.slice(1).every(value => value === 0)).toBe(true);
  expect([earlyIntelligence!, earlyEngineering!].flat().every(value => value === 0)).toBe(true);
  expect(midDrive![1]).toBeGreaterThan(midDrive![3]!);
  expect(midIntelligence![0]).toBeGreaterThan(0);
  expect(midIntelligence![1]).toBe(0);
  expect(midEngineering!.every(value => value === 0)).toBe(true);
  expect(lateDrive!.every(value => value === 1)).toBe(true);
  expect(lateIntelligence![1]).toBeGreaterThan(lateIntelligence![3]!);
  expect(lateEngineering![0]).toBeGreaterThan(0);
  expect(lateEngineering![1]).toBe(0);
  expect(complete!.flat().every(value => value === 1)).toBe(true);
  await expect(page.getByRole('button', { name: 'Replay scene' })).toBeVisible();
});

test('scrolls full openings with the page and keeps map entrances compact', async ({ page }) => {
  await page.goto('/drive/vehicle-calculator');
  const backdrop = page.locator('.scene');
  await expect(backdrop).toHaveCSS('position', 'absolute');
  await expect(page.locator('main')).toBeVisible();
  const before = (await backdrop.boundingBox())!;
  expect(before.height / 900).toBeGreaterThanOrEqual(0.5);
  expect(before.height / 900).toBeLessThanOrEqual(0.65);
  await page.evaluate(() => window.scrollTo(0, 500));
  await expect.poll(async () => (await backdrop.boundingBox())!.y).toBeLessThan(before.y);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1440);

  await page.goto('/intelligence/overview');
  await expect(backdrop).toHaveCSS('position', 'absolute');
  const overviewBefore = (await backdrop.boundingBox())!;
  expect(overviewBefore.height).toBeCloseTo(before.height, 0);
  await page.evaluate(() => window.scrollTo(0, 500));
  await expect.poll(async () => (await backdrop.boundingBox())!.y).toBeLessThan(overviewBefore.y);
  await page.goto('/intelligence/infrastructure');
  await expect(page.locator('.app')).toHaveAttribute('data-workspace-opening', 'compact');
  expect((await backdrop.boundingBox())!.height).toBeLessThan(before.height);
  await page.goto('/drive/trips');
  await expect(page.locator('.app')).not.toHaveAttribute('data-workspace-opening', /.+/);
  expect((await backdrop.boundingBox())!.height).toBeLessThan(before.height);

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/drive/vehicle-calculator');
  await expect(backdrop).toHaveCSS('position', 'absolute');
  await expect(page.locator('.calc-result')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});
