import { test, expect } from '@playwright/test';
import { installFixtures, routeIndex, index } from './fixtures.js';

// Votes over the years (issue #233). The rules are held by
// tests/test_dashboard_votes.py; this is what a reader sees of them.
const election = year => ({ id: `${year}-seimo`, kind: 'seimo', date: `${year}-10-10`, name: `${year} m. Seimo rinkimai`, shortName: `${year} Seimas` });
const elections = [
  ...[2008, 2012, 2016, 2020, 2024].map(election),
  ...[2019, 2024].map(year => ({ id: `${year}-prezidento`, kind: 'prezidento', date: `${year}-05-12`, name: `${year} m. prezidento rinkimai`, shortName: `${year} Prezidentas` })),
  { id: '2024-ep', kind: 'ep', date: '2024-06-09', name: '2024 m. Europos Parlamento rinkimai', shortName: '2024 EP' },
  { id: '2019-ep', kind: 'ep', date: '2019-05-26', name: '2019 m. Europos Parlamento rinkimai', shortName: '2019 EP' },
].sort((a, b) => a.date.localeCompare(b.date));
const parties = {
  ...index.parties,
  senoji: { n: 'Senoji partija' }, nauja: { n: 'Nauja partija', pr: ['senoji'] }, kita: { n: 'Kita partija' },
};

// `runs` are [election, party, votes, the list's voters]: ten times the votes
// where nothing else is said, or a president's share.
const person = (key, name, runs) => ({
  pid: `test-${key}`, n: name, b: '1970-01-01', k: `${name.toUpperCase()}|1970-01-01`,
  e: runs.map(([id, p, v, of]) => ({ id, c: `test-${key}`, p, v, of, w: false, m: [null, null, null, null] })),
});
const VAIDA = person('vaida', 'Vaida BALSUOTOJA', [
  ['2008-seimo', 'senoji', 4000], ['2012-seimo', 'nauja', 9000], ['2019-ep', 'nauja', 300], ['2020-seimo', 'kita', 1000], ['2024-seimo', 'kita', 3000], ['2024-ep', 'kita', 200, 400],
]);
const people = [
  VAIDA,
  person('vienas', 'Vienas REZULTATAS', [['2020-seimo', 'kita', 50], ['2024-ep', 'kita', 60]]),
  person('prezidente', 'Prana PREZIDENTĖ', [['2019-prezidento', 'kita', 400, 31.2], ['2024-prezidento', 'kita', 600, 44.3]]),
  person('ilga', 'Radvilė Aleksandra MORKŪNAITĖ-MIKULĖNIENĖ-ASADAUSKAITĖ', [['2020-seimo', 'kita', 90], ['2024-seimo', 'kita', 70]]),
  person('antras', 'Antanas ANTRASIS', [['2020-seimo', 'kita', 2000], ['2024-seimo', 'kita', 2500]]),
  person('trecia', 'Teresė TREČIOJI', [['2024-seimo', 'senoji', 2600]]),
  person('petras', 'Petras EUROPIETIS', [['2019-ep', 'kita', 10]]),
  person('ketvirta', 'Karolina KETVIRTOJI', [['2024-seimo', 'senoji', 100]]),
];

async function install(page) {
  await installFixtures(page);
  await routeIndex(page, { ...index, elections, parties, people });
  await page.route('**/data/**/*.json', route => {
    const [, id, file] = new URL(route.request().url()).pathname.match(/data\/([^/]+)\/(.+)\.json$/);
    const e = people.flatMap(p => p.e).find(e => e.id === id && file === `${e.c}-${id}`);
    return route.fulfill({ json: { normalized: {}, kandidatavimas: id.endsWith('prezidento')
      ? { vienmandatesBalsai: { isViso: e.v, procentai: e.of } }
      : { pirmumoBalsai: e.v, sarasoBalsai: e.of || 10 * e.v } } });
  });
}

async function noPageOverflow(page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
}

const row = page => page.locator('#person details.votes');

test.beforeEach(({ page }) => install(page));

test('one comparable result gives no row', async ({ page }) => {
  await page.goto('/asmuo/test-vienas');
  await expect(page.locator('#person details.ecard')).toHaveCount(2);
  await expect(row(page)).toHaveCount(0);
});

test('two or more give a closed row with shares, between the header and the tabs', async ({ page }) => {
  await page.goto('/asmuo/test-vaida');
  await expect(row(page)).not.toHaveAttribute('open');
  await expect(row(page).locator('summary')).toHaveText('Balsai2024 Seimas: 3 000 (10,0 % sąrašo rinkėjų) · geriausias 2012 Seimas: 9 000 (10,0 %)');
  // Four results and the empty place of 2016.
  await expect(row(page).locator('.votes-strip rect')).toHaveCount(4);
  await expect(row(page).locator('.chart')).toHaveCount(0);
  expect(await row(page).evaluate(el => [el.previousElementSibling.className, el.nextElementSibling.className])).toEqual(['phead', 'tabs']);
});

test('opened, it holds the chart, a sentence and the table', async ({ page }) => {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('/asmuo/test-vaida');
  await row(page).locator('summary').click();
  await expect(row(page).locator('.votes-change')).toHaveText('Didžiausias pokytis – 2020 m.: −8 000 balsų. Tuomet kandidatavo su kita partija.');
  await expect(row(page).locator('.chart > svg > text')).toHaveText(['2008', '2012', '2016', '2020', '2024']);
  // 2016 was skipped, and the rename of 2012 is not another party.
  await expect(row(page).locator('.chart line.skipped')).toHaveCount(1);
  await expect(row(page).locator('.chart circle')).toHaveCount(4);
  await expect(row(page).locator('.chart circle.moved')).toHaveCount(1);
  await expect(row(page).locator('.votes-legend > span')).toHaveCount(2);
  await expect(row(page)).toContainText('Rinkėjas gali pažymėti iki 5 sąrašo kandidatų');
  const rows = row(page).locator('table.votes-table tbody tr');
  await expect(rows.locator('th')).toHaveText(['2024 Seimas', '2020 Seimas', '2016 Seimas', '2012 Seimas', '2008 Seimas']);
  await expect(rows.nth(1).locator('td')).toHaveText(['1 000', '10,0 %', 'Kita partija']);
  await expect(rows.nth(2).locator('td').first()).toHaveText('nekandidatavo');

  const button = name => row(page).getByRole('button', { name, exact: true });
  await button('Sąrašo rinkėjų dalis').click();
  await expect(button('Sąrašo rinkėjų dalis')).toHaveAttribute('aria-pressed', 'true');
  await expect(row(page).locator('.chart-axis span').last()).toHaveText(/%$/);
  // Another line keeps the measure.
  await button('Europos Parlamentas').click();
  await expect(row(page).locator('.chart > svg > text')).toHaveText(['2019', '2024']);
  await expect(button('Sąrašo rinkėjų dalis')).toHaveAttribute('aria-pressed', 'true');
  // The shares are drawn, not the votes: 300 of 3 000 stand below 200 of 400.
  const heights = () => row(page).locator('.chart circle').evaluateAll(points => points.map(point => Number(point.getAttribute('cy'))));
  const [before, after] = await heights();
  expect(after).toBeLessThan(before);
  await expect(row(page).locator('.chart-axis span').last()).toHaveText('60 %');
  await button('Balsai').click();
  const [votesBefore, votesAfter] = await heights();
  expect(votesAfter).toBeGreaterThan(votesBefore);
  await expect(row(page).locator('.votes-change')).toHaveText('Pokytis – 2024 m.: −100 balsų. Tuomet kandidatavo su kita partija.');
  expect(errors).toEqual([]);
});

test('a president has the share of the valid ballots', async ({ page }) => {
  await page.goto('/asmuo/test-prezidente');
  await expect(row(page).locator('summary')).toContainText('2024 Prezidentas: 600 (44,3 % galiojančių balsų)');
  await row(page).locator('summary').click();
  await expect(row(page).getByRole('button', { name: 'Galiojančių balsų dalis' })).toBeVisible();
  await expect(row(page).locator('table.votes-table')).toBeVisible();
  await expect(row(page)).not.toContainText('iki 5 sąrašo kandidatų');
});

test('a record that failed to load leaves no claim about the best result', async ({ page }) => {
  await page.route('**/data/2012-seimo/**', route => route.abort());
  await page.goto('/asmuo/test-vaida');
  await expect(row(page).locator('.votes-text')).toHaveText('2024 Seimas: 3 000 (10,0 % sąrašo rinkėjų) · neįkelta: 2012 Seimas');
  await row(page).locator('summary').click();
  await expect(row(page).locator('table.votes-table')).toContainText('įrašas neįkeltas');
  await expect(row(page).locator('.votes-change')).toHaveCount(0);
});

test('a long surname fits beside its line', async ({ page }) => {
  await page.goto('/palyginti/test-ilga,test-antras');
  await row(page).locator('summary').click();
  await expect(row(page).locator('.votes-name')).toHaveCount(2);
  expect(await row(page).locator('.chart > svg').evaluate(svg => {
    const { right } = svg.getBoundingClientRect();
    return Math.min(...[...svg.querySelectorAll('.votes-name')].map(name => right - name.getBoundingClientRect().right));
  })).toBeGreaterThanOrEqual(0);
  // On a phone it leaves room for the lines: the newest points are in sight.
  await page.setViewportSize({ width: 375, height: 800 });
  await page.reload();
  await row(page).locator('summary').click();
  await expect(row(page).locator('.chart circle')).not.toHaveCount(0);
  expect(await row(page).locator('.chartwrap').evaluate(wrap => {
    const from = wrap.querySelector('.chart-axis').getBoundingClientRect().right;
    const to = wrap.querySelector('.votes-name').getBoundingClientRect().left;
    return to - from;
  })).toBeGreaterThan(60);
  await noPageOverflow(page);
});

test('nothing in it widens a 320 px page', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 740 });
  await page.goto('/asmuo/test-vaida');
  await expect(row(page)).toBeVisible();
  await noPageOverflow(page);
  await row(page).locator('summary').click();
  await expect(row(page).locator('.chart')).toBeVisible();
  await noPageOverflow(page);
  // Too wide for the screen, the chart opens on the newest election.
  expect(await row(page).locator('.chartwrap').evaluate(el => el.scrollWidth - el.clientWidth - el.scrollLeft)).toBeLessThanOrEqual(1);
});

test('a comparison of four draws three, and says so', async ({ page }) => {
  await page.goto('/palyginti/test-vaida,test-antras,test-trecia,test-ketvirta');
  await expect(row(page).locator('summary')).toHaveText('Balsai per rinkimus');
  await row(page).locator('summary').click();
  // The European Parliament has one of them, so there is nothing to choose.
  await expect(row(page).locator('.votes-line')).toHaveText('Seimas');
  await expect(row(page).locator('.votes-name')).toHaveText(['VaidaBALSUOTOJA', 'AntanasANTRASIS', 'TeresėTREČIOJI']);
  await expect(row(page).locator('.votes-note')).toHaveText('Rodomi pirmi 3 iš 4 asmenų, turinčių čia balsų.');
  await expect(row(page).locator('table.votes-table thead th')).toHaveText(['Rinkimai', 'Vaida BALSUOTOJA', 'Antanas ANTRASIS', 'Teresė TREČIOJI']);
  // Close results: the names still stand apart.
  const tops = await row(page).locator('.votes-name').evaluateAll(names => names.map(name => name.getBoundingClientRect()).map(({ top, bottom }) => [top, bottom]).sort((a, b) => a[0] - b[0]));
  for (let i = 1; i < tops.length; i++) expect(tops[i][0]).toBeGreaterThanOrEqual(tops[i - 1][1]);
  await noPageOverflow(page);
});

test('a comparison without a shared line has no row', async ({ page }) => {
  await page.goto('/palyginti/test-petras,test-trecia');
  await expect(page.locator('#person table.cmp')).toBeVisible();
  await expect(row(page)).toHaveCount(0);
});
