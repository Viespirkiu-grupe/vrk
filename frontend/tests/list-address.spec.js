// The search and the filters in the front page's address (issue #257).
import { test, expect } from '@playwright/test';
import { installFixtures } from './fixtures.js';

const rows = page => page.locator('#results .row');
const openFilters = page => page.locator('#filterToggle').click();

test.beforeEach(async ({ page }) => { await installFixtures(page); });

test('a filtered list has an address that opens it again', async ({ page }) => {
  await page.goto('/');
  await expect(rows(page)).toHaveCount(3);
  const entries = await page.evaluate(() => history.length);
  await openFilters(page);
  await page.locator('#search').fill('ona');
  await page.locator('#fElection').selectOption('2024-seimo');
  await page.locator('#fParty').selectOption('test-party');
  await page.locator('#fMunicipality').selectOption({ label: 'Akmenės rajono' });
  await page.locator('#fConstituency').selectOption({ label: 'Aukštaitijos' });
  await page.locator('#fRole').selectOption({ label: 'Seimo narys' });
  await page.locator('#fWon').selectOption('won');
  const address = '/?q=ona&rinkimai=2024-seimo&partija=test-party&savivaldybe=akmenes-rajono&apygarda=aukstaitijos&pareigos=seimo-narys&rezultatas=isrinkti';
  await expect(page).toHaveURL(address);
  expect(await page.evaluate(() => history.length)).toBe(entries);

  await page.reload();
  await expect(rows(page)).toHaveCount(1);
  await expect(page.locator('#search')).toHaveValue('ona');
  await expect(page.locator('#filterToggle')).toContainText('(6)');
  await expect(page.locator('#fMunicipality')).toHaveValue('0');
  await expect(page).toHaveURL(address);

  await openFilters(page);
  await page.locator('#resetFiltersBtn').click();
  await expect(rows(page)).toHaveCount(3);
  await expect(page).toHaveURL('/');
});

test('Back and Forward return to the list as it was', async ({ page }) => {
  await page.goto('/?tautybe=lenkai');
  await expect(rows(page)).toHaveCount(1);
  await rows(page).locator('.rowmain').click();
  await expect(page.locator('#person h1')).toHaveText('Rūta PAVYZDINĖ');
  // Beside a person the address is theirs.
  const person = page.url();
  await openFilters(page);
  await page.locator('#resetFiltersBtn').click();
  await expect(rows(page)).toHaveCount(3);
  await expect(page).toHaveURL(person);

  await page.goBack();
  await expect(page).toHaveURL('/?tautybe=lenkai');
  await expect(rows(page)).toHaveCount(1);
  await expect(page.locator('#fNationality')).toHaveValue('1');
  await page.goForward();
  await expect(page.locator('#person h1')).toHaveText('Rūta PAVYZDINĖ');
  await expect(rows(page)).toHaveCount(1);
});

test('the front page opened from another view has the filters chosen there', async ({ page }) => {
  await page.goto('/partiju-keitimai');
  await openFilters(page);
  await page.locator('#fWon').selectOption('lost');
  await expect(page).toHaveURL('/partiju-keitimai');
  await page.locator('.navbar-brand').click();
  await expect(page).toHaveURL('/?rezultatas=neisrinkti');
  await expect(rows(page)).toHaveCount(2);
});

test('a word typed just before leaving is in the address on Back', async ({ page }) => {
  await page.goto('/');
  await expect(rows(page)).toHaveCount(3);
  await page.evaluate(() => {
    const search = document.getElementById('search');
    search.value = 'jonas';
    search.dispatchEvent(new Event('input'));
    document.querySelector('#results .rowmain').click();
  });
  await expect(page).toHaveURL(/\/asmuo\//);
  await page.goBack();
  await expect(page).toHaveURL('/?q=jonas');
  await expect(rows(page)).toHaveCount(1);
});

test('unknown values are ignored', async ({ page }) => {
  await page.goto('/?rinkimai=1812-seimo&savivaldybe=0&rezultatas=isrinkti&kita=1');
  await expect(rows(page)).toHaveCount(1);
  await expect(page.locator('#filterToggle')).toContainText('(1)');
  await expect(page.locator('#fElection')).toHaveValue('');
  await expect(page.locator('#fMunicipality')).toHaveValue('');
});

test('until the list is in, a filtered address shows nobody', async ({ page }) => {
  await installFixtures(page, { delays: { list: 1000 } });
  await page.goto('/?rezultatas=isrinkti');
  await expect(page.locator('#topstats')).toContainText('3 asmenys');
  await expect(page.locator('#count')).toHaveText('kraunama…');
  await expect(rows(page)).toHaveCount(0);
  // Typing meanwhile keeps the filter.
  await page.locator('#search').fill('ona');
  await expect(page).toHaveURL('/?q=ona&rezultatas=isrinkti');
  await expect(rows(page)).toHaveCount(1);
});

test('a browser that refuses another address still searches', async ({ page }) => {
  await page.goto('/');
  await expect(rows(page)).toHaveCount(3);
  await page.evaluate(() => { history.replaceState = () => { throw new DOMException('too many', 'SecurityError'); }; });
  await page.locator('#search').fill('jonas');
  await expect(rows(page)).toHaveCount(1);
  await rows(page).locator('.rowmain').click();
  await expect(page.locator('#person h1')).toHaveText('Jonas BANDOMASIS');
});
