import { defineConfig } from '@playwright/test';
import path from 'node:path';
process.env.PLAYWRIGHT_BROWSERS_PATH = path.resolve('.browsers');
export default defineConfig({
  testDir: './tests', fullyParallel: true, workers: 2,
  use: { baseURL: process.env.BASE_URL ?? 'http://127.0.0.1:4173', browserName: 'chromium', channel: 'chromium', trace: 'retain-on-failure' },
  webServer: process.env.BASE_URL ? [] : [
    { command: '../.venv/bin/python -m uvicorn building_location.api.app:create_app --factory --host 127.0.0.1 --port 8001 --no-access-log --no-proxy-headers', url: 'http://127.0.0.1:8001/health/ready', env: { DATASET_PATH: '../backend/tests/fixtures/example_data.json' }, reuseExistingServer: false },
    { command: 'npm run preview -- --port 4173', url: 'http://127.0.0.1:4173', env: { BACKEND_URL: 'http://127.0.0.1:8001' }, reuseExistingServer: false },
  ],
});
