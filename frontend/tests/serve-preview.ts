import type { FullConfig } from '@playwright/test';
import { preview } from 'vite';

export default async function servePreview(config: FullConfig) {
  const baseURL = config.projects[0]?.use.baseURL;
  if (!baseURL) throw new Error('Set a baseURL for the production preview tests.');
  const url = new URL(baseURL);
  const server = await preview({
    preview: { host: url.hostname, port: Number(url.port), strictPort: true },
  });
  return () => server.close();
}
