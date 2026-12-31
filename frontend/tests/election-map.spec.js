import { test, expect } from '@playwright/test';
import { installFixtures, routeIndex, index } from './fixtures.js';

// The election map (issue #234), over the files the page ships. What a list
// is compared with is held by tests/test_election_map.py, and the words by
// tests/test_election_map_page.py; this is what a reader does with them.
const election = (id, kind, date, shortName) => ({ id, kind, date, name: `${shortName} rinkimai`, shortName });
const COUNCILS = '2023-kovo-5-savivaldybiu-tarybu-ir-meru';
const elections = [
  election('2012-seimo', 'seimo', '2012-10-14', '2012 Seimas'),
  election('2016-seimo', 'seimo', '2016-10-09', '2016 Seimas'),
  election(COUNCILS, 'savivaldybiu', '2023-03-05', '2023 Savivaldybės'),
  election('2024-prezidento', 'prezidento', '2024-05-12', '2024 Prezidentas'),
  election('2024-seimo', 'seimo', '2024-10-13', '2024 Seimas'),
];
const parties = { lsdp: { n: 'LSDP' }, 'ts-lkd': { n: 'TS-LKD' }, 'nemuno-ausra': { n: 'NA' }, 'vieningas-kaunas': { n: 'Vieningas Kaunas' } };
const person = (key, name, places) => ({
  pid: `test-${key}`, n: name, b: '1970-01-01', k: `${name.toUpperCase()}|1970-01-01`,
  e: places.map(([id, extra]) => ({ id, c: `test-${key}`, w: true, m: [null, null, null, null], ...extra })),
});
const people = [
  person('e', 'Narė SEIME', [['2024-seimo', { p: 'lsdp', lp: 1, pp: 1, ls: 1 }]]),
  person('f', 'Narys SEIME', [['2024-seimo', { p: 'ts-lkd', lp: 1, pp: 1, ls: 1 }]]),
  person('a', 'Vardenė PAVARDENĖ', elections.filter(e => e.kind !== 'prezidento').map(e => [e.id, { p: 'lsdp' }])),
  person('b', 'Narys KAUNIETIS', [[COUNCILS, { p: 'lsdp', sv: 0, lp: 1, pp: 1, ls: 1 }]]),
  person('c', 'Narys VILNIETIS', [[COUNCILS, { p: 'lsdp', sv: 1, lp: 1, pp: 1, ls: 1 }]]),
  // A local list, which has no map.
  person('g', 'Vietinė KAUNIETĖ', [[COUNCILS, { p: 'vieningas-kaunas', sv: 0, lp: 1, pp: 1, ls: 1 }]]),
  person('h', 'Antra KAUNIETĖ', [[COUNCILS, { p: 'ts-lkd', sv: 0, lp: 1, pp: 1, ls: 1 }]]),
  person('i', 'Narys DVITŪKSTANTIS', [['2012-seimo', { p: 'ts-lkd', lp: 1, pp: 1, ls: 1 }]]),
  person('j', 'Didysis SĄRAŠAS', [['2012-seimo', { p: 'lsdp', lp: 1, pp: 1, ls: 1 }]]),
  person('k', 'Didžioji SĄRAŠĖ', [['2012-seimo', { p: 'lsdp', lp: 2, pp: 2, ls: 1 }]]),
  // VRK's file has the name in capitals.
  person('d', 'Gitanas NAUSĖDA', [['2024-prezidento', {}]]),
];
const WHOLE = { ...index, elections, parties, people, municipalities: ['Kauno miesto savivaldybė', 'Vilniaus miesto savivaldybė'] };

test.beforeEach(async ({ page }) => {
  await installFixtures(page);
  await routeIndex(page, WHOLE);
});

const map = page => page.locator('#electionMap');
const text = page => map(page).locator('.map-text');
const municipality = page => map(page).getByRole('combobox', { name: 'Savivaldybė' });
const mode = (page, name) => map(page).getByRole('button', { name, exact: true });
const noOverflow = async page => expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);

test('an election before 2016 has no map', async ({ page }) => {
  await page.goto('/suvestine?rinkimai=2012-seimo');
  await expect(page.locator('#aggElection')).toHaveValue('2012-seimo');
  await expect(map(page)).toBeHidden();
  await expect(page.locator('#person')).toContainText('Šių rinkimų balsų skaičių duomenyse nėra.');
});

test('the picker, the switch, the panel and the table agree', async ({ page }) => {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('/suvestine?rinkimai=2024-seimo');
  await expect(text(page)).toContainText('LSDP: 19,7 % balsų. Pirmoji vieta – 37 iš 60 savivaldybių.');
  const picks = map(page).locator('.map-picks > button:not(.map-more)');
  await expect(picks.filter({ visible: true })).toHaveCount(8);
  await expect(picks.first()).toHaveAttribute('aria-pressed', 'true');
  await expect(picks.first()).toContainText('19,7 %');
  await expect(map(page).locator('.map-drawing > path[data-at]')).toHaveCount(61);

  await mode(page, 'Pokytis').click();
  await expect(page).toHaveURL(/rinkimai=2024-seimo&rodyti=pokytis$/);
  await expect(mode(page, 'Pokytis')).toBeFocused();
  await expect(text(page)).toContainText('dalis padidėjo 59 iš 60 savivaldybių');

  await municipality(page).selectOption({ label: 'Pakruojo rajono savivaldybė' });
  await expect(page).toHaveURL(/savivaldybe=pakruojo-rajono-savivaldybe$/);
  const row = map(page).locator('.map-panel tr.current');
  await expect(row.locator('th')).toHaveText('LSDP');
  await expect(row.locator('td')).toHaveText(['43,1 %', '19,7 %', /^\+24,1 proc\.\sp\.\+[\d\s]+ bals/]);
  await expect(map(page).locator('.map-panel')).toContainText(/Aktyvumas: \d+,\d\s% \(balsavo/);
  await expect(map(page).locator('.map-line')).toHaveText(/^Pakruojo rajono savivaldybė: \+24,1 proc\.\sp\. \(2020\sm\. 19,0\s%, 2024\sm\. 43,1\s%\)$/);

  await map(page).locator('details summary').click();
  const rows = map(page).locator('.map-table tbody tr');
  await expect(rows).toHaveCount(61);
  await expect(rows.first().locator('th')).toHaveText('Pakruojo rajono savivaldybė');
  await expect(rows.first().locator('td')).toHaveText(['+24,1', '19,0 %', '43,1 %']);
  await expect(rows.nth(59).locator('th')).toHaveText('Neringos savivaldybė');
  await expect(rows.last().locator('th')).toHaveText('Užsienyje');
  // The table fills its box, without a second frame inside the first.
  expect(await map(page).locator('.map-whole').evaluate(el => {
    const box = el.getBoundingClientRect(), table = el.querySelector('.tablewrap').getBoundingClientRect();
    return [table.left - box.left, box.right - table.right].map(Math.round);
  })).toEqual([1, 1]);
  await noOverflow(page);
  expect(errors).toEqual([]);
});

test('the last card shows the rest of the lists', async ({ page }) => {
  await page.goto('/suvestine?rinkimai=2024-seimo');
  const picks = map(page).locator('.map-picks > button:not(.map-more)');
  const more = map(page).getByRole('button', { name: 'Rodyti visus' });
  await expect(more).toHaveText('+7Rodyti visus');
  // On a phone it would stand over the maps, so there it is at the row's end.
  if (page.viewportSize().width > 700) await expect(more).toBeInViewport({ ratio: .5 });
  await more.click();
  await expect(picks.filter({ visible: true })).toHaveCount(15);
  await expect(picks.nth(8)).toBeFocused();
  await expect(more).toBeHidden();
});

test('a card reached with Tab is in full view', async ({ page }) => {
  await page.goto('/suvestine?rinkimai=2024-seimo');
  const picks = map(page).locator('.map-picks > button:not(.map-more)');
  await picks.first().focus();
  for (const at of [1, 2, 3, 4, 5, 6, 7, 6, 5, 4, 3, 2, 1, 0]) {
    await page.keyboard.press(await picks.nth(at + 1).evaluate(el => el === document.activeElement) ? 'Shift+Tab' : 'Tab');
    await expect(picks.nth(at)).toBeFocused();
    await expect.poll(() => picks.nth(at).evaluate(el => {
      const { left, right, top, height } = el.getBoundingClientRect();
      return [left + 2, right - 2].every(x => el.contains(document.elementFromPoint(x, top + height / 2)));
    })).toBe(true);
  }
});

test('the scale is whole and the same for every list', async ({ page }) => {
  await page.goto('/suvestine?rinkimai=2024-seimo&zemelapis=laisves-partija');
  const legend = map(page).locator('.map-legend');
  await expect(legend.locator('rect')).toHaveCount(6);
  await expect(legend.locator('.map-limits > span')).toHaveText(['5 %', '10 %', '20 %', '30 %', '45 %']);
  const scale = await legend.innerHTML();
  await map(page).locator('.map-picks > button').first().click();
  await expect(text(page)).toContainText('LSDP: 19,7 % balsų.');
  expect(await legend.innerHTML()).toBe(scale);
  // LSDP lost ground in one municipality only, and the scale has every loss.
  await mode(page, 'Pokytis').click();
  await expect(legend.locator('rect')).toHaveCount(7);
  await expect(legend.locator('.map-limits > span')).toHaveText(['−10', '−5', '−1', '+1', '+5', '+10']);
  await expect(legend).toContainText('nuo −5 iki −10 proc.');
});

test('votes abroad are a globe on the map and the last choice', async ({ page }) => {
  await page.goto('/suvestine?rinkimai=2024-seimo&zemelapis=ts-lkd');
  const globe = map(page).locator('.map-drawing > path[data-at="60"]');
  await expect(globe).toHaveClass('r4 map-sea');
  await expect(map(page).locator('.map-land')).toHaveClass('map-land r4');
  await expect(map(page).locator('.map-panel')).toContainText('Įskaitant balsus iš užsienio.');
  await expect(municipality(page).locator('option').last()).toHaveText('Užsienyje (Pasaulio lietuvių)');
  await globe.click({ position: { x: 5, y: 12 } });
  await expect(page).toHaveURL(/savivaldybe=uzsienyje$/);
  await expect(municipality(page)).toHaveValue('uzsienyje');
  await expect(map(page).locator('.map-line')).toHaveText(/^Užsienyje: 34,0\s% \(10\s894 balsai\)$/);
  const panel = map(page).locator('.map-panel');
  await expect(panel.locator('thead th').nth(1)).toHaveText('Užsienyje');
  await expect(panel).toContainText(/balsavo 32\s622 iš 52\s395/);
  await expect(panel.locator('tr.current td').first()).toHaveText('34,0 %');
  await expect(panel.locator('thead th').nth(2)).toHaveText('Iš viso');
  await page.reload();
  await expect(panel.locator('h3')).toHaveText('Užsienyje (Pasaulio lietuvių)');
  // The constituency is the Seimas elections' own, and councils have no votes abroad.
  await page.goto('/suvestine?rinkimai=2024-prezidento&savivaldybe=uzsienyje');
  await expect(panel.locator('h3')).toHaveText('Užsienyje');
  await page.goto(`/suvestine?rinkimai=${COUNCILS}&savivaldybe=uzsienyje`);
  await expect(panel.locator('h3')).toHaveText('Visa Lietuva');
  await expect(map(page).locator('.map-drawing > path[data-at]')).toHaveCount(60);
  await expect(map(page).locator('.map-caption')).toHaveCount(0);
});

test('a list picked below the map leaves its municipality, also after a reload', async ({ page }) => {
  await page.goto('/suvestine?rinkimai=2024-seimo&savivaldybe=uzsienyje');
  await expect(municipality(page)).toHaveValue('uzsienyje');
  await page.locator('#listOrder').getByRole('combobox', { name: 'Sąrašas' }).selectOption('ts-lkd');
  await expect(page).toHaveURL(/savivaldybe=uzsienyje&sarasas=ts-lkd$/);
  await expect(municipality(page)).toHaveValue('uzsienyje');
  await page.reload();
  await expect(municipality(page)).toHaveValue('uzsienyje');
});

test('the map and the lists show the same party, whichever is asked', async ({ page }) => {
  const order = page.locator('#listOrder');
  const lists = order.getByRole('combobox', { name: 'Sąrašas' });
  const pressed = map(page).locator('.map-picks > [aria-pressed="true"]');
  await page.goto('/suvestine?rinkimai=2024-seimo');
  await expect(lists).toHaveValue('lsdp');
  await lists.selectOption('ts-lkd');
  await expect(pressed).toContainText('TS-LKD');
  await expect(text(page)).toContainText('TS-LKD: 18,4 % balsų.');
  await map(page).locator('.map-picks > button').first().click();
  await expect(lists).toHaveValue('lsdp');
  await expect(page).toHaveURL(/rinkimai=2024-seimo&zemelapis=lsdp$/);
  // A list with a map and no seat says so, and the others stay on offer.
  await map(page).locator('.map-picks > button', { hasText: 'NA' }).first().click();
  await expect(lists).toHaveValue('nemuno-ausra');
  await expect(order).toContainText('NA: pagal šį sąrašą niekas neišrinktas.');
  await lists.selectOption('lsdp');
  await expect(order.locator('.slope')).toBeVisible();
  await expect(pressed).toContainText('LSDP');
});

const orderList = page => page.locator('#listOrder').getByRole('combobox', { name: 'Sąrašas' });
const holdVotes = (page) => {
  let release;
  const held = new Promise(resolve => { release = resolve; });
  return page.route('**/_astro/municipality-votes*', async (route) => { await held; await route.continue(); }).then(() => release);
};

test('a local list without a map leaves the map as it was', async ({ page }) => {
  await page.goto(`/suvestine?rinkimai=${COUNCILS}&savivaldybe=kauno-miesto-savivaldybe`);
  const pressed = map(page).locator('.map-picks > [aria-pressed="true"]');
  await orderList(page).selectOption('ts-lkd');
  await expect(pressed).toContainText('TS-LKD');
  await orderList(page).selectOption('vieningas-kaunas');
  await expect(orderList(page)).toHaveValue('vieningas-kaunas');
  await expect(pressed).toContainText('TS-LKD');
  await expect(page).toHaveURL(/zemelapis=ts-lkd&savivaldybe=kauno-miesto-savivaldybe&sarasas=vieningas-kaunas$/);
  await page.reload();
  await expect(pressed).toContainText('TS-LKD');
  await expect(orderList(page)).toHaveValue('vieningas-kaunas');
  // One with a map takes it over again.
  await orderList(page).selectOption('lsdp');
  await expect(pressed).toContainText('LSDP');
  await expect(page).not.toHaveURL(/zemelapis/);
});

test('the lists do not wait for the map, and agree with it when it comes', async ({ page }) => {
  const release = await holdVotes(page);
  await page.goto('/suvestine?rinkimai=2024-seimo&zemelapis=nemuno-ausra');
  const order = page.locator('#listOrder');
  await expect(order.locator('.slope')).toBeVisible();
  await expect(map(page)).toContainText('kraunama');
  release();
  await expect(order).toContainText('NA: pagal šį sąrašą niekas neišrinktas.');
  await expect(orderList(page)).toHaveValue('nemuno-ausra');
});

test('without the map the lists work, and an open table stays open', async ({ page }) => {
  let asked = 0;
  await page.route('**/_astro/municipality-votes*', (route) => { asked++; return route.abort(); });
  await page.goto('/suvestine?rinkimai=2024-seimo');
  await expect(map(page).locator('.error-state')).toBeVisible();
  const table = page.locator('#listOrder details');
  await orderList(page).selectOption('ts-lkd');
  await expect(page.locator('#listOrder .list-order-text')).toContainText('TS-LKD');
  await table.locator('summary').click();
  const before = asked;
  await orderList(page).dispatchEvent('change');
  await expect(table).toHaveAttribute('open');
  // The map tries again on a choice, as it did; the lists do not ask for it.
  expect(asked - before).toBeLessThanOrEqual(1);
});

test('another election chosen before anything has loaded keeps the party', async ({ page }) => {
  await routeIndex(page, WHOLE, { delays: { order: 1000 } });
  const release = await holdVotes(page);
  await page.goto('/suvestine?rinkimai=2024-seimo&sarasas=ts-lkd');
  await expect(page.locator('#listOrder')).toContainText('kraunama');
  await page.locator('#aggElection').selectOption('2012-seimo');
  await expect(orderList(page)).toHaveValue('ts-lkd');
  release();
  await expect(page).toHaveURL(/rinkimai=2012-seimo&sarasas=ts-lkd$/);
  // One without a seat goes to the map, and out if that has none either.
  await page.goto('/suvestine?rinkimai=2024-seimo&sarasas=xx');
  await page.locator('#aggElection').selectOption('2016-seimo');
  await expect(text(page)).toContainText('balsų.');
  await expect(page).toHaveURL(/rinkimai=2016-seimo$/);
});

// What both parts show is what the address says, so a reload changes nothing.
const sameAfterReload = async (page, party, address) => {
  await expect(orderList(page)).toHaveValue(party);
  await expect(page).toHaveURL(address);
  await page.reload();
  await expect(orderList(page)).toHaveValue(party);
};

test('another election shows what its address says', async ({ page }) => {
  const pressed = map(page).locator('.map-picks > [aria-pressed="true"]');
  const elect = id => page.locator('#aggElection').selectOption(id);
  // A list won here and one that has only a map there: the last one goes on.
  await page.goto(`/suvestine?rinkimai=${COUNCILS}&savivaldybe=kauno-miesto-savivaldybe&zemelapis=ts-lkd&sarasas=vieningas-kaunas`);
  await expect(orderList(page)).toHaveValue('vieningas-kaunas');
  await elect('2024-seimo');
  await expect(pressed).toContainText('TS-LKD');
  await sameAfterReload(page, 'ts-lkd', /rinkimai=2024-seimo&zemelapis=ts-lkd$/);
  // A map's party has no map before 2016.
  await elect('2012-seimo');
  await sameAfterReload(page, 'lsdp', /rinkimai=2012-seimo$/);
});

test('a party without a map goes out of the address when the votes come late', async ({ page }) => {
  const release = await holdVotes(page);
  await page.goto('/suvestine?rinkimai=2024-seimo&zemelapis=xx');
  await expect(orderList(page)).toHaveValue('lsdp');
  await page.locator('#aggElection').selectOption(COUNCILS);
  // Picked before it is known which lists have maps.
  await page.locator('#listOrder').getByRole('combobox', { name: 'Savivaldybė' }).selectOption('kauno-miesto-savivaldybe');
  await orderList(page).selectOption('ts-lkd');
  await orderList(page).selectOption('vieningas-kaunas');
  release();
  await expect(map(page).locator('.map-picks > [aria-pressed="true"]')).toContainText('TS-LKD');
  await expect(page).toHaveURL(/zemelapis=ts-lkd&savivaldybe=kauno-miesto-savivaldybe&sarasas=vieningas-kaunas$/);
});

test('borders are gaps, and the pointed municipality is outlined whole', async ({ page }) => {
  await page.goto('/suvestine?rinkimai=2024-seimo');
  const shapes = map(page).locator('.map-drawing > path[data-at]');
  await expect(shapes).toHaveCount(61);
  const colours = await shapes.evaluateAll(all => all.map(el => { const { fill, stroke } = getComputedStyle(el); return { fill, stroke, alone: el.classList.contains('map-alone') }; }));
  const ground = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  expect(new Set(colours.slice(0, 60).filter(c => !c.alone).map(c => c.stroke))).toEqual(new Set([ground]));
  // Neringa is too thin for a gap around it.
  expect(colours.filter(c => c.alone).map(c => c.fill === c.stroke)).toEqual([true]);
  // The line lies over every shape, so a neighbour cannot cover half of it.
  await shapes.first().hover();
  await expect(map(page).locator('.map-drawing > .map-pointed')).toHaveAttribute('d', await shapes.first().getAttribute('d'));
  expect(await map(page).locator('.map-drawing').evaluate(el => [...el.children].findLastIndex(c => c.dataset.at) < [...el.children].findIndex(c => c.matches('.map-pointed')))).toBe(true);
  // It takes the gap's place: no thicker for the eye, and just enough to hide it.
  const [line, chosen, gap] = await map(page).locator('.map-drawing').evaluate(el => ['.map-pointed', '.map-chosen', 'path[data-at]:not(.map-alone)'].map(which => { const { strokeWidth, vectorEffect } = getComputedStyle(el.querySelector(`:scope > ${which}`)); return { width: parseFloat(strokeWidth), vectorEffect }; }));
  expect(chosen).toEqual(line);
  expect(line.vectorEffect).toBe(gap.vectorEffect);
  expect(line.width).toBeGreaterThan(gap.width);
  expect(line.width).toBeLessThan(gap.width * 1.2);
  await map(page).locator('.map-text').hover();
  await expect(map(page).locator('.map-drawing > .map-pointed')).not.toHaveAttribute('d');
});

test('a new list says why it has no change', async ({ page }) => {
  await page.goto('/suvestine?rinkimai=2024-seimo&zemelapis=nemuno-ausra&rodyti=pokytis');
  await expect(text(page)).toContainText('NA: 15,3 % balsų');
  await expect(mode(page, 'Pokytis')).toBeDisabled();
  await expect(map(page).locator('.map-reason')).toHaveText('Naujas sąrašas, palyginti nėra su kuo.');
  await municipality(page).selectOption('kauno-miesto-savivaldybe');
  await expect(map(page).locator('.map-panel tr.current td').last()).toHaveText('naujas sąrašas');
  // Nothing before 2016 to compare with, and no switch.
  await page.goto('/suvestine?rinkimai=2016-seimo');
  await expect(text(page)).toContainText('balsų.');
  await expect(mode(page, 'Pokytis')).toBeHidden();
});

test('the municipality works by keyboard and by the map', async ({ page }) => {
  await page.goto('/suvestine?rinkimai=2024-seimo');
  await municipality(page).focus();
  await page.keyboard.type('Alytaus m');
  await expect(map(page).locator('.map-panel h3')).toHaveText('Alytaus miesto savivaldybė');
  await map(page).locator('.map-drawing > path[data-at="0"]').click();
  await expect(map(page).locator('.map-panel h3')).toHaveText('Akmenės rajono savivaldybė');
  await expect(municipality(page)).toHaveValue('akmenes-rajono-savivaldybe');
  await municipality(page).selectOption('');
  await expect(map(page).locator('.map-panel h3')).toHaveText('Visa Lietuva');
  await expect(page).toHaveURL(/rinkimai=2024-seimo$/);
});

test('the select and the map stay in place when a municipality is picked', async ({ page }) => {
  await page.goto('/suvestine?rinkimai=2024-seimo');
  await expect(text(page)).toContainText('LSDP: 19,7 % balsų.');
  const place = () => map(page).evaluate(el => {
    const top = el.getBoundingClientRect().top;
    return ['.map-municipality select', '.map-drawing', '.map-legend'].map(which => { const { x, y, width } = el.querySelector(which).getBoundingClientRect(); return [x, y - top, width].map(Math.round); });
  });
  const before = await place();
  const panel = map(page).locator('.map-panel');
  await expect(panel.locator('tbody tr')).toHaveCount(15);
  await expect(panel.locator('thead th')).toHaveText(['Sąrašas', 'Lietuvoje', 'Pokytis nuo 2020 m.']);
  await expect(panel.locator('tr.current')).toContainText(/^LSDP19,7\s%\+10,1/);
  await municipality(page).selectOption('alytaus-rajono-savivaldybe');
  await expect(panel.locator('h3')).toHaveText('Alytaus rajono savivaldybė');
  await expect(panel).toBeVisible();
  expect(await place()).toEqual(before);
  await municipality(page).selectOption('');
  await expect(panel.locator('h3')).toHaveText('Visa Lietuva');
  expect(await place()).toEqual(before);
});

test('the panel stands beside the map where the section is wide enough', async ({ page }) => {
  await page.goto('/suvestine?rinkimai=2024-seimo&savivaldybe=vilniaus-miesto-savivaldybe');
  await expect(map(page).locator('.map-panel')).toBeVisible();
  const { width, beside } = await map(page).evaluate(el => ({
    width: el.clientWidth,
    beside: el.querySelector('.map-side').getBoundingClientRect().left >= el.querySelector('.map-figure').getBoundingClientRect().right,
  }));
  expect(beside).toBe(width >= 640);
  await noOverflow(page);
});

test('a president has rounds, and a candidate a link', async ({ page }) => {
  await page.goto('/suvestine?rinkimai=2024-prezidento');
  await expect(text(page)).toContainText('Gitanas NAUSĖDA: 44,3 % balsų.');
  await expect(text(page).locator('a')).toHaveAttribute('href', '/asmuo/gitanas-nauseda-test-d');
  await map(page).locator('.map-picks > button').nth(2).click();
  await expect(page).toHaveURL(/zemelapis=ignas-vegele$/);
  await mode(page, 'II turas').click();
  // He was not in it, so the winner is shown.
  await expect(text(page)).toContainText('Gitanas NAUSĖDA: 75,3 % balsų.');
  await expect(mode(page, 'II turas')).toBeFocused();
  await expect(map(page).locator('.map-legend')).toContainText('nuo 80 %');
  await expect(page).toHaveURL(/turas=2$/);
  // The map says all there is; the text about preference votes would not fit.
  await expect(page.getByRole('heading', { name: 'Balsai', exact: true })).toHaveCount(0);
});

test('a council page has one municipality', async ({ page }) => {
  await page.goto(`/suvestine?rinkimai=${COUNCILS}`);
  await expect(map(page).locator('.map-legend')).toBeVisible();
  await expect(mode(page, 'Pokytis')).toBeHidden();
  await expect(map(page).locator('.map-panel h3')).toHaveText('Visa Lietuva');
  const lists = page.locator('#listOrder').getByRole('combobox', { name: 'Savivaldybė' });
  await expect(lists).toHaveValue('vilniaus-miesto-savivaldybe');
  await municipality(page).selectOption('kauno-miesto-savivaldybe');
  await expect(lists).toHaveValue('kauno-miesto-savivaldybe');
  await expect(map(page).locator('.map-panel thead th')).toHaveText(['Sąrašas', 'Savivaldybėje']);
  await lists.selectOption('vilniaus-miesto-savivaldybe');
  await expect(map(page).locator('.map-panel h3')).toHaveText('Vilniaus miesto savivaldybė');
  // The sidebar's municipality is the same choice.
  if (await page.locator('#filterToggle').isVisible()) await page.locator('#filterToggle').click();
  await page.locator('#fMunicipality').selectOption({ label: 'Kauno miesto savivaldybė' });
  await expect(map(page).locator('.map-panel h3')).toHaveText('Kauno miesto savivaldybė');
  await expect(lists).toHaveValue('kauno-miesto-savivaldybe');
  await expect(map(page)).toContainText('Iš šoninių filtrų šiai daliai taikoma tik savivaldybė.');
  // A link to a list of #231 leaves the whole country in the panel.
  await page.goto(`/suvestine?rinkimai=${COUNCILS}&savivaldybe=kauno-miesto-savivaldybe&sarasas=lsdp`);
  await expect(text(page)).toBeVisible();
  await expect(map(page).locator('.map-panel h3')).toHaveText('Visa Lietuva');
  await expect(page.locator('#listOrder')).toBeInViewport();
});

test('a list that did not stand somewhere is hatched and named so', async ({ page }) => {
  await page.goto(`/suvestine?rinkimai=${COUNCILS}&zemelapis=llra-kss&savivaldybe=kauno-miesto-savivaldybe`);
  await expect(map(page).locator('.map-legend')).toContainText('sąrašo nebuvo');
  await expect(map(page).locator('.map-line')).toHaveText('Kauno miesto savivaldybė: sąrašo nebuvo');
  await expect(text(page)).toContainText('2 iš 11 savivaldybių');
  await expect(map(page).locator('.map-drawing > path.none')).toHaveCount(49);
});

test('a link and a reload open the same map; another election keeps the list', async ({ page }) => {
  await page.goto('/suvestine?rinkimai=2024-seimo&zemelapis=ts-lkd&rodyti=pokytis');
  await expect(text(page)).toContainText('TS-LKD: dalis sumažėjo');
  await page.reload();
  await expect(text(page)).toContainText('TS-LKD: dalis sumažėjo');
  await page.locator('#aggElection').selectOption('2016-seimo');
  await expect(page).toHaveURL(/rinkimai=2016-seimo&zemelapis=ts-lkd$/);
  await expect(text(page)).toContainText('TS-LKD: 22,6 % balsų.');
  await page.locator('#aggElection').selectOption('2024-prezidento');
  await expect(page).toHaveURL(/rinkimai=2024-prezidento$/);
});

test('a municipality picked for another election does not open the panel', async ({ page }) => {
  const lists = page.locator('#listOrder').getByRole('combobox', { name: 'Savivaldybė' });
  await page.goto('/suvestine?rinkimai=2024-seimo');
  await municipality(page).selectOption('kauno-miesto-savivaldybe');
  await expect(map(page).locator('.map-panel')).toBeVisible();
  await page.locator('#aggElection').selectOption(COUNCILS);
  await expect(map(page).locator('.map-panel h3')).toHaveText('Visa Lietuva');
  await lists.selectOption('kauno-miesto-savivaldybe');
  await expect(page).toHaveURL(/savivaldybe=kauno-miesto-savivaldybe/);
  await expect(map(page).locator('.map-panel h3')).toHaveText('Visa Lietuva');
  // Nor does a municipality nobody knows.
  await page.goto(`/suvestine?rinkimai=${COUNCILS}&savivaldybe=xx`);
  await expect(text(page)).toContainText('balsų.');
  await lists.selectOption('kauno-miesto-savivaldybe');
  await expect(page).toHaveURL(/savivaldybe=kauno-miesto-savivaldybe/);
  await expect(map(page).locator('.map-panel h3')).toHaveText('Visa Lietuva');
});

test('the chosen small map is in view, and the row stays where it was scrolled', async ({ page }) => {
  await page.goto('/suvestine?rinkimai=2024-seimo&zemelapis=laisve-ir-teisingumas');
  const row = map(page).locator('.map-picks');
  await expect(row.locator('[aria-pressed="true"]')).toBeInViewport({ ratio: 0.9 });
  // The page itself still opens at the top of the summary.
  await expect(page.locator('#aggElection')).toBeInViewport();
  await row.evaluate(el => { el.scrollLeft = 40; });
  await mode(page, 'Rezultatas').click();
  expect(await row.evaluate(el => el.scrollLeft)).toBe(40);
});

test('leaving and coming back while the map loads still shows it', async ({ page }) => {
  await page.route('**/_astro/municipality-votes*', async route => {
    await new Promise(resolve => setTimeout(resolve, 1500));
    await route.continue();
  });
  await page.goto('/suvestine?rinkimai=2024-seimo');
  await expect(map(page)).toContainText('kraunama');
  await page.evaluate(() => { history.pushState(null, '', '/iskelejai'); dispatchEvent(new PopStateEvent('popstate')); });
  await expect(map(page)).toHaveCount(0);
  await page.goBack();
  await expect(text(page)).toContainText('LSDP: 19,7 % balsų.');
});

test('a failed load offers another try and leaves the page', async ({ page }) => {
  await page.route('**/_astro/municipality-votes*', route => route.abort());
  await page.goto('/suvestine?rinkimai=2024-seimo');
  await expect(map(page).locator('.error-state')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Iškėlusios partijos ir komitetai' })).toBeVisible();
  await page.unroute('**/_astro/municipality-votes*');
  await map(page).getByRole('button', { name: 'Įkelti dar kartą' }).click();
  await expect(text(page)).toContainText('LSDP: 19,7 % balsų.');
});

for (const colorScheme of ['light', 'dark']) {
  test(`the steps are told apart in the ${colorScheme} theme`, async ({ page }) => {
    await page.emulateMedia({ colorScheme });
    await page.goto('/suvestine?rinkimai=2024-seimo&rodyti=pokytis');
    await expect(map(page).locator('.map-legend rect')).toHaveCount(7);
    const fills = await map(page).locator('.map-legend rect').evaluateAll(all => all.map(el => getComputedStyle(el).fill));
    expect(new Set(fills).size).toBe(7);
    await noOverflow(page);
  });
}
