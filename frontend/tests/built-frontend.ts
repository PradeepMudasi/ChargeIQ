import { resolve } from 'node:path';
import type { Route } from '@playwright/test';

export function serveBuiltFrontend(route: Route) {
  // When reusing the dev server, serve the production client through the same origin.
  // API requests and media still go through the running frontend and its local proxy.
  if (process.env.CHARGEIQ_TEST_BASE_URL) {
    const request = route.request();
    const { pathname } = new URL(request.url());
    if (request.isNavigationRequest() && !pathname.startsWith('/api/')) {
      return route.fulfill({ path: resolve('dist/index.html'), contentType: 'text/html' });
    }
    if (/^\/assets\/[a-zA-Z0-9_.-]+$/.test(pathname)) {
      return route.fulfill({ path: resolve('dist' + pathname) });
    }
  }
  return route.continue();
}
