import {defineConfig} from '@playwright/test'
import {existsSync} from 'node:fs'

export default defineConfig({
  testDir: './tests',
  workers: 1,
  timeout: 60_000,
  use: {
    baseURL: 'http://127.0.0.1:5174',
    launchOptions: {executablePath: existsSync('/usr/bin/chromium') ? '/usr/bin/chromium' : undefined},
  },
  webServer: {
    command: 'npm run dev -- --port 5174',
    env: {RECONCILE_API: 'http://127.0.0.1:8011'},
    url: 'http://127.0.0.1:5174',
  },
})
