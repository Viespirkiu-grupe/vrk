import { test, expect } from '@playwright/test';
import { installFixtures } from './fixtures.js';

test('the page about the MCP server stands on its own', async ({ page }) => {
  const errors = [];
  const asked = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (['error', 'warning'].includes(message.type())) errors.push(message.text()); });
  page.on('request', request => asked.push(new URL(request.url()).pathname));
  const response = await page.goto('/mcp');
  expect(response.status()).toBe(200);
  expect(new URL(page.url()).pathname, 'the address people copy does not redirect').toBe('/mcp');
  await expect(page).toHaveTitle('MCP serveris – Viešpirkiai VRK');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Rinkimų duomenys Jūsų DI programoje');
  await expect(page.locator('.mcp-categories li')).toHaveCount(6);
  await expect(page.locator('.mcp-answer tbody tr')).toHaveCount(8);
  await expect(page.locator('.skip-link')).toHaveText(['Pereiti prie turinio']);
  expect(asked.filter(path => path.endsWith('.json')), 'it reads no index').toEqual([]);
  for (const width of [page.viewportSize().width, 320]) {
    await page.setViewportSize({ width, height: 800 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `fits ${width} px`).toBe(true);
    expect(await page.evaluate(() => document.querySelector('.mcp-answer table').getBoundingClientRect().right <= document.querySelector('.mcp-answer').getBoundingClientRect().right), `the table fits ${width} px`).toBe(true);
  }
  expect(errors).toEqual([]);
});

test('a copy button copies its own text, and selects it where it may not copy', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await page.goto('/mcp');
  const copied = () => page.evaluate(() => navigator.clipboard.readText());
  const boxes = () => page.locator('[data-copy]').evaluateAll(all => all.map(({ offsetWidth, offsetHeight, offsetTop }) => [offsetWidth, offsetHeight, offsetTop]));
  const before = await boxes();
  for (const button of await page.locator('[data-copy]').all()) await button.click();
  await expect(page.locator('[data-copy]')).toHaveText(['✓', '✓', '✓', '✓']);
  expect(await boxes(), 'nothing moves').toEqual(before);
  await page.getByRole('button', { name: 'Kopijuoti URL' }).first().click();
  await expect(page.locator('#copied')).toHaveText('Nukopijuota');
  expect(await copied()).toBe('https://vrk.viespirkiai.org/mcp');
  await expect(page.getByRole('button', { name: 'Kopijuoti URL' })).toHaveCount(2);
  await page.getByRole('button', { name: 'Kopijuoti .mcp.json' }).click();
  await expect.poll(async () => JSON.parse(await copied()).mcpServers?.vrk).toEqual({ type: 'http', url: 'https://vrk.viespirkiai.org/mcp' });

  await page.evaluate(() => { navigator.clipboard.writeText = () => Promise.reject(new Error('no')); });
  await page.getByRole('button', { name: /Claude Code/ }).click();
  expect(await page.evaluate(() => getSelection().toString())).toBe('claude mcp add --transport http vrk https://vrk.viespirkiai.org/mcp');
});

test('the dashboard links to it, and its menu leads back into the views', async ({ page }) => {
  await installFixtures(page);
  const openMenu = async () => {
    const menu = page.getByRole('button', { name: 'Atidaryti meniu', exact: true });
    if (await menu.isVisible()) await menu.click();
  };
  await page.goto('/');
  await expect(page.locator('#results .row')).toHaveCount(3);
  await page.getByRole('contentinfo').getByRole('link', { name: 'MCP', exact: true }).click();
  await expect(page.locator('.mcp')).toBeVisible();
  await openMenu();
  await expect(page.getByRole('banner').getByRole('link', { name: 'MCP', exact: true })).toHaveAttribute('aria-current', 'page');
  await page.getByRole('link', { name: 'Iškėlėjai', exact: true }).click();
  await expect(page.locator('#nominatorPick')).toBeVisible();
  await openMenu();
  await page.getByRole('banner').getByRole('link', { name: 'MCP', exact: true }).click();
  await expect(page.locator('.mcp')).toBeVisible();
  await page.goBack();
  await expect(page.locator('#nominatorPick')).toBeVisible();
});
