import { defineConfig, devices } from '@playwright/test'

const port = process.env.PORT ?? '8100'

export default defineConfig({
  testDir: 'e2e',
  timeout: 90_000,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: { baseURL: `http://localhost:${port}`, trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], channel: process.env.PW_CHANNEL } }],
  webServer: {
    command: 'alembic upgrade head && python -m tests.e2e_server',
    cwd: '../backend',
    url: `http://localhost:${port}/api/health`,
    env: { PORT: port, NEXUS_STATIC_DIR: '../frontend/dist' },
    reuseExistingServer: !process.env.CI,
  },
})
