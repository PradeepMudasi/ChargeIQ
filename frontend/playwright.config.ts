import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  globalSetup: './tests/serve-preview.ts',
  timeout: 45_000,
  use: {
    baseURL: process.env.CHARGEIQ_TEST_BASE_URL ?? 'http://127.0.0.1:4173',
    channel: 'chrome',
    viewport: { width: 1440, height: 900 },
  },
});
