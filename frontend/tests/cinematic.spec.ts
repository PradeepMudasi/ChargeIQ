import { expect, test } from '@playwright/test';

test.beforeEach(async ({ context }) => {
  await context.route('**/*', (route) => {
    const url = new URL(route.request().url());
    return url.origin === 'http://127.0.0.1:4173' ? route.continue() : route.abort();
  });
});

test('plays the actual intro through its final frame without resetting navigation', async ({ page }) => {
  await page.goto('/');
  const video = page.locator('video');
  await expect(page.getByRole('button', { name: 'Skip intro' })).toBeVisible();
  expect(await page.getByRole('link', { name: 'ChargeIQ home' }).isVisible()).toBe(true);
  expect(await page.getByRole('heading', { level: 1 }).isVisible()).toBe(true);
  expect(await page.getByText('Plan electric journeys.', { exact: false }).isVisible()).toBe(true);
  await expect(page.getByRole('link', { name: 'Station explorer' })).toHaveCount(0);
  await expect.poll(() => video.evaluate((element) => element.currentTime)).toBeGreaterThan(0);
  expect(await video.evaluate((element) => element.muted && element.playsInline)).toBe(true);
  const navigation = page.getByRole('navigation', { name: 'ChargeIQ features' });
  await expect(navigation.locator('section[inert]')).toHaveCount(0, { timeout: 30_000 });
  const earlyLink = await navigation.getByRole('link', { name: 'Station explorer' }).elementHandle();
  await expect(page.getByRole('button', { name: 'Replay scene' })).toBeVisible({ timeout: 30_000 });
  expect(await video.evaluate((element) => element.ended)).toBe(true);
  expect(await earlyLink?.evaluate((link) => link.isConnected && !link.closest('[inert]'))).toBe(true);
  await expect(page.locator('.scene-poster')).toHaveCSS('opacity', '1');
  expect(await page.locator('.scene img').evaluate((element) => element.naturalWidth)).toBeGreaterThan(0);
});

test('staggers navigation and allows a route change at 70% playback', async ({ page }) => {
  await page.goto('/');
  const video = page.locator('video');
  await expect.poll(() => video.evaluate((element) => element.currentTime)).toBeGreaterThan(0);
  await video.evaluate((element) => {
    element.pause();
    element.currentTime = element.duration * 0.62;
  });

  const navigation = page.getByRole('navigation', { name: 'ChargeIQ features' });
  const interactiveGroups = navigation.locator('section:not([inert])');
  await expect(interactiveGroups.getByRole('heading')).toHaveText(['Drive']);

  await video.evaluate((element) => {
    // Allow for the browser rounding media time to microseconds.
    element.currentTime = element.duration * 0.70 + 0.000001;
  });
  await expect(interactiveGroups.getByRole('heading')).toHaveText(['Drive', 'Intelligence', 'Engineering']);
  await expect(navigation.getByRole('link')).toHaveCount(9);
  await expect(navigation.getByText('More intelligence', { exact: true })).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole('button', { name: 'Skip intro' })).toBeVisible();
  expect(await video.evaluate((element) => element.ended)).toBe(false);
  await navigation.getByRole('link', { name: 'Data and models' }).click();
  await expect(page).toHaveURL(/\/engineering\/data-models$/);
  await expect(page.getByRole('heading', { name: 'Data and models' })).toBeVisible();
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

test('keeps the scene on editorial routes and removes it for map workspaces', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Skip intro' }).click();
  const scene = await page.locator('.scene').elementHandle();
  await page.getByRole('link', { name: 'Data and models' }).click();
  await expect(page.getByRole('heading', { name: 'Data and models' })).toBeVisible();
  await expect(page.locator('main')).toBeFocused();
  expect(await scene?.evaluate((element) => element === document.querySelector('.scene'))).toBe(true);
  await page.getByRole('link', { name: 'Home', exact: true }).click();
  await page.getByText('More intelligence').click();
  await page.getByRole('link', { name: 'Site geography' }).click();
  await expect(page.getByText('Map workspace in development')).toBeVisible();
  await expect(page.locator('.scene')).toHaveCount(0);
  await page.goBack();
  await expect(page.getByRole('button', { name: 'Replay scene' })).toBeVisible();
  await expect(page.locator('video')).toHaveCount(0);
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
  await page.route('**/scenes/home/final.jpg', (route) => route.fulfill({ status: 404, body: '' }));
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'Replay scene' })).toBeVisible({ timeout: 30_000 });
  await expect(page.locator('video')).toBeVisible();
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
  await page.getByText('More intelligence').click();
  await page.getByRole('link', { name: 'Network evolution' }).click();
  await expect(page.getByRole('heading', { name: 'Network evolution' })).toBeVisible();
});

test('honors a reduced-motion change during playback', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'Skip intro' })).toBeVisible();
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await expect(page.locator('video')).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Station explorer' })).toBeVisible();
});
