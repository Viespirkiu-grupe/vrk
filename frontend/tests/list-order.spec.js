import { test, expect } from '@playwright/test';
import { installFixtures, routeIndex, index } from './fixtures.js';

// How voters changed the parties' lists (issue #231). Who got a seat because
// of them is worked out in the index build and held by
// tests/test_saraso_vietos.py; this is what a reader sees of it.
const SEIMAS = '2024-seimo', COUNCILS = '2023-kovo-5-savivaldybiu-tarybu-ir-meru', PRESIDENT = '2024-prezidento';
const elections = [
  { id: '2020-seimo', kind: 'seimo', date: '2020-10-11', name: '2020 m. Seimo rinkimai', shortName: '2020 Seimas' },
  { id: COUNCILS, kind: 'savivaldybiu', date: '2023-03-05', name: '2023 m. savivaldybių rinkimai', shortName: '2023 Savivaldybės' },
  { id: PRESIDENT, kind: 'prezidento', date: '2024-05-12', name: '2024 m. prezidento rinkimai', shortName: '2024 Prezidentas' },
  { id: SEIMAS, kind: 'seimo', date: '2024-10-13', name: '2024 m. Seimo rinkimai', shortName: '2024 Seimas' },
];
const parties = { pirma: { n: 'Pirmoji partija' }, antra: { n: 'Antroji partija' }, vieta: { n: 'Vietos sąrašas' } };

// Rows of a list are [the party's place, the final place, `ls`, elected].
let number = 0;
const list = (id, p, name, places, sv) => places.map(([lp, pp, ls, w = ls === 1 || ls === 2]) => ({
  pid: `test-${++number}`, n: `${name} ${lp}`, b: '1970-01-01', k: `${name.toUpperCase()} ${lp}|1970-01-01`,
  e: [{ id, c: `test-${number}`, p, sv, w, lp, pp, ls, m: [null, null, null, null] }],
}));
const rest = (from, to) => Array.from({ length: to - from + 1 }, (_, i) => [from + i, from + i, 0]);
const people = [
  // Three seats and one won in a constituency; 30 was lifted to the top.
  ...list(SEIMAS, 'pirma', 'Pirmininkas', [[30, 1, 2], [2, 2, 0, true], [1, 3, 1], [3, 4, 1], ...rest(5, 19), [4, 20, 3]]),
  ...list(SEIMAS, 'antra', 'Antrininkas', [[1, 1, 1], [2, 2, 1], [3, 3, 1], [4, 4, 1], ...rest(5, 8)]),
  ...list(COUNCILS, 'pirma', 'Akmenietis', [[2, 1, 2], [1, 2, 3]], 0),
  ...list(COUNCILS, 'pirma', 'Vilnietis', [[1, 1, 1], [2, 2, 0]], 1),
  ...list(COUNCILS, 'vieta', 'Vietinis', [[3, 1, 2], [2, 2, 1], [1, 3, 3]], 1),
  ...list(PRESIDENT, 'pirma', 'Prezidentas', [[null, null, null, true]]),
];
const LIFTED = 'test-1';
const WHOLE = { ...index, elections, parties, people, municipalities: ['Akmenės rajono savivaldybė', 'Vilniaus miesto savivaldybė'] };

test.beforeEach(async ({ page }) => {
  await installFixtures(page);
  await routeIndex(page, WHOLE);
  await page.route('**/data/**/*.json', route => route.fulfill({ json: {
    normalized: {}, kandidatavimas: { daugiamandate: { sarasas: 'Pirmoji partija', numerisSarase: 30 }, porinkiminisNumerisSarase: 1 },
  } }));
});

const section = page => page.locator('#listOrder');
const selects = page => section(page).locator('select:visible');
const noOverflow = async page => expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);

test('the sentence, the chart and the table say the same', async ({ page }) => {
  await page.goto(`/suvestine?rinkimai=${SEIMAS}`);
  await expect(section(page).locator('.aggnote').first()).toHaveText('Rinkėjai pakeitė 1 iš 7 sąrašų mandatų.');
  // The most changed list opens, though the other has more seats.
  await expect(selects(page)).toHaveCount(1);
  await expect(selects(page).locator('option')).toHaveText(['Antroji partija (0 iš 4)', 'Pirmoji partija (1 iš 3)']);
  await expect(selects(page)).toHaveValue('pirma');
  await expect(section(page).locator('.list-order-text')).toHaveText(
    'Pirmoji partija: rinkėjai pakeitė 1 iš 3 sąrašo mandatų. Didžiausias šuolis į Seimą: Pirmininkas 30, iš 30 vietos į 1.');

  await expect(section(page).locator('.slope .gained line')).toHaveCount(2); // the line and its legend
  await expect(section(page).locator('.slope .missed line')).toHaveCount(2);
  await expect(section(page).locator('.slope-names .gained a')).toHaveText('Pirmininkas 30');
  await expect(section(page).locator('.slope-names .missed a')).toHaveText('Pirmininkas 4');
  await expect(section(page).locator('.slope-legend')).toContainText('Išrinktas (-a) vienmandatėje apygardoje');

  await expect(section(page).locator('details')).not.toHaveAttribute('open');
  await section(page).locator('details summary').click();
  const rows = section(page).locator('table tbody tr');
  await expect(rows).toHaveCount(20);
  await expect(rows.nth(0).locator('td')).toHaveText(['1', 'Pirmininkas 30', '30', 'taip, dėl rinkėjų']);
  await expect(rows.nth(1).locator('td').last()).toHaveText('išrinktas (-a) vienmandatėje apygardoje');
  await expect(rows.nth(19).locator('td').last()).toHaveText('ne, bet pagal partijos eilę būtų gavęs (-usi)');
  await noOverflow(page);
});

test('every line ends at its person', async ({ page }) => {
  await page.goto(`/suvestine?rinkimai=${SEIMAS}`);
  await expect(section(page).locator('.slope')).toBeVisible();
  const off = await section(page).locator('.slope-body').evaluate(body => {
    const middle = el => { const box = el.getBoundingClientRect(); return box.top + box.height / 2; };
    const dots = [...body.querySelectorAll('circle:last-child')].map(middle);
    return [...body.querySelectorAll('.slope-names > li:not([aria-hidden])')].map(middle).filter(y => !dots.some(dot => Math.abs(dot - y) < 2)).length;
  });
  expect(off).toBe(0);
});

test('a choice is in the address, and a reload keeps it', async ({ page }) => {
  await page.goto(`/suvestine?rinkimai=${SEIMAS}`);
  await selects(page).selectOption('antra');
  await expect(page).toHaveURL(new RegExp(`rinkimai=${SEIMAS}&sarasas=antra$`));
  await expect(section(page).locator('.list-order-text')).toHaveText('Antroji partija: rinkėjai sąrašo mandatų nepakeitė.');
  await page.reload();
  await expect(selects(page)).toHaveValue('antra');
  await expect(section(page)).toBeInViewport();
});

test('councils have a municipality to choose', async ({ page }) => {
  await page.goto(`/suvestine?rinkimai=${COUNCILS}`);
  await expect(selects(page)).toHaveCount(2);
  await expect(selects(page).first()).toHaveValue('vilniaus-miesto-savivaldybe');
  await expect(section(page).locator('.list-order-text')).toContainText('Didžiausias šuolis į tarybą: Vietinis 3, iš 3 vietos į 1.');
  await selects(page).first().selectOption('akmenes-rajono-savivaldybe');
  await expect(selects(page).last().locator('option')).toHaveText(['Pirmoji partija (1 iš 1)']);
  await expect(page).toHaveURL(/savivaldybe=akmenes-rajono-savivaldybe/);
  await noOverflow(page);
});

test('a list picked in the sidebar\'s municipality is linked with it', async ({ page }) => {
  await page.goto(`/suvestine?rinkimai=${COUNCILS}`);
  await expect(selects(page)).toHaveCount(2);
  if (await page.locator('#filterToggle').isVisible()) await page.locator('#filterToggle').click();
  await page.locator('#fMunicipality').selectOption({ label: 'Akmenės rajono savivaldybė' });
  await expect(selects(page).first()).toHaveValue('akmenes-rajono-savivaldybe');
  await selects(page).last().dispatchEvent('change');
  await expect(page).toHaveURL(/savivaldybe=akmenes-rajono-savivaldybe&sarasas=pirma$/);
  await expect(section(page)).toContainText('Iš šoninių filtrų šiai daliai taikoma tik savivaldybė.');
  // The sidebar's next one is followed too.
  await page.locator('#fMunicipality').selectOption({ label: 'Vilniaus miesto savivaldybė' });
  await expect(selects(page).first()).toHaveValue('vilniaus-miesto-savivaldybe');
  await expect(page).toHaveURL(/savivaldybe=vilniaus-miesto-savivaldybe&sarasas=pirma$/);
});

test('an election chosen before the lists load keeps no list that did not stand', async ({ page }) => {
  await routeIndex(page, WHOLE, { delays: { order: 1500 } });
  await page.goto(`/suvestine?rinkimai=${SEIMAS}&sarasas=antra`);
  await expect(section(page)).toContainText('kraunama');
  await page.locator('#aggElection').selectOption(COUNCILS);
  await expect(selects(page)).toHaveCount(2);
  await expect(page).toHaveURL(new RegExp(`rinkimai=${COUNCILS}$`));
  await expect(section(page).locator('.slope')).toBeVisible();
  // Nor does the page jump to a section nobody asked for.
  expect(await section(page).evaluate(el => el.getBoundingClientRect().top)).toBeGreaterThan(200);
});

test('lists that arrive late leave a reader who is typing alone', async ({ page }) => {
  await routeIndex(page, WHOLE, { delays: { order: 1500 } });
  await page.goto(`/suvestine?rinkimai=${SEIMAS}&sarasas=antra`);
  await expect(section(page)).toContainText('kraunama');
  await page.locator('#search').focus();
  const top = await page.evaluate(() => scrollY);
  await expect(section(page).locator('.slope')).toBeVisible();
  await expect(page.locator('#search')).toBeFocused();
  expect(await page.evaluate(() => scrollY)).toBe(top);
});

test('an election without lists has no section', async ({ page }) => {
  await page.goto(`/suvestine?rinkimai=${PRESIDENT}`);
  await expect(page.locator('#aggElection')).toBeVisible();
  await expect(section(page)).toBeHidden();
  await page.goto('/suvestine?rinkimai=2020-seimo');
  await expect(section(page)).toBeHidden();
});

test('a card says both places and opens the list, and Back returns', async ({ page }) => {
  await page.goto(`/asmuo/${LIFTED}`);
  const card = page.locator('#person details.ecard').first();
  if (await card.getAttribute('open') === null) await card.locator('summary').first().click();
  await expect(card.locator('.list-places')).toHaveText('Sąraše: partijos skirta vieta 30, galutinė 1. Mandatas dėl rinkėjų. Visas sąrašas');
  // Said once: the raw rows of the same places are gone.
  await expect(card).not.toContainText('Numeris sąraše');
  await card.locator('.list-places a').click();
  await expect(page).toHaveURL(new RegExp(`/suvestine\\?rinkimai=${SEIMAS}&sarasas=pirma$`));
  await expect(selects(page)).toHaveValue('pirma');
  await expect(section(page)).toBeInViewport();
  await page.goBack();
  await expect(page).toHaveURL(new RegExp(`/asmuo/.*${LIFTED}$`));
  await expect(page.locator('#person .list-places').first()).toBeVisible();
});

test('leaving and coming back while the lists load still shows them', async ({ page }) => {
  await routeIndex(page, WHOLE, { delays: { order: 1500 } });
  await page.goto(`/suvestine?rinkimai=${SEIMAS}`);
  await expect(section(page)).toContainText('kraunama');
  await page.evaluate(() => history.pushState(null, '', '/iskelejai'));
  await page.evaluate(() => dispatchEvent(new PopStateEvent('popstate')));
  await expect(section(page)).toHaveCount(0);
  await page.goBack();
  await expect(section(page).locator('.slope')).toBeVisible();
});

test('a failed load says so in its place and can be asked again', async ({ page }) => {
  await routeIndex(page, WHOLE, { failed: ['order'] });
  await page.goto(`/suvestine?rinkimai=${SEIMAS}`);
  await expect(section(page).locator('.error-state')).toBeVisible();
  await expect(page.locator('#aggElection')).toBeVisible();
  await routeIndex(page, WHOLE);
  await section(page).getByRole('button', { name: 'Įkelti dar kartą' }).click();
  await expect(section(page).locator('.slope')).toBeVisible();
});
