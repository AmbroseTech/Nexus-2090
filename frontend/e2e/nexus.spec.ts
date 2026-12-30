import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'

async function demo(page: Page) {
  await page.goto('/login')
  await page.getByRole('button', { name: 'Enter with the demo account' }).click()
  await expect(page).toHaveURL(/\/app/)
}

const audit = async (page: Page) =>
  (await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze()).violations.map((v) => `${v.id}: ${v.nodes[0].target}`)

test('landing page explains the product and leads to sign in', async ({ page }) => {
  await page.goto('/')
  const heading = page.getByRole('heading', { level: 1 })
  await expect(heading).toHaveText(/intelligent\s+workforce/i)
  await expect(heading.locator('..')).toHaveCSS('opacity', '1') // contrast is only meaningful once the intro has faded in
  expect(await audit(page)).toEqual([])
  await page.getByRole('link', { name: /Launch a mission/ }).first().click()
  await expect(page).toHaveURL(/\/login/)
})

test('private pages need a session', async ({ page }) => {
  await page.goto('/app/missions')
  await expect(page).toHaveURL(/\/login/)
})

test('Google sign-in is offered and its problems are explained', async ({ page }) => {
  await page.goto('/login?google=exists')
  await expect(page.getByRole('alert')).toContainText('connect Google in Settings')
  await expect(page.getByRole('link', { name: 'Continue with Google' })).toHaveAttribute('href', '/api/auth/google/start?next=%2Fapp')
  expect(await audit(page)).toEqual([])
})

test('a mission runs live from objective to verified report', async ({ page }) => {
  await demo(page)
  await page.getByRole('textbox').first().fill('Compare two approaches and build a small calculator with tests')
  await page.getByText('Inject a controlled failure').click()
  await page.getByRole('button', { name: 'Launch mission' }).click()
  await expect(page).toHaveURL(/\/app\/missions\/[0-9a-f]{32}/)
  await expect(page.getByRole('button', { name: 'Pause' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Pause' })).toBeHidden({ timeout: 60_000 })
  await page.getByRole('tab', { name: /Deliverables|Report/ }).first().click()
  await expect(page.getByRole('heading', { name: 'Verification record' })).toBeVisible()
  await page.getByRole('tab', { name: /Replay/ }).click()
  await page.getByRole('slider').fill('7')
  await expect(page.getByText(/^8 of \d+$/)).toBeVisible()
})

for (const path of ['', '/missions', '/network', '/marketplace', '/memory', '/tools', '/observatory', '/verification', '/archives', '/settings']) {
  test(`page ${path || '/overview'} renders, is accessible and fits a phone`, async ({ page }) => {
    const errors: string[] = []
    page.on('pageerror', (e) => errors.push(e.message))
    await demo(page)
    await page.goto(`/app${path}`)
    await expect(page.locator('h1')).toHaveCount(1)
    await page.waitForTimeout(800)
    expect(await audit(page)).toEqual([])
    await page.setViewportSize({ width: 390, height: 844 })
    await page.waitForTimeout(300)
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0)
    expect(errors).toEqual([])
  })
}
