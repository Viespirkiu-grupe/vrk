import { test, expect } from '@playwright/test';
import { installFixtures } from './fixtures.js';

test('a missing address gets a page of the site, with status 404 and ways on (#259)', async ({ page }) => {
  const response = await page.goto('/nera-tokio-puslapio');
  expect(response.status()).toBe(404);
  await expect(page).toHaveTitle('Puslapis nerastas – Viešpirkiai');
  await expect(page.locator('html')).toHaveAttribute('lang', 'lt');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Puslapis nerastas');
  const main = page.locator('main');
  await expect(main.getByRole('link', { name: 'Rinkimų suvestinė' })).toHaveAttribute('href', '/suvestine');
  for (const width of [page.viewportSize().width, 320]) {
    await page.setViewportSize({ width, height: 800 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `fits ${width} px`).toBe(true);
  }
  await installFixtures(page);
  await main.getByRole('link', { name: 'Kandidatų paieška' }).click();
  await expect(page.locator('#search')).toBeVisible();
});
