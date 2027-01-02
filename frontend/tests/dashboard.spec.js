import { test, expect } from '@playwright/test';
import { installFixtures, routeIndex, splitIndex, people, records, index } from './fixtures.js';

const ANNA = '/asmuo/ona-naujoji-test-anna';
const JONAS = '/asmuo/jonas-bandomasis-test-jonas';

async function ready(page, path = '/') {
  await page.goto(path);
  await expect(page.locator('#results .row')).toHaveCount(3);
}

async function openFilters(page) {
  if (!await page.locator('#filters').isVisible()) await page.locator('#filterToggle').click();
}

async function selectView(page, id) {
  const menu = page.getByRole('button', { name: 'Atidaryti meniu', exact: true });
  if (await menu.isVisible()) await menu.click();
  await page.locator(`#${id}`).click();
}

async function noPageOverflow(page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
  expect(overflow, 'tables should scroll in their own containers, never widen the page').toBe(false);
}

// Each nominator item's tooltip, found through its aria-describedby (issue #200).
async function fullNames(chain) {
  return chain.locator('.pitem .pname').evaluateAll(items => items.map(item =>
    document.getElementById(item.getAttribute('aria-describedby')).querySelector('strong').textContent));
}

function tipOf(page, trigger) {
  return trigger.getAttribute('aria-describedby').then(id => page.locator(`#${id}`));
}

test.beforeEach(async ({ page }) => {
  await installFixtures(page);
});

test('the built Astro page loads its data, navigation and stylesheet', async ({ page }) => {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await ready(page);
  await expect(page.locator('html')).toHaveAttribute('lang', 'lt');
  await expect(page.locator('script[type="module"]:not([src])')).toHaveCount(0);
  await expect(page.locator('#topstats')).toContainText('3 asmenys');
  await expect(page.locator('#count')).toContainText('3');
  await expect(page.locator('.navbar-brand')).toHaveAttribute('href', '/');
  await expect(page.locator('.navbar-brand')).toHaveAccessibleName('Viešpirkiai VRK – kandidatų pradžia');
  await expect(page.locator('.navbar-brand-section')).toHaveText('VRK');
  await openFilters(page);
  await expect(page.locator('#fElection option')).toHaveText(['— visi rinkimai —', '2024 Seimas', '2020 Seimas']);
  for (const control of ['search', 'fElection', 'fParty', 'fMunicipality', 'fConstituency', 'fRole', 'fWon', 'fNationality']) {
    await expect(page.locator(`#${control}`)).toHaveAccessibleName(/\S/);
  }
  for (const asset of await page.locator('img').all()) {
    expect(await asset.evaluate(el => el.complete && el.naturalWidth > 0)).toBe(true);
  }
  expect(await page.locator('#results').evaluate(el => getComputedStyle(el).overflowY)).toBe('auto');
  await noPageOverflow(page);
  expect(errors).toEqual([]);
});

// The git commit the parsers ran at says nothing to a visitor. Every record
// still names one, and so does an index built before 2026-12-28.
test('the info line dates the data, and no commit shows anywhere', async ({ page }) => {
  const parserCommit = '7d20d72-dirty';
  const generatedAt = '2026-01-02T00:00:00Z';
  await page.route('**/data/**/*.json', route => {
    const record = records[new URL(route.request().url()).pathname];
    return route.fulfill({ json: { ...record, provenance: { parsedAt: generatedAt, parserCommit, schemaVersion: 1 } } });
  });
  for (const stats of [{ ...index.stats, generatedAt }, { ...index.stats, generatedAt, parserCommit }]) {
    await routeIndex(page, { ...index, stats });
    await ready(page);
    const line = page.locator('#topstats');
    await expect(line).toHaveText('3 asmenys · 4 kandidatavimai · 1 dalyvavo 2+ rinkimuose · duomenys 2026-01-01');
    await expect(line).toHaveAttribute('title', `korpuso naujausias įrašas 2026-01-01T00:00:00Z; indeksas sugeneruotas ${generatedAt}`);
    // Attributes too, so tooltips count.
    expect(await page.content()).not.toMatch(/7d20d72|dirty/);
    await page.goto(ANNA);
    await expect(page.locator('#person details').first()).toBeAttached();
    for (const card of await page.locator('#person details').all()) await card.evaluate(el => { el.open = true; });
    await expect(page.locator('#person')).toContainText('Bandymų specialistas');
    expect(await page.content()).not.toMatch(/7d20d72|dirty/);
  }
});

test('search finds a former name and facets compose on the same candidacy', async ({ page }) => {
  await ready(page);
  await page.locator('#search').fill('senesne');
  await expect(page.locator('#results .row')).toHaveCount(1);
  await expect(page.locator('#results')).toContainText('Ona NAUJOJI');
  await page.locator('#search').fill('');
  await expect(page.locator('#results .row')).toHaveCount(3);
  await openFilters(page);
  await page.locator('#fMunicipality').selectOption('0');
  await page.locator('#fParty').selectOption('test-party');
  await page.locator('#fWon').selectOption('won');
  await expect(page.locator('#results .row')).toHaveCount(1);
  await page.locator('#fElection').selectOption('2020-seimo');
  await expect(page.locator('#results .row')).toHaveCount(0);
  await page.locator('#fWon').selectOption('lost');
  await expect(page.locator('#results .row')).toHaveCount(1);
});

// Nationality is declared per candidacy, but the filter lists people (issue
// #176): the dropdown counts each person once per group they ever declared,
// so a count is the rows that group returns.
test('the nationality dropdown counts people, the rows its filter returns (#176)', async ({ page }) => {
  const candidacy = (id, c, tb) => ({ id, c, p: 'test-party', tb, m: [null, null, null, null] });
  const served = {
    ...index,
    people: [
      ...people,
      { pid: 'test-ingus', n: 'Ingušas TRISKART', b: null, k: 'INGUŠAS TRISKART|',
        e: [candidacy('2020-seimo', 'test-ingus', 2), candidacy('2024-seimo', 'test-ingus', 2), candidacy('2024-seimo', 'test-ingus-2', 2)] },
      { pid: 'test-dvi', n: 'Sergejus DVIGUBAS', b: null, k: 'SERGEJUS DVIGUBAS|',
        e: [candidacy('2020-seimo', 'test-dvi', 3), candidacy('2024-seimo', 'test-dvi', 4)] },
    ],
    nationalities: [...index.nationalities, { label: 'ingušai' }, { label: 'rusai' }, { label: 'mariai' }],
  };
  await routeIndex(page, served);
  await page.goto('/');
  await expect(page.locator('#results .row')).toHaveCount(5);
  await openFilters(page);
  await expect(page.locator('#fNationality option')).toHaveText([
    '— visos tautybės —', 'Lietuviai (1)', 'Lenkai (1)', 'Ingušai (1)', 'Rusai (1)', 'Mariai (1)',
  ]);
  for (const [value, names] of [['2', ['Ingušas TRISKART']], ['3', ['Sergejus DVIGUBAS']], ['4', ['Sergejus DVIGUBAS']]]) {
    await page.locator('#fNationality').selectOption(value);
    await expect(page.locator('#results .row')).toHaveCount(names.length);
    for (const name of names) await expect(page.locator('#results')).toContainText(name);
  }
});

// The party facet counts people the same way (follow-up to #176): a person
// counts once per option's set -- a lineage, a party with its coalitions --
// however many of its members they ran for, so each count is the rows shown.
test('the party dropdown counts people per party, lineage and coalition set', async ({ page }) => {
  const parties = {
    ...index.parties,
    'syn-solo': { n: 'Vienišių partija', t: 'partija' },
    'syn-old': { n: 'Senoji partija', t: 'partija' },
    'syn-new': { n: 'Naujoji partija', t: 'partija', pr: ['syn-old'] },
    'syn-coal': { n: 'Naujųjų koalicija', t: 'koalicija', nr: ['syn-new'] },
  };
  const person = (pid, n, nominators) => ({
    pid, n, b: null, k: `${n.toUpperCase()}|`,
    e: nominators.map((p, i) => ({ id: i % 2 ? '2024-seimo' : '2020-seimo', c: `${pid}-${i}`, p, m: [null, null, null, null] })),
  });
  const served = {
    ...index,
    parties,
    people: [
      ...people,
      person('test-solo', 'Vienas TRISKART', ['syn-solo', 'syn-solo', 'syn-solo']),
      person('test-line', 'Lina LINIJA', ['syn-old', 'syn-new']),
      person('test-both', 'Jonas ABIEJŲ', ['syn-new', 'syn-coal']),
      person('test-coal', 'Kotryna KOALICIJA', ['syn-coal']),
    ],
  };
  await routeIndex(page, served);
  await page.goto('/');
  await expect(page.locator('#results .row')).toHaveCount(7);
  await openFilters(page);
  const expected = {
    'test-party': 1, // Ona ran for it twice
    'syn-solo': 1,
    '+syn-new': 2, // Lina ran for both members and counts once
    'syn-new': 2,
    'syn-old': 1,
    '&syn-new': 3, // Jonas ran for the party and its coalition and counts once
    'syn-coal': 2,
  };
  for (const [value, count] of Object.entries(expected)) {
    await expect(page.locator(`#fParty option[value="${value}"]`)).toHaveText(new RegExp(`\\(${count}\\)$`));
    await page.locator('#fParty').selectOption(value);
    await expect(page.locator('#results .row')).toHaveCount(count);
  }
});

test('the party dropdown opens with the most people elected, self-nomination last (#212)', async ({ page }) => {
  const parties = {
    ...index.parties,
    'syn-small': { n: 'Mažoji partija', t: 'partija' },
    'syn-big': { n: 'Didžioji partija', t: 'partija' },
    'syn-old': { n: 'Senoji partija', t: 'partija' },
    'syn-new': { n: 'Naujoji partija', t: 'partija', pr: ['syn-old'] },
    'syn-coal': { n: 'Naujųjų koalicija', t: 'koalicija', nr: ['syn-new'] },
    'syn-self': { n: 'Išsikėlė pats', t: 'issikelimas' },
  };
  let n = 0;
  const run = (p, w) => ({ pid: `test-r${++n}`, n: `Asmuo NR${n}`, b: null, k: `ASMUO NR${n}|`,
    e: [{ id: '2024-seimo', c: `test-r${n}`, p, w, m: [null, null, null, null] }] });
  const served = {
    ...index,
    parties,
    people: [
      ...people,
      // Elected: syn-big 3, the syn-new lineage 2 (one through its
      // predecessor), test-party 1 (Ona, 2024), syn-self 4. syn-small fielded
      // the most and elected nobody.
      run('syn-big', true), run('syn-big', true), run('syn-big', true),
      run('syn-new', true), run('syn-old', true),
      ...Array.from({ length: 6 }, () => run('syn-small', false)),
      run('syn-coal', false),
      ...Array.from({ length: 4 }, () => run('syn-self', true)),
    ],
  };
  await routeIndex(page, served);
  await page.goto('/');
  await openFilters(page);
  // The elected-nobody rows by name (Mažoji, Naujųjų, Pavyzdžių), then
  // self-nomination, though it elected the most.
  expect(await page.locator('#fParty option').evaluateAll(os => os.map(o => o.value))).toEqual([
    '', 'syn-big', '+syn-new', 'syn-new', '&syn-new', 'syn-old', 'test-party',
    'syn-small', 'syn-coal', 'other-party', 'syn-self',
  ]);
  // The brackets stay the people who ran (#176).
  await expect(page.locator('#fParty option[value="syn-small"]')).toHaveText('Mažoji partija (6)');
  await expect(page.locator('#fParty option[value="+syn-new"]')).toHaveText('Naujoji partija ir pirmtakai (2)');
  for (const [value, count] of [['+syn-new', 2], ['&syn-new', 2], ['syn-big', 3]]) {
    await page.locator('#fParty').selectOption(value);
    await expect(page.locator('#results .row')).toHaveCount(count);
  }
});

// The municipality filter groups by county (issue #213): one optgroup per
// apskritis in the index's fixed population order, alphabetical inside, the
// "all" option outside the groups, and the option values still the "sv"
// indexes -- so filtering is what it was. sv 0 and 1 stay the base fixture's.
test('the municipality filter groups by county, the most populous first (#213)', async ({ page }) => {
  const extra = [
    ['Vilniaus rajono savivaldybė', 'Vilniaus'], ['Elektrėnų savivaldybė', 'Vilniaus'],
    ['Kauno miesto savivaldybė', 'Kauno'], ['Klaipėdos miesto savivaldybė', 'Klaipėdos'],
    ['Panevėžio miesto savivaldybė', 'Panevėžio'], ['Marijampolės miesto savivaldybė (iki 2000 m.)', 'Marijampolės'],
    ['Alytaus miesto savivaldybė', 'Alytaus'], ['Telšių rajono savivaldybė', 'Telšių'],
    ['Utenos rajono savivaldybė', 'Utenos'], ['Tauragės rajono savivaldybė', 'Tauragės'],
  ];
  const served = {
    ...index,
    people: [
      ...people,
      { pid: 'test-vr', n: 'Vaida RAJONINĖ', b: null, k: 'VAIDA RAJONINĖ|',
        e: [{ id: '2024-seimo', c: 'test-vr', p: 'test-party', sv: 2, m: [null, null, null, null] }] },
    ],
    municipalities: [...index.municipalities, ...extra.map(([name]) => name)],
    municipalityCounties: [...index.municipalityCounties, ...extra.map(([, county]) => county)],
  };
  await routeIndex(page, served);
  await page.goto('/');
  await expect(page.locator('#results .row')).toHaveCount(4);
  await openFilters(page);
  const select = page.locator('#fMunicipality');
  await expect(select.locator('optgroup')).toHaveCount(10);
  expect(await select.locator('optgroup').evaluateAll(groups => groups.map(g => g.label))).toEqual(
    index.counties.map(county => `${county} apskritis`));
  await expect(select.locator('option').first()).toHaveText('— visos savivaldybės —');
  expect(await select.locator('option').first().evaluate(o => o.parentElement.tagName)).toBe('SELECT');
  await expect(select.locator('optgroup[label="Vilniaus apskritis"] option')).toHaveText([
    'Elektrėnų savivaldybė', 'Vilniaus miesto', 'Vilniaus rajono savivaldybė',
  ]);
  await expect(select.locator('optgroup[label="Marijampolės apskritis"] option')).toHaveText(['Marijampolės miesto savivaldybė (iki 2000 m.)']);
  await expect(select.locator('optgroup[label="Šiaulių apskritis"] option')).toHaveText(['Akmenės rajono']);
  await select.selectOption('1');
  await expect(page.locator('#results .row')).toHaveCount(2);
  for (const name of ['Jonas BANDOMASIS', 'Rūta PAVYZDINĖ']) await expect(page.locator('#results')).toContainText(name);
  await select.selectOption('2');
  await expect(page.locator('#results .row')).toHaveCount(1);
  await expect(page.locator('#results')).toContainText('Vaida RAJONINĖ');
  await select.selectOption('0');
  await expect(page.locator('#results .row')).toHaveCount(1);
  await expect(page.locator('#results')).toContainText('Ona NAUJOJI');
  await select.selectOption('');
  await expect(page.locator('#results .row')).toHaveCount(4);
});

// The constituency filter groups by county too (issue #217), in the same
// order, with each name's groups read from VRK's precinct lists. A district
// across a county line is an option under each county, every copy the same
// "ap" value; a name with no county (the district abroad) gets a labelled
// group last. The five big cities each get a group just ahead of their
// county's, decided per map: a map mostly inside the city lists the name
// there, any other map under its counties -- so a name whose maps disagree
// (Pajūrio) is in both. ap 0 and 1 stay the base fixture's
// (Žirmūnų is a Vilnius city district there).
test('the constituency filter groups by city and county, a district under each group its maps place it in (#217)', async ({ page }) => {
  const extra = [
    ['Antakalnio', ['Vilniaus miestas']], ['Fabijoniškių', ['Vilniaus miestas']],
    ['Bandomoji pasienio', ['Panevėžio apskritis', 'Utenos apskritis']],
    ['Centro', ['Kauno miestas']], ['Baltijos', ['Klaipėdos miestas']], ['Aušros', ['Šiaulių miestas']],
    ['Sūduvos', ['Marijampolės apskritis']], ['Dzūkijos', ['Alytaus apskritis']], ['Telšių', ['Telšių apskritis']],
    ['Karšuvos', ['Tauragės apskritis']], ['Pasaulio lietuvių', []],
    // City-majority on its old map, Prienai and Alytus district on its new one.
    ['Bandomoji dvejopa', ['Kauno miestas', 'Kauno apskritis', 'Alytaus apskritis']],
    ['Trakų–Vievio', ['Vilniaus apskritis']], ['Jonavos', ['Kauno apskritis']], ['Kretingos', ['Klaipėdos apskritis']],
    ['Kelmės', ['Šiaulių apskritis']], ['Nevėžio', ['Panevėžio miestas']],
  ];
  const served = {
    ...index,
    people: [
      ...people,
      { pid: 'test-vp', n: 'Vaida PASIENIO', b: null, k: 'VAIDA PASIENIO|',
        e: [{ id: '2024-seimo', c: 'test-vp', p: 'test-party', ap: 4, m: [null, null, null, null] }] },
      { pid: 'test-pd', n: 'Petras DVEJOPAS', b: null, k: 'PETRAS DVEJOPAS|',
        e: [{ id: '2024-seimo', c: 'test-pd', p: 'test-party', ap: 13, m: [null, null, null, null] }] },
    ],
    constituencies: [...index.constituencies, ...extra.map(([name]) => name)],
    constituencyGroups: [...index.constituencyGroups, ...extra.map(([, groups]) => groups)],
  };
  await routeIndex(page, served);
  await page.goto('/');
  await expect(page.locator('#results .row')).toHaveCount(5);
  await openFilters(page);
  const select = page.locator('#fConstituency');
  expect(await select.locator('optgroup').evaluateAll(groups => groups.map(g => g.label))).toEqual([
    'Vilniaus miestas', 'Vilniaus apskritis', 'Kauno miestas', 'Kauno apskritis',
    'Klaipėdos miestas', 'Klaipėdos apskritis', 'Šiaulių miestas', 'Šiaulių apskritis',
    'Panevėžio miestas', 'Panevėžio apskritis',
    'Marijampolės apskritis', 'Alytaus apskritis', 'Telšių apskritis', 'Utenos apskritis', 'Tauragės apskritis',
    'Be apskrities',
  ]);
  await expect(select.locator('option').first()).toHaveText('— visos apygardos —');
  expect(await select.locator('option').first().evaluate(o => o.parentElement.tagName)).toBe('SELECT');
  // A city district sits in the city group and not in its county's; a
  // district outside the city stays in the county group.
  await expect(select.locator('optgroup[label="Vilniaus miestas"] option')).toHaveText(['Antakalnio', 'Fabijoniškių', 'Žirmūnų']);
  await expect(select.locator('optgroup[label="Vilniaus apskritis"] option')).toHaveText(['Trakų–Vievio']);
  await expect(select.locator('optgroup[label="Panevėžio miestas"] option')).toHaveText(['Nevėžio']);
  await expect(select.locator('optgroup[label="Panevėžio apskritis"] option')).toHaveText(['Aukštaitijos', 'Bandomoji pasienio']);
  await expect(select.locator('optgroup[label="Utenos apskritis"] option')).toHaveText(['Bandomoji pasienio']);
  await expect(select.locator('optgroup[label="Be apskrities"] option')).toHaveText(['Pasaulio lietuvių']);
  // A name whose maps disagree is in the city group and the county groups.
  await expect(select.locator('optgroup[label="Kauno miestas"] option')).toHaveText(['Bandomoji dvejopa', 'Centro']);
  await expect(select.locator('optgroup[label="Kauno apskritis"] option')).toHaveText(['Bandomoji dvejopa', 'Jonavos']);
  await expect(select.locator('optgroup[label="Alytaus apskritis"] option')).toHaveText(['Bandomoji dvejopa', 'Dzūkijos']);
  // Every copy of a name listed more than once filters the same row.
  for (const [label, value, name] of [
    ['Panevėžio apskritis', '4', 'Vaida PASIENIO'], ['Utenos apskritis', '4', 'Vaida PASIENIO'],
    ['Kauno miestas', '13', 'Petras DVEJOPAS'], ['Kauno apskritis', '13', 'Petras DVEJOPAS'],
    ['Alytaus apskritis', '13', 'Petras DVEJOPAS'],
  ]) {
    const option = select.locator(`optgroup[label="${label}"] option[value="${value}"]`);
    await option.evaluate(o => { o.selected = true; o.parentElement.closest('select').dispatchEvent(new Event('change', { bubbles: true })); });
    expect(await select.evaluate(s => s.selectedOptions[0].parentElement.label)).toBe(label);
    await expect(page.locator('#results .row')).toHaveCount(1);
    await expect(page.locator('#results')).toContainText(name);
    await select.selectOption('');
    await expect(page.locator('#results .row')).toHaveCount(5);
  }
  // Filtering is otherwise what it was.
  await select.selectOption('1');
  await expect(page.locator('#results .row')).toHaveCount(2);
  for (const name of ['Jonas BANDOMASIS', 'Rūta PAVYZDINĖ']) await expect(page.locator('#results')).toContainText(name);
  await select.selectOption('0');
  await expect(page.locator('#results .row')).toHaveCount(1);
  await expect(page.locator('#results')).toContainText('Ona NAUJOJI');
  await select.selectOption('');
  await expect(page.locator('#results .row')).toHaveCount(5);
});

// A name reused for a different place is one entry per era (issue #219):
// each era its own "ap", listed under its own maps' groups and filtering only
// its own candidacies. Synthetic: "Bandomoji (iki 2016)" a Kaunas city
// district, "Bandomoji (nuo 2020)" a rural one; the second is appended after
// the base fixture's names, as the index appends a later era.
test('two eras of one constituency name are separate options under their own groups, each filtering its own candidates (#219)', async ({ page }) => {
  const served = {
    ...index,
    elections: [
      { id: '2016-seimo', kind: 'seimo', date: '2016-10-09', name: '2016 m. Lietuvos Respublikos Seimo rinkimai', shortName: '2016 Seimas' },
      ...index.elections,
    ],
    people: [
      ...people,
      { pid: 'test-se', n: 'Saulius SENOJO', b: null, k: 'SAULIUS SENOJO|',
        e: [{ id: '2016-seimo', c: 'test-se', p: 'test-party', ap: 2, m: [null, null, null, null] }] },
      { pid: 'test-na', n: 'Nijolė NAUJOJO', b: null, k: 'NIJOLĖ NAUJOJO|',
        e: [{ id: '2020-seimo', c: 'test-na', p: 'test-party', ap: 3, m: [null, null, null, null] }] },
      { pid: 'test-ab', n: 'Algis ABIEJŲ', b: null, k: 'ALGIS ABIEJŲ|',
        e: [
          { id: '2016-seimo', c: 'test-ab', p: 'test-party', ap: 2, m: [null, null, null, null] },
          { id: '2024-seimo', c: 'test-ab2', p: 'test-party', ap: 3, m: [null, null, null, null] },
        ] },
    ],
    constituencies: [...index.constituencies, 'Bandomoji (iki 2016)', 'Bandomoji (nuo 2020)'],
    constituencyCounties: [...index.constituencyCounties, ['Kauno'], ['Kauno', 'Alytaus']],
    constituencyGroups: [...index.constituencyGroups, ['Kauno miestas'], ['Kauno apskritis', 'Alytaus apskritis']],
  };
  await routeIndex(page, served);
  await page.goto('/');
  await expect(page.locator('#results .row')).toHaveCount(6);
  await openFilters(page);
  const select = page.locator('#fConstituency');
  await expect(select.locator('optgroup[label="Kauno miestas"] option')).toHaveText(['Bandomoji (iki 2016)']);
  await expect(select.locator('optgroup[label="Kauno apskritis"] option')).toHaveText(['Bandomoji (nuo 2020)']);
  await expect(select.locator('optgroup[label="Alytaus apskritis"] option')).toHaveText(['Bandomoji (nuo 2020)']);
  for (const [label, value, names, absent] of [
    ['Kauno miestas', '2', ['Saulius SENOJO', 'Algis ABIEJŲ'], 'Nijolė NAUJOJO'],
    ['Kauno apskritis', '3', ['Nijolė NAUJOJO', 'Algis ABIEJŲ'], 'Saulius SENOJO'],
    ['Alytaus apskritis', '3', ['Nijolė NAUJOJO', 'Algis ABIEJŲ'], 'Saulius SENOJO'],
  ]) {
    const option = select.locator(`optgroup[label="${label}"] option[value="${value}"]`);
    await option.evaluate(o => { o.selected = true; o.parentElement.closest('select').dispatchEvent(new Event('change', { bubbles: true })); });
    await expect(page.locator('#results .row')).toHaveCount(names.length);
    for (const name of names) await expect(page.locator('#results')).toContainText(name);
    await expect(page.locator('#results')).not.toContainText(absent);
    await select.selectOption('');
    await expect(page.locator('#results .row')).toHaveCount(6);
  }
  // Scoped to one election, the person who ran in both eras is only in the
  // era that election belongs to.
  await page.locator('#fElection').selectOption('2016-seimo');
  await select.selectOption('3');
  await expect(page.locator('#results .row')).toHaveCount(0);
  await select.selectOption('2');
  await expect(page.locator('#results .row')).toHaveCount(2);
});

test('a nominator chain shows short labels, muted coalition words and full names on hover', async ({ page }) => {
  // Issue #189: synthetic nominators shaped like the registry's three kinds
  // of label -- a party shortName, a coalition's brand, a joint list.
  const parties = {
    ...index.parties,
    'syn-party': { n: 'SP-B', t: 'partija', f: 'Sintetinė partija – Bandymų sąjunga' },
    'syn-brand': { n: '„Kartu mes bandom!“', t: 'koalicija', f: 'Sintetinės partijos ir Kitos partijos koalicija „Kartu mes bandom!“', nr: ['syn-party', 'syn-other'] },
    'syn-joint': { n: 'SP-B + Kita partija', t: 'koalicija', f: 'Sintetinė partija – Bandymų sąjunga, Kita partija', nr: ['syn-party', 'syn-other'] },
    'syn-named': { n: 'Bandymų koalicija', t: 'koalicija' },
  };
  const valdas = {
    pid: 'test-valdas', n: 'Valdas SINTETINIS', b: '1965-06-07', k: 'VALDAS SINTETINIS|1965-06-07',
    e: [
      { id: '2020-seimo', c: 'test-anna', p: 'syn-party', w: true },
      { id: '2020-seimo', c: 'test-anna', p: 'syn-brand', w: true },
      { id: '2024-seimo', c: 'test-anna', p: 'syn-joint', w: false },
      { id: '2024-seimo', c: 'test-anna', p: 'syn-named', w: false },
    ],
  };
  await routeIndex(page, { ...index, parties, people: [...index.people, valdas] });
  await page.goto('/#test-valdas');
  const chain = page.locator('#person .phead .parties');
  await expect(chain).toHaveText('SP-B 2020 → koalicija „Kartu mes bandom!“ 2020 → koalicija SP-B + Kita partija 2024 → Bandymų koalicija 2024');
  // The full names moved from `title` into the custom tooltips (issue #200).
  expect(await fullNames(chain)).toEqual([
    'Sintetinė partija – Bandymų sąjunga',
    'Sintetinės partijos ir Kitos partijos koalicija „Kartu mes bandom!“',
    'Sintetinė partija – Bandymų sąjunga, Kita partija',
    'Bandymų koalicija',
  ]);
  // The type word is quieter than the name beside it.
  const [word, name] = await chain.locator('> span').nth(1).evaluate(span => [
    getComputedStyle(span.querySelector('.ptype')).color, getComputedStyle(span).color,
  ]);
  expect(word).not.toBe(name);

  // A label that opens its own line, card header or option capitalises the
  // type word; inside the chain above it stays lower case.
  await expect(page.locator('#person summary .party').filter({ hasText: 'Kartu mes bandom' }).first()).toHaveText('Koalicija „Kartu mes bandom!“');
  await openFilters(page);
  await expect(page.locator('#fParty option[value="syn-joint"]')).toHaveText(/^Koalicija SP-B \+ Kita partija \(\d+\)$/);

  // The party's "su koalicijomis" row finds its joint lists as well, while
  // its own row still finds only its own candidacy. Valdas ran on all three
  // lists and counts once (#176).
  await expect(page.locator('#fParty option[value="&syn-party"]')).toHaveText('SP-B su koalicijomis (1)');
  await page.locator('#fParty').selectOption('&syn-party');
  await page.locator('#fElection').selectOption('2024-seimo');
  await expect(page.locator('#results .row')).toHaveCount(1);
  await page.locator('#fParty').selectOption('syn-party');
  await expect(page.locator('#results .row')).toHaveCount(0);
});

test('a nominator chain runs in time order, merging only consecutive repeats, with years', async ({ page }) => {
  // Issue #195: a Vėsaitė-shaped person -- one party, a coalition list in
  // 2000, the party again -- listed out of order and with a nominator-less
  // presidential run, which must not split the second party run.
  const elections = [
    { id: '1996-seimo', kind: 'seimo', date: '1996-10-20', name: '1996 Seimas', shortName: '1996 Seimas' },
    { id: '1997-savivaldybiu', kind: 'savivaldybiu', date: '1997-03-23', name: '1997 savivaldybės', shortName: '1997 savivaldybės' },
    { id: '2000-seimo', kind: 'seimo', date: '2000-10-08', name: '2000 Seimas', shortName: '2000 Seimas' },
    { id: '2002-savivaldybiu', kind: 'savivaldybiu', date: '2002-12-22', name: '2002 savivaldybės', shortName: '2002 savivaldybės' },
    { id: '2004-prezidento', kind: 'prezidento', date: '2004-06-13', name: '2004 prezidentas', shortName: '2004 prezidentas' },
    ...index.elections,
  ];
  const parties = {
    ...index.parties,
    'syn-party': { n: 'SP-B', t: 'partija', f: 'Sintetinė partija – Bandymų sąjunga' },
    'syn-brand': { n: '„Kartu mes bandom!“', t: 'koalicija', f: 'Sintetinės partijos ir Kitos partijos koalicija „Kartu mes bandom!“', nr: ['syn-party'] },
  };
  const birute = {
    pid: 'test-birute', n: 'Birutė SINTETINĖ', b: '1955-01-01', k: 'BIRUTĖ SINTETINĖ|1955-01-01',
    e: [
      { id: '2024-seimo', c: 'test-anna', p: 'syn-party', w: true },
      { id: '2000-seimo', c: 'test-anna', p: 'syn-brand', w: true },
      { id: '1996-seimo', c: 'test-anna', p: 'syn-party', w: false },
      { id: '2004-prezidento', c: 'test-anna', w: false },
      { id: '2002-savivaldybiu', c: 'test-anna', p: 'syn-party', w: true },
      { id: '1997-savivaldybiu', c: 'test-anna', p: 'syn-party', w: true },
      { id: '2020-seimo', c: 'test-anna', p: 'syn-party', w: true },
    ],
  };
  await routeIndex(page, { ...index, elections, parties, people: [...index.people, birute] });
  await page.goto('/#test-birute');
  const chain = page.locator('#person .phead .parties');
  await expect(chain).toHaveText('SP-B 1996–1997 → koalicija „Kartu mes bandom!“ 2000 → SP-B 2002–2024');
  expect(await fullNames(chain)).toEqual([
    'Sintetinė partija – Bandymų sąjunga',
    'Sintetinės partijos ir Kitos partijos koalicija „Kartu mes bandom!“',
    'Sintetinė partija – Bandymų sąjunga',
  ]);
  // The years are quieter than the name they follow.
  const [years, name] = await chain.locator('> span').first().evaluate(span => [
    getComputedStyle(span.querySelector('.pyears')).color, getComputedStyle(span).color,
  ]);
  expect(years).not.toBe(name);
});

test('the page fetches its data by absolute URL, so a deep path loads too (#184)', async ({ page }) => {
  const requested = [];
  page.on('request', request => requested.push(new URL(request.url()).pathname));
  await ready(page, JONAS);
  await expect(page.locator('#person h1')).toHaveText('Jonas BANDOMASIS');
  // An id that is not a hash is looked up in the list, so all but the
  // search's and the statistics' files are asked for.
  for (const path of ['/people-version.json', '/people-tables.json', '/people-list.json', '/people/es.json', '/docs/concept-map.json', '/field-labels.json']) {
    expect(requested, path).toContain(path);
  }
  expect(requested.some(path => path.startsWith('/data/'))).toBe(true);
  expect(requested.filter(path => path.startsWith('/asmuo/') && path !== JONAS)).toEqual([]);
  expect(requested.filter(path => path.startsWith('/dashboard'))).toEqual([]);
});

// Issue #184: every view has its own path, and a link to one opens straight
// into it from a fresh tab -- the server answers each with the page.
for (const [path, heading, view] of [
  ['/', 'Kandidatai ir rinkimai', 'overviewBtn'],
  [ANNA, 'Ona NAUJOJI', 'overviewBtn'],
  ['/suvestine', 'Rinkimų suvestinė', 'aggBtn'],
  ['/iskelejai', 'Iškėlėjo suvestinė', 'nominatorBtn'],
  ['/apreptis', 'Ką klausė kiekvienų rinkimų anketa', 'coverageBtn'],
  ['/pokyciai', 'Didžiausi pokyčiai', 'moversBtn'],
  ['/partiju-keitimai', 'Partijų keitimai', 'switchesBtn'],
  ['/palyginti/test-anna,test-jonas', 'Asmenų palyginimas', 'overviewBtn'],
]) {
  test(`${path} opens its view directly`, async ({ page }) => {
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const response = await page.goto(path);
    expect(response.status()).toBe(200);
    await expect(page.locator('#results .row')).toHaveCount(3);
    const title = path === '/' ? page.getByRole('heading', { name: heading, exact: true }) : page.locator('#person h1');
    await expect(title).toHaveText(heading);
    await expect(page.locator(`#${view}`)).toHaveAttribute('aria-current', 'page');
    expect(new URL(page.url()).pathname).toBe(path);
    expect(errors).toEqual([]);
  });
}

test('a comparison link checks its people and the compare bar', async ({ page }) => {
  await ready(page, '/palyginti/test-anna,test-jonas');
  await expect(page.locator('#person table.cmp thead th')).toHaveCount(3);
  await expect(page.getByRole('checkbox', { name: 'Pažymėti palyginimui: Ona NAUJOJI' })).toBeChecked();
  await expect(page.getByRole('checkbox', { name: 'Pažymėti palyginimui: Jonas BANDOMASIS' })).toBeChecked();
  await expect(page.locator('#cmpcount')).toHaveText('pažymėta: 2 asmenys');
});

test('a missing or wrong slug, a bare pid and an old hash all rewrite to the canonical path', async ({ page }) => {
  for (const from of ['/asmuo/test-anna', '/asmuo/kazkas-kitas-test-anna/', '/#test-anna', `/#${encodeURIComponent(people[0].k)}`]) {
    await ready(page, from);
    await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');
    await expect(page).toHaveURL(/\/asmuo\/ona-naujoji-test-anna$/);
    // Rewritten in place: Back leaves the page rather than revisiting the old URL.
    const entries = await page.evaluate(() => history.length);
    await page.goto('about:blank');
    await page.goBack();
    await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');
    expect(await page.evaluate(() => history.length)).toBe(entries + 1);
  }
});

for (const [path, key] of [
  ['/asmuo/nera-tokio-pzzzzzzzzzzzz', 'nera-tokio-pzzzzzzzzzzzz'],
  ['/#nera-tokio', 'nera-tokio'],
  ['/palyginti/test-anna,nera-tokio', 'test-anna,nera-tokio'],
]) {
  test(`${path} names nobody and says so`, async ({ page }) => {
    await ready(page, path);
    const said = page.locator('#person .placeholder');
    await expect(said).toContainText(`Nuoroda „${key}“ nieko neatitinka.`);
    await said.getByRole('link', { name: 'Kandidatų paieška' }).click();
    await expect(page).toHaveURL(/\/$/);
    await expect(page.locator('#person .overview')).toBeVisible();
  });
}

// Eight alternating runs, 2001-2008: a Tomaševski-shaped line (issue #198).
const foldElections = Array.from({ length: 8 }, (_, i) => ({
  id: `${2001 + i}-seimo`, kind: 'seimo', date: `${2001 + i}-10-01`, name: `${2001 + i} Seimas`, shortName: `${2001 + i} Seimas`,
}));
const foldParties = {
  ...index.parties,
  'syn-party': { n: 'SP-B', t: 'partija', f: 'Sintetinė partija – Bandymų sąjunga' },
  'syn-joint': { n: 'SP-B + Kita partija', t: 'koalicija', f: 'Sintetinė partija – Bandymų sąjunga, Kita partija', nr: ['syn-party', 'other-party'] },
};
const foldPerson = {
  pid: 'test-folded', n: 'Valdemar SINTETINIS', b: '1965-06-07', k: 'VALDEMAR SINTETINIS|1965-06-07',
  e: foldElections.map((e, i) => ({ id: e.id, c: 'test-anna', p: i % 2 ? 'syn-joint' : 'syn-party', w: false })),
};

async function foldFixture(page) {
  await routeIndex(page, { ...index, elections: [...foldElections, ...index.elections], parties: foldParties, people: [...index.people, foldPerson] });
  await page.goto('/asmuo/test-folded');
  return page.locator('#person .phead .parties');
}

test('a long nominator line folds its middle and expands in place, for good (#222)', async ({ page }) => {
  const chain = await foldFixture(page);
  const more = chain.getByRole('button', { name: 'Rodyti dar 4' });
  await expect(chain).toHaveText('SP-B 2001 → koalicija SP-B + Kita partija 2002 → … → SP-B 2007 → koalicija SP-B + Kita partija 2008', { useInnerText: true });
  await expect(chain.locator('.pitem')).toHaveCount(4);

  await more.focus();
  await page.keyboard.press('Enter');
  await expect(chain.locator('.pitem:visible')).toHaveCount(8);
  await expect(chain).toHaveText(
    'SP-B 2001 → koalicija SP-B + Kita partija 2002 → SP-B 2003 → koalicija SP-B + Kita partija 2004 → SP-B 2005 → koalicija SP-B + Kita partija 2006 → SP-B 2007 → koalicija SP-B + Kita partija 2008',
    { useInnerText: true },
  );
  // Nothing folds it again, and the keyboard goes on from what came.
  await expect(chain.locator('.pfold-toggle')).toHaveCount(0);
  await expect(chain.locator('.pfold')).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(chain.locator('.pname').nth(2)).toBeFocused();
  await noPageOverflow(page);
});

test('nominator tooltips show on hover with name, members and elections, and replace title', async ({ page }) => {
  const chain = await foldFixture(page);
  const items = chain.locator('.pitem .pname');
  await expect(chain.locator('[title]')).toHaveCount(0);
  const tip = await tipOf(page, items.nth(1));
  await expect(tip).toHaveAttribute('role', 'tooltip');
  await expect(tip).toBeHidden();

  await items.nth(1).hover();
  await expect(tip).toBeVisible();
  await expect(tip).toContainText('Sintetinė partija – Bandymų sąjunga, Kita partija');
  await expect(tip).toContainText('SP-B + Pavyzdžių komitetas');
  await expect(tip).not.toContainText('Koalicija');
  await expect(tip).toContainText('Seimas 2002');
  // Moving to the next item swaps the bubble rather than stacking a second.
  await items.nth(0).hover();
  const first = await tipOf(page, items.nth(0));
  await expect(first).toBeVisible();
  await expect(first).toContainText('Seimas 2001');
  await expect(tip).toBeHidden();
  await page.mouse.move(1, 1);
  await expect(first).toBeHidden();

  // The fold button is a bare ellipsis with no tooltip of its own.
  const more = chain.getByRole('button', { name: 'Rodyti dar 4' });
  await expect(more).toHaveText('…');
  await expect(more).not.toHaveAttribute('aria-describedby', /.+/);
  await more.click();
  await expect(chain.locator('.pitem [title], .pitem[title]')).toHaveCount(0);
});

test('only the name opens a nominator tooltip, not the type word or the years', async ({ page }) => {
  const chain = await foldFixture(page);
  await chain.locator('.pitem .ptype').first().hover();
  await page.waitForTimeout(300);
  await expect(page.locator('.vp-tip.is-visible')).toHaveCount(0);
  await chain.locator('.pitem .pyears').first().hover();
  await page.waitForTimeout(300);
  await expect(page.locator('.vp-tip.is-visible')).toHaveCount(0);
  await chain.locator('.pitem .pname').first().hover();
  await expect(page.locator('.vp-tip.is-visible')).toHaveCount(1);
});

test('nominator tooltips follow the keyboard: Tab shows, Esc closes', async ({ page }) => {
  const chain = await foldFixture(page);
  const items = chain.locator('.pitem .pname');
  await page.locator('#person .phead h1').click();
  await page.keyboard.press('Tab');
  await expect(items.nth(0)).toBeFocused();
  const first = await tipOf(page, items.nth(0));
  await expect(first).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(first).toBeHidden();
  await expect(items.nth(0)).toBeFocused();

  await page.keyboard.press('Tab');
  const second = await tipOf(page, items.nth(1));
  await expect(second).toBeVisible();
  await page.keyboard.press('Tab');
  const more = chain.getByRole('button', { name: 'Rodyti dar 4' });
  await expect(more).toBeFocused();
  await expect(second).toBeHidden();
  await page.keyboard.press('Enter');
  await expect(chain.locator('.pitem')).toHaveCount(8);
  await expect(chain.locator('.pitem:visible')).toHaveCount(8);
});

test('on a 320px touch screen a tap opens one tooltip inside the viewport and a tap outside closes it', async ({ browser }, testInfo) => {
  test.skip(testInfo.project.name !== 'phone', 'its own 320px touch context; once is enough');
  const context = await browser.newContext({ viewport: { width: 320, height: 640 }, hasTouch: true, isMobile: true });
  const page = await context.newPage();
  await installFixtures(page);
  const chain = await foldFixture(page);
  const items = chain.locator('.pitem .pname');
  await expect(chain.locator('.pitem [title], .pitem[title]')).toHaveCount(0);

  const last = items.last();
  await last.tap();
  const lastTip = await tipOf(page, last);
  await expect(lastTip).toBeVisible();
  await expect(lastTip).toHaveClass(/is-open/);
  const box = await lastTip.boundingBox();
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(320);
  expect(box.y).toBeGreaterThanOrEqual(0);
  expect(box.y + box.height).toBeLessThanOrEqual(640);
  await noPageOverflow(page);

  // Only one at a time: tapping another item moves the bubble.
  await items.first().tap();
  const firstTip = await tipOf(page, items.first());
  await expect(firstTip).toBeVisible();
  await expect(lastTip).toBeHidden();
  // Tapping the open item again closes it, and a tap outside closes any.
  await items.first().tap();
  await expect(firstTip).toBeHidden();
  await items.first().tap();
  await expect(firstTip).toBeVisible();
  await page.locator('#person .phead h1').tap();
  await expect(firstTip).toBeHidden();

  // With no room above, the bubble flips below its item: scrolled to sit
  // just under the sticky site header, which a tap would otherwise scroll
  // away from.
  await items.first().evaluate(el => {
    const header = document.querySelector('.site-header, header').getBoundingClientRect().bottom;
    window.scrollBy(0, el.getBoundingClientRect().top - header - 4);
  });
  await items.first().tap();
  await expect(firstTip).toHaveAttribute('data-side', 'below');
  const below = await firstTip.boundingBox();
  const item = await items.first().boundingBox();
  expect(below.y).toBeGreaterThan(item.y);
  expect(below.x + below.width).toBeLessThanOrEqual(320);
  await noPageOverflow(page);
  await context.close();
});

test('Back and Forward move between a person and the statistics', async ({ page }) => {
  await ready(page, ANNA);
  await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');
  await selectView(page, 'aggBtn');
  await expect(page.locator('#person h1')).toHaveText('Rinkimų suvestinė');
  await expect(page).toHaveURL(/:\d+\/suvestine$/);
  await page.goBack();
  await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');
  await expect(page).toHaveURL(/\/asmuo\/ona-naujoji-test-anna$/);
  await page.goForward();
  await expect(page.locator('#person h1')).toHaveText('Rinkimų suvestinė');
  await expect(page.locator('#aggBtn')).toHaveAttribute('aria-current', 'page');
  // A person linked from inside a view is a real link, routed in place.
  await selectView(page, 'moversBtn');
  await expect(page).toHaveURL(/\/pokyciai$/);
  const link = page.locator('#person table.ranking a').first();
  await expect(link).toHaveAttribute('href', /^\/asmuo\/[a-z-]+-test-[a-z]+$/);
  const name = await link.textContent();
  await link.click();
  await expect(page.locator('#person h1')).toHaveText(name.split(' · ')[0]);
  await page.goBack();
  await expect(page.locator('#person h1')).toHaveText('Didžiausi pokyčiai');
});

test('party switches rank the movers and the loyal, link each person and fit 320px (#199)', async ({ page }) => {
  // Synthetic shapes: a mover through six nominators (a self-nomination and
  // a committee among them, and a return), a rename plus an own-party
  // coalition that is no switch, and a single move.
  const years = [2004, 2008, 2012, 2016, 2020, 2024];
  const elections = years.map(y => ({ id: `${y}-syn`, kind: 'seimo', date: `${y}-10-10`, name: `${y} m. Seimo rinkimai`, shortName: `${y} Seimas` }));
  const parties = {
    ...index.parties,
    'syn-a': { n: 'Partija A', t: 'partija' },
    'syn-b': { n: 'Partija B', t: 'partija' },
    'syn-c': { n: 'Partija C', t: 'partija' },
    'syn-kom': { n: 'Komitetas „Mūsų kraštas“', t: 'komitetas' },
    'issikele-pats': { n: 'Išsikėlė pats', t: 'issikelimas' },
    'syn-old': { n: 'Senoji partija', t: 'partija' },
    'syn-new': { n: 'Naujoji partija', t: 'partija', pr: ['syn-old'] },
    'syn-coal': { n: 'Naujųjų koalicija', t: 'koalicija', nr: ['syn-new', 'syn-c'] },
  };
  const person = (pid, n, nominators) => ({
    pid, n, b: '1970-01-01', k: `${n.toUpperCase()}|1970-01-01`,
    e: nominators.map((p, i) => ({ id: `${years[i]}-syn`, c: pid, p, w: false })),
  });
  const synthetic = [
    person('test-kestas', 'Kęstas KEITĖJAS', ['syn-a', 'issikele-pats', 'syn-b', 'syn-kom', 'syn-a', 'syn-c']),
    person('test-lina', 'Lina LINIJA', ['syn-old', 'syn-new', 'syn-coal', 'syn-new']),
    person('test-jurgis', 'Jurgis VIENAS', ['syn-a', 'syn-b']),
  ];
  await routeIndex(page, { ...index, elections: [...elections, ...index.elections], parties, people: [...index.people, ...synthetic] });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('/partiju-keitimai');
  await expect(page.locator('#person h1')).toHaveText('Partijų keitimai');
  await expect(page.locator('#switchesBtn')).toHaveAttribute('aria-current', 'page');

  await expect(page.locator('.switchbar-label')).toHaveText(['nė karto', '1 kartą', '2 kartus', '3 kartus', '4 kartus', '5 kartus', '6 ir daugiau']);
  await expect(page.locator('.switchbar-count')).toHaveText(['4 (66,7 %)', '1 (16,7 %)', '0 (0,0 %)', '0 (0,0 %)', '0 (0,0 %)', '1 (16,7 %)', '0 (0,0 %)']);
  const [movers, loyal] = await page.locator('#person table.ranking').all();
  await expect(movers.locator('tbody td:nth-child(2) > a')).toHaveText(['Kęstas KEITĖJAS · 1970-01-01', 'Jurgis VIENAS · 1970-01-01']);
  await expect(movers.locator('tbody tr').first().locator('td.num')).toHaveText(['5', '4', '6']);
  await expect(loyal.locator('tbody td:nth-child(2) > a')).toHaveText(['Lina LINIJA · 1970-01-01', 'Ona NAUJOJI · 1980-01-02']);
  await expect(loyal.locator('tbody tr').first().locator('td.num')).toHaveText(['4']);
  // The header's nominator line, fold and all.
  const line = movers.locator('tbody tr').first().locator('.parties');
  await expect(line.locator('.pfold-toggle').first()).toHaveText('…');
  await line.locator('.pfold-toggle').first().click();
  await expect(line).toContainText('Komitetas „Mūsų kraštas“ 2016');
  await expect(page.locator('#person')).toContainText('išsikėlimas pačiam');
  await expect(page.locator('#person .aggnote').first()).toHaveText('Iš 6 kandidatų 2 bent kartą keitė partiją – iš viso 6 kartus.');

  // 320px: the tables scroll in their wrappers, the page never widens.
  await page.setViewportSize({ width: 320, height: 740 });
  await noPageOverflow(page);
  await expect(page.locator('#person .switches .tablewrap')).toHaveCount(2);

  await movers.locator('tbody a').first().click();
  await expect(page).toHaveURL(/\/asmuo\/kestas-keitejas-test-kestas$/);
  await expect(page.locator('#person h1')).toHaveText('Kęstas KEITĖJAS');
  await page.goBack();
  await expect(page).toHaveURL(/\/partiju-keitimai$/);
  await expect(page.locator('#person h1')).toHaveText('Partijų keitimai');
  expect(errors).toEqual([]);
});

test('a party-switch ranking holds 55, shows 5 and a "Rodyti dar 50" button (#199)', async ({ page }) => {
  // Sixty movers, each from Partija A to Partija B: the ranking keeps 55.
  const parties = { ...index.parties, 'syn-a': { n: 'Partija A', t: 'partija' }, 'syn-b': { n: 'Partija B', t: 'partija' } };
  const movers = Array.from({ length: 60 }, (_, i) => ({
    pid: `test-mover-${i}`, n: `Keitėjas NR${i}`, b: null, k: `KEITĖJAS NR${i}|`,
    e: [{ id: '2020-seimo', c: `test-mover-${i}`, p: 'syn-a' }, { id: '2024-seimo', c: `test-mover-${i}`, p: 'syn-b' }],
  }));
  await routeIndex(page, { ...index, parties, people: [...index.people, ...movers] });
  await page.goto('/partiju-keitimai');
  await expect(page.locator('.switches h2')).toHaveText(['Kiek kartų keitė', 'Dažniausiai keitę partiją', 'Ištikimiausi savo partijai', 'Kaip skaičiuojama']);
  // What counts, then what does not, each its own paragraph before the list.
  const method = page.locator('.switches .sec').last();
  await expect(method.locator('p.aggnote').nth(0)).toHaveText(/ankstesnę partiją\.$/);
  await expect(method.locator('p.aggnote').nth(1)).toHaveText('Neskaičiuojama:');
  await expect(method.locator('p.aggnote').nth(1).locator('xpath=following-sibling::*[1]')).toHaveJSProperty('tagName', 'UL');
  const ranking = page.locator('#person table.ranking').first();
  await expect(ranking.locator('tbody tr')).toHaveCount(55);
  await expect(ranking.locator('tbody tr:visible')).toHaveCount(5);
  // The loyal list has one row, so it gets no button.
  await expect(page.locator('.switches .showall')).toHaveCount(1);
  const more = page.locator('.switches .showall');
  await expect(more).toHaveText('Rodyti dar 50');
  await expect(more).toHaveAttribute('aria-expanded', 'false');
  await more.click();
  await expect(more).toHaveAttribute('aria-expanded', 'true');
  await expect(more).toHaveText('Rodyti mažiau');
  await expect(ranking.locator('tbody tr:visible')).toHaveCount(55);
  await more.focus();
  await page.keyboard.press('Enter');
  await expect(more).toHaveAttribute('aria-expanded', 'false');
  await expect(more).toHaveText('Rodyti dar 50');
  await expect(ranking.locator('tbody tr:visible')).toHaveCount(5);
  await page.keyboard.press('Enter');
  await expect(more).toHaveAttribute('aria-expanded', 'true');
  await expect(ranking.locator('tbody tr:visible')).toHaveCount(55);
  await noPageOverflow(page);
});

test('a party-switch group under 0.1 % reads "<0,1 %", not "0,0 %" (#199)', async ({ page }) => {
  // 1,500 one-time candidates and one mover: 1 of 1,504 is 0.07 %.
  const parties = { ...index.parties, 'syn-a': { n: 'Partija A', t: 'partija' }, 'syn-b': { n: 'Partija B', t: 'partija' } };
  const many = Array.from({ length: 1500 }, (_, i) => ({
    pid: `test-many-${i}`, n: `Vardas PAVARDĖ${i}`, b: null, k: `VARDAS PAVARDĖ${i}|`,
    e: [{ id: '2024-seimo', c: `test-many-${i}`, p: 'syn-a' }],
  }));
  const mover = {
    pid: 'test-mover', n: 'Jurgis VIENAS', b: null, k: 'JURGIS VIENAS|',
    e: [{ id: '2020-seimo', c: 'test-mover', p: 'syn-a' }, { id: '2024-seimo', c: 'test-mover', p: 'syn-b' }],
  };
  await routeIndex(page, { ...index, parties, people: [...index.people, ...many, mover] });
  await page.goto('/partiju-keitimai');
  await expect(page.locator('.switchbar-count')).toHaveText(['1 503 (99,9 %)', '1 (<0,1 %)', '0 (0,0 %)', '0 (0,0 %)', '0 (0,0 %)', '0 (0,0 %)', '0 (0,0 %)']);
});

test('legacy links canonicalize and Back/Forward restore the selected person', async ({ page }) => {
  await ready(page, `/#${encodeURIComponent(people[0].ak[0])}`);
  await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');
  await expect(page).toHaveURL(/\/asmuo\/ona-naujoji-test-anna$/);
  // Nobody has moved yet, so the keyboard starts at the top of the page.
  await expect(page.locator('#person')).not.toBeFocused();
  await page.locator(`#results a[href="${JONAS}"]`).click();
  await expect(page.locator('#person h1')).toHaveText('Jonas BANDOMASIS');
  await expect(page.locator('#person')).toBeFocused();
  await page.goBack();
  await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');
  await expect(page).toHaveURL(/\/asmuo\/ona-naujoji-test-anna$/);
  await page.goForward();
  await expect(page.locator('#person h1')).toHaveText('Jonas BANDOMASIS');
  await expect(page.locator('#announce')).toContainText('Jonas BANDOMASIS');
  await selectView(page, 'overviewBtn');
  await expect(page.getByRole('heading', { name: 'Kandidatai ir rinkimai', exact: true })).toBeVisible();
  await expect(page.locator('#topstats')).toContainText('3 asmenys');
  await page.locator(`#results a[href="${JONAS}"]`).click();
  await expect(page.locator('#person h1')).toHaveText('Jonas BANDOMASIS');
  await page.locator('.navbar-brand').click();
  await expect(page).toHaveURL(/:\d+\/$/);
  await expect(page.getByRole('heading', { name: 'Kandidatai ir rinkimai', exact: true })).toBeVisible();
  await expect(page.locator('#results .row')).toHaveCount(3);
});

test('keyboard checkboxes compare people and clear the selection', async ({ page }) => {
  await ready(page);
  for (const name of ['Ona NAUJOJI', 'Jonas BANDOMASIS']) {
    const checkbox = page.getByRole('checkbox', { name: `Pažymėti palyginimui: ${name}` });
    await checkbox.focus();
    await checkbox.press('Space');
    await expect(checkbox).toBeChecked();
  }
  await page.locator('#cmpGo').click();
  await expect(page.locator('#person h1')).toHaveText('Asmenų palyginimas');
  await expect(page.locator('#person table.cmp thead th')).toHaveCount(3);
  await expect(page.locator('#person table.cmp')).toContainText('Bandymų universitetas');
  await noPageOverflow(page);
  await page.locator('#cmpClear').click();
  await expect(page.locator('#cmpbar')).toBeHidden();
  await expect(page.locator('#results input:checked')).toHaveCount(0);
});

test('person tabs show actual records, money and election comparison', async ({ page }) => {
  await ready(page, ANNA);
  await expect(page.locator('#person details.ecard')).toHaveCount(2);
  await expect(page.locator('#person details.ecard summary').first()).toContainText('2024 m.');
  await expect(page.locator('#person details.ecard summary').last()).toContainText('2020 m.');
  await page.getByRole('button', { name: 'Palyginimas tarp rinkimų', exact: true }).click();
  const comparison = page.locator('#person table.cmp:visible');
  await expect(comparison).toContainText('Bandymų universitetas');
  await expect(comparison.locator('thead th')).toHaveText(['Laukas', '2024 Seimas', '2020 Seimas']);
  await noPageOverflow(page);
  await page.getByRole('button', { name: 'Turtas ir pajamos', exact: true }).click();
  await expect(page.locator('#person svg:visible')).toHaveCount(1);
  await expect(page.locator('#person table:visible')).toContainText('€');
  await expect(page.locator('#person table:visible thead th')).toHaveText(['Rodiklis', '2024 Seimas', '2020 Seimas']);
  await expect(page.locator('#person table:visible tbody tr').first().locator('td').first()).toHaveText(/20\s000\s€/);
  const chartElections = (await page.locator('#person svg:visible text').allTextContents()).filter(text => text.endsWith('Seimas'));
  expect(chartElections).toEqual(['2020 Seimas', '2024 Seimas']);
  await noPageOverflow(page);
});

test('vote counts leave the card header but stay, formatted, in the card and the comparison (#204)', async ({ page }) => {
  await ready(page, JONAS);
  const card = page.locator('#person details.ecard').first();
  const summary = card.locator('summary');
  await expect(summary).toContainText('2024 m.');
  await expect(summary).not.toContainText(/pirmumo/i);
  await expect(summary).not.toContainText(/apygardoje/i);
  await expect(summary).not.toContainText(/11\s541/);
  await card.evaluate(el => { el.open = true; });
  const block = card.locator('.sec').filter({ has: page.getByRole('heading', { name: 'Kandidatavimas', exact: true }) });
  const valueOf = label => block.locator('dt', { hasText: new RegExp(`^${label}`) }).first().locator('xpath=following-sibling::dd[1]');
  await expect(block.locator('dt', { hasText: /^Pirmumo balsai$/ })).toHaveCount(1);
  await expect(valueOf('Pirmumo balsai')).toHaveText(/^11[\s  ]541$/);
  await expect(valueOf('Balsai \\(I turas').locator('dd').first()).toHaveText(/^6[\s  ]999$/);
  // Only the vote counts: a rating score keeps its digits as the record has them.
  await expect(valueOf('Reitingo balai')).toHaveText('12345');
  await page.getByRole('button', { name: 'Palyginimas tarp rinkimų', exact: true }).click();
  const rows = page.locator('#person table.cmp:visible tbody th');
  await expect(rows.filter({ hasText: /^Pirmumo balsai$/ })).toHaveCount(1);
  await expect(rows.filter({ hasText: /^Balsai apygardoje/ })).toHaveCount(1);
});

test("each election card links to the candidate's own page on vrk.lt", async ({ page }) => {
  await ready(page, ANNA);
  const links = page.locator('#person .ecard .origin a');
  await expect(links).toHaveText(['Anketa VRK svetainėje', 'Anketa VRK svetainėje']);
  for (const [i, election] of ['2024-seimo', '2020-seimo'].entries()) {
    const link = links.nth(i);
    await expect(link).toBeVisible();
    await expect(link).toHaveAttribute('href', records[`/data/${election}/test-anna-${election}.json`].source.candidateSourceUrl);
    await expect(link).toHaveAttribute('target', '_blank');
    await expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    await expect(link).toHaveClass('external-link');
  }
  await noPageOverflow(page);
});

test('the vrk.lt link is named for the page it opens, and only opens vrk.lt', async ({ page }) => {
  const path = '/data/2024-seimo/test-jonas-2024-seimo.json';
  let address;
  await page.route(`**${path}`, route => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify({ ...records[path], source: { candidateSourceUrl: address } }),
  }));
  const link = page.locator('#person .ecard .origin a');
  const site = 'https://www.vrk.lt/statiniai/puslapiai';
  for (const [url, text] of [
    [`${site}/rinkimai/2002/savivaldybes/kandidatai/0/kandidatai_anketa_jsp_ri_id_15_asm_kod_0.htm`, 'Anketa VRK svetainėje'],
    [`${site}/n/rinkimai/seim96/kandvl.htm-0.htm`, 'Kandidato duomenys VRK svetainėje'],
    [`${site}/rinkimai/2002/Prezidentas/kandidatai.htm`, 'Kandidatų sąrašas VRK svetainėje'],
    [`${site}/rinkimai/2004/prezidentas/kandidatai/kandidatai_l_19.htm`, 'Kandidatų sąrašas VRK svetainėje'],
  ]) {
    address = url;
    await ready(page, JONAS);
    await expect(link).toHaveText(text);
    await expect(link).toHaveAttribute('href', url);
  }
  for (const url of [
    undefined, null, '', 'KandidatasAnketa_rkndId-1.html', 'javascript:alert(1)//www.vrk.lt/anketa',
    'ftp://www.vrk.lt/anketa.html', 'https://example.org/www.vrk.lt/anketa.html',
    'https://www.vrk.lt.example.org/anketa.html', 'https://www.vrk.lt@example.org/anketa.html', 'https://netvrk.lt/anketa.html',
  ]) {
    address = url;
    await ready(page, JONAS);
    await expect(page.locator('#person .ecard .sec').first()).toBeVisible();
    await expect(link, String(url)).toHaveCount(0);
  }
});

function campaignSection(page, card) {
  return page.locator('#person details.ecard').filter({ hasText: card })
    .locator('.sec').filter({ has: page.getByRole('heading', { name: 'Politinės kampanijos dalyvio duomenys', exact: true }) });
}

test('a shared campaign says whose it is, sums up, and keeps its lists closed (#210)', async ({ page }) => {
  await ready(page, ANNA);
  const section = campaignSection(page, '2024 m.');
  await expect(section.locator('.campaign-owner')).toHaveText(/^Iškėlėjo kampanija: Bandymų partija, 2024 – bendra 120 kandidatų$/);
  const summary = section.locator('dl.campaign-summary');
  const valueOf = label => summary.locator('dt', { hasText: new RegExp(`^(?:${label})$`) }).locator('xpath=following-sibling::dd[1]');
  await expect(valueOf('Statusas')).toHaveText('Savarankiškas');
  await expect(valueOf('Sprendimo numeris')).toHaveText('PK1-TEST-1');
  await expect(valueOf('Iždininkas')).toHaveText(/Pavyzdinis Iždininkas\s+8 600 00000\s+izdas@example\.org/);
  await expect(valueOf('Auditorius')).toHaveText(/UAB Bandymų auditas\s+Įmonės kodas 123456789/);
  // The sum is the index's campaigns[].d, so the page agrees with the statistics.
  await expect(valueOf('Iš viso')).toHaveText(/^45 gautos aukos, 54[\s  ]322 € · 1 finansavimo ataskaita · 30 sutarčių$/);
  // The record's section is one participant: no one-row wide table.
  await expect(section.locator(':scope > .campaign > .tablewrap')).toHaveCount(0);
  const lists = section.locator('details.campaign-list');
  await expect(lists.locator('summary')).toHaveText(['Aukos (46)', 'Finansavimo ataskaitos (1)', 'Sutartys (30)']);
  for (const list of await lists.all()) await expect(list).not.toHaveAttribute('open', '');
  // Below the tablet breakpoint the summary's labels stack over their values.
  const { height, stacked } = await section.evaluate(el => ({
    height: el.getBoundingClientRect().height,
    stacked: getComputedStyle(el.querySelector('dl')).gridTemplateColumns.split(' ').length === 1,
  }));
  expect(height, 'the collapsed section is a summary, not a donor list').toBeLessThan(stacked ? 800 : 600);
  await noPageOverflow(page);
});

test('opening a campaign list shows its table, and "Rodyti dar N" the rest (#210)', async ({ page }) => {
  await ready(page, ANNA);
  const section = campaignSection(page, '2024 m.');
  const lists = section.locator('details.campaign-list');

  await lists.nth(0).locator('summary').click();
  const donations = lists.nth(0);
  await expect(donations.locator('h3')).toHaveText(['Gautos ir priimtos aukos (45)', 'Nepriimtos aukos (1)']);
  const accepted = donations.locator('.campaign-subsection').first();
  const rows = accepted.locator('table.rec > tbody > tr');
  await expect(rows).toHaveCount(45);
  await expect(rows.filter({ visible: true })).toHaveCount(10);
  const more = accepted.getByRole('button', { name: 'Rodyti dar 35', exact: true });
  await more.click();
  await expect(rows.filter({ visible: true })).toHaveCount(45);
  await expect(accepted.getByRole('button', { name: 'Rodyti mažiau', exact: true })).toHaveAttribute('aria-expanded', 'true');
  await expect(accepted.locator('dl.campaign-totals dd').first()).toHaveText(/^54[\s  ]322 €$/);

  await lists.nth(1).locator('summary').click();
  const report = lists.nth(1).locator('table.rec');
  await expect(report).toBeVisible();
  // A list of document links prints as anchors named by their file.
  await expect(report.getByRole('link', { name: 'ataskaita.pdf', exact: true })).toHaveAttribute('href', 'https://example.org/ataskaitos/ataskaita.pdf');

  await lists.nth(2).locator('summary').click();
  const contracts = lists.nth(2).locator('table.rec > tbody > tr');
  await expect(contracts).toHaveCount(30);
  await expect(contracts.filter({ visible: true })).toHaveCount(10);
  await lists.nth(2).getByRole('button', { name: 'Rodyti dar 20', exact: true }).click();
  await expect(contracts.filter({ visible: true })).toHaveCount(30);
  await noPageOverflow(page);
});

test('an own campaign without contacts prints no empty rows (#210)', async ({ page }) => {
  await ready(page, ANNA);
  const section = campaignSection(page, '2020 m.');
  await expect(section.locator('.campaign-owner')).toHaveText('Kandidato kampanija');
  const summary = section.locator('dl.campaign-summary');
  // The public build drops the phones and e-mails (#142): their blocks go,
  // and so do the empty registration fields and lists.
  await expect(summary.locator('dt')).toHaveText(['Statusas', 'Atstovauja', 'Iš viso']);
  await expect(summary).not.toContainText('—');
  await expect(summary.getByRole('link', { name: 'PAVYZDINĖ ILGO PAVADINIMO POLITINĖ ORGANIZACIJA' })).toHaveAttribute('href', /example\.org\/ataskaitos/);
  await expect(section.locator('details.campaign-list')).toHaveCount(0);
});

test('a one-row record nests as a list, a multi-row section stays a table (#210)', async ({ page }) => {
  await ready(page, JONAS);
  const card = page.locator('#person details.ecard').first();
  await card.evaluate(el => { el.open = true; });
  const anketa = card.locator('.sec').filter({ has: page.getByRole('heading', { name: 'Anketa', exact: true }) });
  const pairOf = label => anketa.locator('dt', { hasText: new RegExp(`^(?:${label})$`) }).locator('xpath=following-sibling::dd[1]');
  // teistumo-detales.irasai is one row holding a list: its fields print as
  // a key-value list, and the plain one-row list inside stays a table.
  await expect(anketa.locator('th', { hasText: 'Nuosprendžio data' })).toHaveCount(0);
  await expect(pairOf('Nuosprendžio data')).toHaveText('2013-03-06');
  await expect(pairOf('Nusikalstamos veikos').locator('table.rec th')).toHaveText(['Sunkumas', /^Kalt/]);
  // Two rows stay a table, nested cells and all.
  const earlier = pairOf('Ankstesnės pareigos|Ankstesnes pareigos');
  await expect(earlier.locator(':scope > .tablewrap > table.rec > tbody > tr')).toHaveCount(2);
});

test('Back, Forward and a reload keep what was chosen in a view', async ({ page }) => {
  await ready(page);
  await selectView(page, 'aggBtn');
  await expect(page.locator('#aggElection')).toHaveValue('2024-seimo');
  await page.locator('#aggElection').selectOption('2020-seimo');
  await selectView(page, 'nominatorBtn');
  const first = await page.locator('#nominatorPick').inputValue();
  const other = first === 'test-party' ? 'other-party' : 'test-party';
  await page.locator('#nominatorPick').selectOption(other);
  await selectView(page, 'moversBtn');
  await page.locator('#mvSeries').selectOption('1');
  await page.locator('#mvDir').selectOption('asc');
  await page.locator('#results .rowmain').first().click();
  await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');

  await page.goBack();
  await expect(page.locator('#mvSeries')).toHaveValue('1');
  await expect(page.locator('#mvDir')).toHaveValue('asc');
  await page.goBack();
  await expect(page.locator('#nominatorPick')).toHaveValue(other);
  await page.goBack();
  await expect(page.locator('#aggElection')).toHaveValue('2020-seimo');
  await expect(page.locator('#person .ecard').first()).toContainText('2020 m.');
  await page.goForward();
  await expect(page.locator('#nominatorPick')).toHaveValue(other);
  await page.reload();
  await expect(page.locator('#nominatorPick')).toHaveValue(other);

  // Opened from the menu it starts afresh; what the sidebar chose stays too.
  await selectView(page, 'aggBtn');
  await expect(page.locator('#aggElection')).toHaveValue('2024-seimo');
  await openFilters(page);
  await page.locator('#fElection').selectOption('2020-seimo');
  await expect(page.locator('#aggElection')).toHaveValue('2020-seimo');
  await page.locator('#fElection').selectOption('');
  await selectView(page, 'coverageBtn');
  await page.goBack();
  await expect(page.locator('#aggElection')).toHaveValue('2020-seimo');
});

test('without votes the statistics say why, in a visitor\'s words', async ({ page }) => {
  const without2024 = index.people.map(p => ({ ...p, e: p.e.map(e => e.id === '2024-seimo' ? { ...e, v: undefined, cv: undefined } : e) }));
  await routeIndex(page, { ...index, people: without2024 });
  await ready(page, '/suvestine');
  const votes = page.locator('#person .sec').filter({ has: page.getByRole('heading', { name: 'Balsai' }) });
  // The map above it has the votes of the lists.
  await expect(votes).toContainText('Kandidatų pirmumo balsų čia dar nėra.');
  // 2020 has them, only not for the one candidate the filter leaves.
  await page.locator('#aggElection').selectOption('2020-seimo');
  await expect(votes).toContainText('Pirmumo balsai žinomi 1 iš 2');
  await openFilters(page);
  await page.locator('#fParty').selectOption('other-party');
  await expect(votes).toContainText('Pagal šiuos filtrus rodomų kandidatų balsų skaičių duomenyse nėra.');
  await expect(page.locator('#person')).not.toContainText(/docs\/|votes_source|korpus/);
});

test('the race votes are named after the office', async ({ page }) => {
  const { titles, pairs } = {
    titles: { prezidento: 'Daugiausiai balsų (paskutinis turas)', seimo: 'Daugiausiai balsų vienmandatėje apygardoje (paskutinis turas)' },
    pairs: index.people.map(p => ({ ...p, e: p.e.map(e => ({ ...e, cv: 100 })) })),
  };
  await routeIndex(page, { ...index, people: pairs });
  await ready(page, '/suvestine');
  const votes = page.locator('#person .sec').filter({ has: page.getByRole('heading', { name: 'Balsai' }) });
  await page.locator('#aggElection').selectOption('2024-seimo');
  await expect(votes).toContainText(titles.seimo);
  const president = index.elections.find(e => e.kind === 'prezidento' && index.people.some(p => p.e.some(x => x.id === e.id)));
  if (president) {
    await page.locator('#aggElection').selectOption(president.id);
    await expect(votes).toContainText(titles.prezidento);
  }
  await expect(votes).not.toContainText('Balsai apygardoje');
});

test('a ranking scrolled sideways keeps the names in sight', async ({ page }) => {
  test.skip(test.info().project.name !== 'phone', 'it fits a wider window');
  await page.setViewportSize({ width: 320, height: 740 });
  await ready(page, '/pokyciai');
  const wrap = page.locator('#person .tablewrap');
  const at = () => wrap.evaluate((w) => {
    const { left } = w.getBoundingClientRect();
    const [head, cell] = [w.querySelector('th:nth-child(2)'), w.querySelector('td:nth-child(2)')].map(c => c.getBoundingClientRect());
    return { head: Math.round(head.left - left), left: Math.round(cell.left - left), fade: parseFloat(w.style.getPropertyValue('--sticky')) - (cell.right - left) };
  });
  const start = await at();
  expect(start.left).toBeGreaterThan(30);
  // The rank goes first, and the fade starts where the name ends all along.
  for (const [scrollLeft, left] of [[20, start.left - 20], [9999, 0]]) {
    await wrap.evaluate((w, x) => { w.scrollLeft = x; }, scrollLeft);
    await expect.poll(async () => (await at()).left).toBe(left);
    await expect.poll(async () => Math.abs((await at()).fade)).toBeLessThanOrEqual(1);
    expect((await at()).head).toBe(left);
  }
  await expect(wrap).not.toHaveAttribute('data-more-right');
  // Opaque: the amounts pass under it.
  expect(await wrap.locator('td:nth-child(2)').first().evaluate(c => getComputedStyle(c).backgroundColor)).toMatch(/^rgb\(/);
  await noPageOverflow(page);
});

test('every summary view remains usable', async ({ page }) => {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await ready(page);
  for (const [button, heading] of [
    ['aggBtn', 'Rinkimų suvestinė'],
    ['nominatorBtn', 'Iškėlėjo suvestinė'],
    ['coverageBtn', 'Ką klausė kiekvienų rinkimų anketa'],
    ['moversBtn', 'Didžiausi pokyčiai'],
    ['switchesBtn', 'Partijų keitimai'],
  ]) {
    await selectView(page, button);
    await expect(page.locator('#person h1')).toHaveText(heading);
    await expect(page.locator('#topstats')).toHaveCount(0);
    await expect(page.locator('#person table:visible').first()).toBeVisible();
    if (button === 'aggBtn') {
      await expect(page.locator('#aggElection option')).toHaveText(['2024 Seimas', '2020 Seimas']);
    } else if (button === 'nominatorBtn') {
      await expect(page.locator('#person table').first().locator('tbody th')).toHaveText(['2024 Seimas', '2020 Seimas']);
    } else if (button === 'coverageBtn') {
      await expect(page.locator('table.covgrid thead th.vert')).toHaveText(['2024 Seimas', '2020 Seimas']);
      await expect(page.locator('table.covgrid tbody tr').first().locator('td')).toHaveText(['100', '50']);
    } else if (button === 'moversBtn') {
      await expect(page.locator('table.ranking tbody tr').first().locator('td').last()).toHaveText(/\+10\s000\s€/);
    }
    for (const select of await page.locator('#person select:visible').all()) {
      await expect(select).toHaveAccessibleName(/\S/);
    }
    await noPageOverflow(page);
  }
  await selectView(page, 'overviewBtn');
  await expect(page.locator('#topstats')).toContainText('3 asmenys');
  expect(errors).toEqual([]);
});

test('CSV download contains only the filtered candidacies', async ({ page }) => {
  await ready(page);
  await openFilters(page);
  await page.locator('#fElection').selectOption('2024-seimo');
  await page.locator('#fParty').selectOption('test-party');
  const downloadPromise = page.waitForEvent('download');
  await page.locator('#csvBtn').click();
  const download = await downloadPromise;
  const stream = await download.createReadStream();
  const chunks = [];
  for await (const chunk of stream) chunks.push(chunk);
  const text = Buffer.concat(chunks).toString('utf8');
  expect(text.charCodeAt(0)).toBe(0xfeff);
  expect(text.trim().split('\r\n')).toHaveLength(2);
  expect(text).toContain('Ona NAUJOJI');
  expect(text).toContain('2024-seimo');
  expect(text).not.toContain('Jonas BANDOMASIS');
});

// Records every photo element that ever enters the person header, so a box
// that appears and is removed again still fails the test.
async function watchPortraits(page) {
  await page.addInitScript(() => {
    window.__portraits = [];
    new MutationObserver(mutations => {
      for (const m of mutations) for (const node of m.addedNodes) {
        if (node.nodeType !== 1) continue;
        for (const img of node.matches('img') ? [node] : node.querySelectorAll('img')) {
          if (img.closest('.phead')) window.__portraits.push(img.getAttribute('src'));
        }
      }
    }).observe(document, { childList: true, subtree: true });
  });
}

// Every image request the page makes: portraits, and the archive sidecars it
// must no longer touch.
function watchImageRequests(page) {
  const seen = [];
  page.on('request', request => {
    const url = new URL(request.url());
    if (/\/(portraits|photos)\//.test(url.pathname)) seen.push(url.pathname + url.search);
  });
  return seen;
}

test('a person with ph loads their versioned web portrait', async ({ page }) => {
  await installFixtures(page, { portraits: { 'test-anna': 200 }, recordPhotos: true });
  await watchPortraits(page);
  const requests = watchImageRequests(page);
  await ready(page, ANNA);
  const img = page.locator('.phead img');
  await expect(img).toBeVisible();
  await expect(img).toHaveAttribute('src', '/portraits/test-anna.webp?v=test1');
  expect(await page.evaluate(() => window.__portraits)).toEqual(['/portraits/test-anna.webp?v=test1']);
  // One request, and none for the records' full-resolution sidecars.
  expect(requests).toEqual(['/portraits/test-anna.webp?v=test1']);
});

test('a person without ph makes no photo request', async ({ page }) => {
  await installFixtures(page, { portraits: { 'test-anna': 200 }, recordPhotos: true });
  await watchPortraits(page);
  const requests = watchImageRequests(page);
  await ready(page, JONAS);
  await expect(page.locator('#person h1')).toHaveText('Jonas BANDOMASIS');
  await expect(page.locator('#person')).toContainText('Bandymų specialistas');
  await page.waitForTimeout(300);
  expect(requests).toEqual([]);
  expect(await page.evaluate(() => window.__portraits)).toEqual([]);
});

test('a missing portrait never shows an empty photo box', async ({ page }) => {
  await installFixtures(page, { portraits: { 'test-anna': 404 }, photoDelay: 400 });
  await watchPortraits(page);
  const requests = watchImageRequests(page);
  await ready(page, ANNA);
  await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');
  const left = await page.locator('.phead > div').boundingBox();
  // Poll while the delayed 404 is still in flight, then after it settles.
  for (let i = 0; i < 10; i++) {
    expect(await page.locator('.phead img').count()).toBe(0);
    await page.waitForTimeout(100);
  }
  await expect.poll(() => requests.length).toBe(1);
  await page.waitForTimeout(200);
  expect(requests).toEqual(['/portraits/test-anna.webp?v=test1']);
  expect(await page.evaluate(() => window.__portraits)).toEqual([]);
  expect((await page.locator('.phead > div').boundingBox()).x).toBe(left.x);
});

test('a late portrait stays off the next person page', async ({ page }) => {
  await installFixtures(page, { portraits: { 'test-anna': 200 }, photoDelay: 600 });
  await ready(page, ANNA);
  await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');
  await page.locator('#results .row', { hasText: 'Jonas BANDOMASIS' }).click();
  await expect(page.locator('#person h1')).toHaveText('Jonas BANDOMASIS');
  await page.waitForTimeout(900);
  await expect(page.locator('.phead img')).toHaveCount(0);
});

test('failed index reports a visible error', async ({ page }) => {
  await installFixtures(page, { failedIndex: true });
  await page.goto('/');
  await expect(page.locator('#topstats')).toHaveText('Duomenų įkelti nepavyko.');
  await expect(page.locator('#person [role="alert"]')).toContainText('Duomenų šiuo metu pasiekti nepavyko');
  const retry = page.locator('#person').getByRole('button', { name: 'Įkelti dar kartą' });
  await expect(retry).toBeVisible();
  await installFixtures(page);
  await retry.click();
  await expect(page.locator('#results .row')).toHaveCount(3);
});

test('a missing record warns while retaining the loaded election', async ({ page }) => {
  await installFixtures(page, { failedRecord: '/data/2020-seimo/test-anna-2020-seimo.json' });
  await ready(page, ANNA);
  await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');
  await expect(page.locator('#person [role="alert"]')).toBeVisible();
  await expect(page.locator('#person')).toContainText('Bandymų universitetas');
  // The address is in the record, so the card that has none has no link.
  await expect(page.locator('#person .ecard .origin a')).toHaveCount(1);
});

test('mobile filters fold and reopening them preserves selected values', async ({ page }) => {
  test.skip(test.info().project.name === 'desktop', 'narrow-screen interaction');
  await ready(page);
  await expect(page.locator('#filters')).toBeHidden();
  await page.locator('#filterToggle').click();
  await page.locator('#fMunicipality').selectOption('0');
  await page.locator('#filterToggle').click();
  await expect(page.locator('#filters')).toBeHidden();
  await page.locator('#filterToggle').click();
  await expect(page.locator('#fMunicipality')).toHaveValue('0');
  await expect(page.locator('#results .row')).toHaveCount(1);
  await noPageOverflow(page);
});

test('theme persists and keyboard skip preserves the person link', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'light' });
  await ready(page, ANNA);
  await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');
  await page.locator('#themeToggle').click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await expect(page.locator('#themeToggle')).toHaveAttribute('aria-pressed', 'true');
  await page.reload();
  await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  for (const [name, target] of [['Pereiti prie duomenų', '#workspace'], ['Praleisti paiešką ir sąrašą', '#person']]) {
    const skip = page.getByRole('link', { name });
    await skip.focus();
    await skip.press('Enter');
    await expect(page).toHaveURL(/\/asmuo\/ona-naujoji-test-anna$/);
    await expect(page.locator(target)).toBeFocused();
  }
  await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');
  await selectView(page, 'overviewBtn');
  await expect(page.locator('#search')).toBeFocused();
});

test('narrow viewports contain wide financial and coverage tables', async ({ page }) => {
  test.skip(test.info().project.name !== 'phone', '320px stress check');
  await page.setViewportSize({ width: 320, height: 740 });
  await ready(page, ANNA);
  await page.getByRole('button', { name: 'Turtas ir pajamos', exact: true }).click();
  await expect(page.locator('#person svg:visible')).toHaveCount(1);
  const tableScroll = await page.locator('#person table:visible').evaluate(table => table.parentElement.scrollLeft);
  expect(tableScroll, 'newest-first table opens at its left edge').toBe(0);
  const chartScroll = await page.locator('#person svg:visible').evaluate(svg => {
    const wrap = svg.closest('.tablewrap');
    const box = wrap.getBoundingClientRect(), axis = wrap.querySelector('.chart-axis').getBoundingClientRect();
    return { left: wrap.scrollLeft, max: wrap.scrollWidth - wrap.clientWidth, axis: axis.left - box.left };
  });
  expect(chartScroll.axis, 'the amounts stay beside the columns').toBe(0);
  expect(chartScroll.max).toBeGreaterThan(0);
  expect(chartScroll.left, 'chronological chart still opens on its newest elections').toBe(chartScroll.max);
  await noPageOverflow(page);
  await selectView(page, 'coverageBtn');
  await expect(page.locator('#person table.covgrid')).toBeVisible();
  await noPageOverflow(page);
});

test('wide tables fade only on the side with more to scroll, never over the sticky column', async ({ page }) => {
  const project = test.info().project.name;
  test.skip(project === 'tablet', '320px and desktop cover both outcomes');
  if (project === 'phone') await page.setViewportSize({ width: 320, height: 740 });
  await ready(page, ANNA);
  await page.getByRole('button', { name: 'Turtas ir pajamos', exact: true }).click();
  const wrap = page.locator('#person table.cmp:visible').locator('..');
  await expect(wrap).toHaveClass(/\btablewrap\b/);

  if (project === 'desktop') {
    expect(await wrap.evaluate(w => w.scrollWidth <= w.clientWidth)).toBe(true);
    await expect(wrap).not.toHaveAttribute('data-more-left');
    await expect(wrap).not.toHaveAttribute('data-more-right');
    expect(await wrap.evaluate(w => getComputedStyle(w).maskImage)).toBe('none');
    return;
  }

  await expect(wrap).toHaveAttribute('data-more-right', '');
  await expect(wrap).not.toHaveAttribute('data-more-left');
  await wrap.evaluate(w => { w.scrollLeft = w.scrollWidth; });
  await expect(wrap).toHaveAttribute('data-more-left', '');
  await expect(wrap).not.toHaveAttribute('data-more-right');

  // The fade starts where the sticky column ends: the column looks the same
  // with the mask as without, and the cells scrolled under the fade do not.
  const sticky = await wrap.evaluate(w => {
    const cell = w.querySelector('table').rows[0].cells[0];
    return { var: parseFloat(w.style.getPropertyValue('--sticky')), width: cell.getBoundingClientRect().width };
  });
  expect(Math.abs(sticky.var - sticky.width)).toBeLessThanOrEqual(1);
  await wrap.scrollIntoViewIfNeeded();
  const box = await wrap.boundingBox();
  const column = { x: box.x, y: box.y, width: sticky.width, height: box.height };
  const fade = { x: box.x + sticky.width, y: box.y, width: 24, height: box.height };
  const masked = [await page.screenshot({ clip: column }), await page.screenshot({ clip: fade })];
  await wrap.evaluate(w => w.style.setProperty('mask', 'none'));
  const plain = [await page.screenshot({ clip: column }), await page.screenshot({ clip: fade })];
  expect(masked[0].equals(plain[0]), 'the sticky column is never faded').toBe(true);
  expect(masked[1].equals(plain[1]), 'the content after it is').toBe(false);
});

test('mobile menu supports keyboard dismissal, view selection and resizing', async ({ page }) => {
  test.skip(test.info().project.name === 'desktop', 'compact navigation');
  await ready(page);
  const toggle = page.locator('#menuToggle');
  await expect(page.locator('#overviewBtn')).toBeHidden();
  await toggle.focus();
  await toggle.press('Enter');
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await expect(page.locator('#overviewBtn')).toBeFocused();
  await expect(page.locator('#siteMenu').getByRole('link', { name: 'Apie projektą' })).toBeVisible();
  await expect(page.locator('main')).toHaveJSProperty('inert', true);
  await toggle.focus();
  await page.keyboard.press('Tab');
  await expect(page.locator('.navbar-brand')).toBeFocused();
  await page.keyboard.press('Shift+Tab');
  await expect(toggle).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await expect(toggle).toBeFocused();
  await expect(page.locator('main')).toHaveJSProperty('inert', false);

  await selectView(page, 'coverageBtn');
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await expect(page.locator('#person')).toBeFocused();
  await expect(page.locator('#person h1')).toHaveText('Ką klausė kiekvienų rinkimų anketa');
  await noPageOverflow(page);

  await toggle.click();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await expect(toggle).toBeHidden();
  await expect(page.locator('#coverageBtn')).toBeVisible();
  await expect(page.locator('main')).toHaveJSProperty('inert', false);
  await page.setViewportSize({ width: 375, height: 360 });
  await expect(page.locator('#overviewBtn')).toBeHidden();
  await toggle.click();
  const lastLink = page.locator('#siteMenu .navbar-links a').last();
  await lastLink.scrollIntoViewIfNeeded();
  await expect(lastLink).toBeInViewport();
  await noPageOverflow(page);
});

test('the sidebar border meets the footer on a tall desktop window', async ({ page }) => {
  test.skip(test.info().project.name !== 'desktop', 'two-column layout');
  await page.setViewportSize({ width: 1440, height: 1600 });
  await ready(page);
  const gap = await page.evaluate(() => document.querySelector('footer').getBoundingClientRect().top
    - document.querySelector('#left').getBoundingClientRect().bottom);
  expect(Math.abs(gap)).toBeLessThan(1);
});

// The concept map's paths end in container keys (`irasai`, `aprasas`), which
// took the label of whichever concept came last: schools and past offices
// stood under „Teistumo detalės“, conviction details.
test('a declared amount says its currency, and litas their value in euros (#253)', async ({ page }) => {
  await page.route('**/data/2020-seimo/test-anna-2020-seimo.json', route => route.fulfill({ json: { normalized: {
    'turto-ir-pajamu-deklaracijos': {
      valiuta: 'Lt', 'deklaracijos-metai': 2007, 'privalomas-registruoti-turtas': 1005000, 'gautos-pajamos': 0,
      deklaracijos: [{ rusis: 'pajamu', apimtis: 'gyventojo-seimos', reiksmes: { 'gautos-pajamos': 34821.19 } }],
    },
  } } }));
  await ready(page, ANNA);
  const litas = page.locator('details.ecard', { hasText: '2020 m.' });
  const answer = (card, label) => card.locator('dt', { hasText: label }).first().locator('xpath=following-sibling::dd[1]');
  await expect(answer(litas, 'Privalomas registruoti turtas')).toHaveText('1 005 000 Lt (291 068 €)');
  await expect(answer(litas, 'Gautos pajamos')).toHaveText('0 Lt');
  await expect(litas).toContainText('2007');
  await expect(litas).toContainText('34 821,19 Lt (10 085 €)');
  await expect(litas).toContainText('gyventojo ir jo šeimos');
  await expect(litas).not.toContainText('gyventojo-seimos');
  const euros = page.locator('details.ecard', { hasText: '2024 m.' });
  await expect(answer(euros, 'Privalomas registruoti turtas')).toHaveText('20 000 €');
  await expect(euros).not.toContainText('Lt');
  await noPageOverflow(page);
});

test('an answer stands under its own name, never under another question\'s', async ({ page }) => {
  await page.route('**/data/2020-seimo/test-anna-2020-seimo.json', route => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify({ normalized: { anketa: {
      issilavinimas: { aprasas: null, irasai: [{ 'mokymo-istaigos-pavadinimas': 'Bandymų universitetas' }, { 'mokymo-istaigos-pavadinimas': 'Bandymų gimnazija' }] },
      'anksciau-isrinktas': { aprasas: 'Tarybos narė', irasai: [{ pareigos: 'Tarybos narė', nuo: '2011' }] },
      'ar-pasyvioji-rinkimu-teise-neapribota': 'Neapribota',
    } } }),
  }));
  await ready(page, ANNA);
  const card = page.locator('details.ecard', { hasText: '2020 m.' });
  await expect(card).toContainText('Bandymų gimnazija');
  await expect(card).toContainText('Tarybos narė');
  await expect(card).not.toContainText('Teistumo detalės');
  await expect(card).not.toContainText('Narystė politinėse organizacijose');
  // „Neapribota“ under „… apribota“ would say the opposite of the answer.
  await expect(card).not.toContainText(/teisė.* apribota/i);
  await expect(card).toContainText(/teisė.* neapribota/i);
});

test('search takes the words in any order, with a party or a birth date among them', async ({ page }) => {
  await ready(page);
  const found = page.locator('#results .row .nm');
  for (const [query, names] of [
    ['naujoji ona', ['Ona NAUJOJI']],
    ['ona bandymų', ['Ona NAUJOJI']],
    ['jonas 1975-03-04', ['Jonas BANDOMASIS']],
    ['rūta bandymų', []],
    ['Naujoji, Ona', ['Ona NAUJOJI']],
    ['(naujoji) „Bandymų“', ['Ona NAUJOJI']],
  ]) {
    await page.locator('#search').fill(query);
    await expect(found).toHaveText(names);
  }
  // The two words side by side come before the two found apart.
  await page.locator('#search').fill('ta p');
  await expect(found.first()).toHaveText('Rūta PAVYZDINĖ');
});

test('an open statistics view follows the sidebar filters and keeps its own choices', async ({ page }) => {
  await ready(page);
  await openFilters(page);
  await selectView(page, 'moversBtn');
  const ranked = page.locator('table.ranking tbody tr');
  await expect(ranked).toHaveCount(1);
  await page.locator('#mvSeries').selectOption('1');
  await page.locator('#fParty').selectOption('other-party');
  await expect(ranked).toHaveCount(0);
  await expect(page.locator('#mvSeries')).toHaveValue('1');
  await page.locator('#fParty').selectOption('');
  await expect(ranked).toHaveCount(1);

  await selectView(page, 'aggBtn');
  await expect(page.locator('#aggElection')).toHaveValue('2024-seimo');
  await page.locator('#fElection').selectOption('2020-seimo');
  await expect(page.locator('#aggElection')).toHaveValue('2020-seimo');
  await page.locator('#aggElection').selectOption('2024-seimo');
  await page.locator('#fWon').selectOption('won');
  await expect(page.locator('#aggElection')).toHaveValue('2024-seimo');

  // A person's page is not a view of the filtered people: it stays.
  await page.locator('#fElection').selectOption('');
  await page.locator('#results .rowmain').first().click();
  await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');
  await page.locator('#fWon').selectOption('');
  await expect(page.locator('#results .row')).toHaveCount(3);
  await expect(page.locator('#person h1')).toHaveText('Ona NAUJOJI');
});

test('a tap answers at once, before the person has arrived', async ({ page }) => {
  await installFixtures(page, { delays: { shards: 1500 } });
  await ready(page);
  const row = page.locator('#results .row', { hasText: 'Jonas BANDOMASIS' });
  await row.locator('.nm').click();
  await expect(row).toHaveClass(/active/, { timeout: 700 });
  await expect(page.locator('#person')).toBeInViewport({ timeout: 700 });
  await expect(page.locator('#person h1')).toHaveCount(0);
  await expect(page.locator('#person h1')).toHaveText('Jonas BANDOMASIS');
});

test('the whole row opens the person, and the space round its checkbox marks them', async ({ page }) => {
  await ready(page);
  const row = page.locator('#results .row', { hasText: 'Jonas BANDOMASIS' });
  const box = await row.boundingBox(), check = await row.locator('.cmpbox').boundingBox();
  await page.mouse.click(check.x + check.width + 5, check.y - 8);
  await expect(row.locator('.cmpbox')).toBeChecked();
  await expect(page).toHaveURL(/:\d+\/$/);
  await page.mouse.click(box.x + box.width - 6, box.y + box.height - 4);
  await expect(page).toHaveURL(new RegExp(`${JONAS}$`));
});

test('every view has one level-one heading, its title', async ({ page }) => {
  await ready(page);
  await expect(page.locator('h1')).toHaveCount(1);
  for (const button of ['aggBtn', 'nominatorBtn', 'coverageBtn', 'moversBtn', 'switchesBtn']) {
    await selectView(page, button);
    await expect(page.locator('#intro')).toHaveCount(0);
    await expect(page.locator('h1')).toHaveCount(1);
  }
  await page.locator('#results .rowmain').first().click();
  await expect(page.locator('h1')).toHaveText('Ona NAUJOJI');
});

test('the coverage table keeps its elections in sight and its figures legible', async ({ page }) => {
  test.skip(test.info().project.name === 'phone', 'a scroller inside the page would trap the finger');
  test.skip(page.viewportSize().width <= 900, 'from 901 px');
  const concepts = Array.from({ length: 101 }, (_, i) => `synthetic-${i}`);
  await routeIndex(page, { ...index, coverage: {
    concepts, records: { '2020-seimo': 1000, '2024-seimo': 1000 },
    filled: { '2020-seimo': concepts.map((_, i) => i * 10), '2024-seimo': concepts.map(() => 500) },
  } });
  await page.goto('/apreptis');
  const wrap = page.locator('.tablewrap:has(table.covgrid)');
  await expect(wrap.locator('tbody tr')).toHaveCount(101);
  const [head, top] = await wrap.evaluate(w => {
    w.scrollTop = 900;
    return [w.querySelector('th.vert').getBoundingClientRect().top, w.getBoundingClientRect().top];
  });
  expect(Math.abs(head - top)).toBeLessThan(2);
  const worst = await wrap.evaluate(w => {
    const canvas = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
    const light = (color) => {
      canvas.fillStyle = color; canvas.fillRect(0, 0, 1, 1);
      const [r, g, b] = [...canvas.getImageData(0, 0, 1, 1).data].map(c => (c /= 255) <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4);
      return .2126 * r + .7152 * g + .0722 * b;
    };
    return Math.min(...[...w.querySelectorAll('tbody td')].map(td => {
      const s = getComputedStyle(td), pair = [light(s.color), light(s.backgroundColor)].sort((a, b) => b - a);
      return (pair[0] + .05) / (pair[1] + .05);
    }));
  });
  expect(worst).toBeGreaterThanOrEqual(4.5);
});

test('a contradicted figure is printed and marked, and left out of the ranking and the chart', async ({ page }) => {
  const anna = { ...people[0], e: [{ ...people[0].e[0], m: [99000000, 500, 20000, null], me: [0] }, people[0].e[1]] };
  await routeIndex(page, { ...index, people: [anna, ...people.slice(1)] });
  await page.route('**/data/2020-seimo/test-anna-2020-seimo.json', route => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify({ normalized: { 'turto-ir-pajamu-deklaracijos': { 'privalomas-registruoti-turtas': 99000000, 'pinigines-lesos': 500, 'gautos-pajamos': 20000 } } }),
  }));
  await ready(page, ANNA);
  await page.getByRole('button', { name: 'Turtas ir pajamos', exact: true }).click();
  await expect(page.locator('#person table:visible')).toContainText(/99\s000\s000\s€ \(prieštarauja kitai tos pačios deklaracijos sumai/);
  await expect(page.locator('#person svg:visible rect')).toHaveCount(5);
  await expect(page.locator('.chart-axis span').last()).toHaveText(/^\d\d\s000\s€$/);
  await page.getByRole('button', { name: 'Palyginimas tarp rinkimų', exact: true }).click();
  await expect(page.locator('#person table:visible')).toContainText('prieštarauja kitai tos pačios deklaracijos sumai');
  await selectView(page, 'moversBtn');
  await expect(page.locator('table.ranking')).toBeVisible();
  await expect(page.locator('table.ranking tbody tr')).toHaveCount(0);
  await page.locator('#mvSeries').selectOption('1');
  await expect(page.locator('table.ranking tbody tr')).toHaveCount(1);
});

test('a declaration without the spouse says so beside a later one', async ({ page }) => {
  const anna = { ...people[0], e: [{ ...people[0].e[0], vg: true }, people[0].e[1]] };
  await routeIndex(page, { ...index, people: [anna, ...people.slice(1)] });
  await ready(page, ANNA);
  await page.getByRole('button', { name: 'Turtas ir pajamos', exact: true }).click();
  await expect(page.locator('#person .aggnote:visible')).toHaveText('Be sutuoktinio turto: 2020 Seimas. Kitų rinkimų deklaracijos gali apimti ir šeimos turtą.');
  await selectView(page, 'moversBtn');
  await expect(page.locator('table.ranking tbody tr')).toContainText('2020 Seimas, be sutuoktinio');
  await expect(page.locator('#person')).toContainText('gali apimti ir šeimos turtą');
  // The income return is a person's own whatever the assets cover.
  await page.locator('#mvSeries').selectOption('2');
  await expect(page.locator('table.ranking tbody tr')).toHaveCount(1);
  await expect(page.locator('#person')).not.toContainText(/be sutuoktinio/i);
});

test('an election the registry has a note for prints it in its summary', async ({ page }) => {
  const [first, second] = index.elections;
  await routeIndex(page, { ...index, elections: [{ ...first, note: 'Sąraše trūksta kelių narių.' }, second] });
  await page.goto('/suvestine');
  await expect(page.locator('#aggElection')).toHaveValue('2024-seimo');
  await expect(page.locator('#person')).not.toContainText('Sąraše trūksta');
  await page.locator('#aggElection').selectOption('2020-seimo');
  await expect(page.locator('#person')).toContainText('Sąraše trūksta kelių narių.');
  await selectView(page, 'nominatorBtn');
  await page.locator('#nominatorPick').selectOption('test-party');
  await expect(page.locator('#person')).toContainText('2020 Seimas: Sąraše trūksta kelių narių.');
});

test('incomes before 2004 say they are after tax wherever they meet later ones', async ({ page }) => {
  const early = { id: '2000-seimo', kind: 'seimo', date: '2000-10-08', name: '2000 m. Seimo rinkimai', shortName: '2000 Seimas' };
  const anna = { ...people[0], e: [{ id: '2000-seimo', c: 'test-early', p: 'test-party', m: [null, null, 700, null] }, ...people[0].e] };
  await routeIndex(page, { ...index, elections: [early, ...index.elections], people: [anna, ...people.slice(1)] });
  await page.route('**/data/2000-seimo/*.json', route => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify({ normalized: { 'turto-ir-pajamu-deklaracijos': { 'gautos-pajamos': 700 } } }),
  }));
  await ready(page, ANNA);
  await page.getByRole('button', { name: 'Turtas ir pajamos', exact: true }).click();
  await expect(page.locator('#person .aggnote:visible')).toContainText('atskaičius mokesčius');
  await selectView(page, 'moversBtn');
  await expect(page.locator('#person')).not.toContainText('atskaičius mokesčius');
  await page.locator('#mvSeries').selectOption('2');
  await expect(page.locator('#person')).toContainText('atskaičius mokesčius');
  await selectView(page, 'nominatorBtn');
  await page.locator('#nominatorPick').selectOption('other-party');
  await expect(page.locator('#person')).not.toContainText('atskaičius mokesčius');
  await page.locator('#nominatorPick').selectOption('test-party');
  await expect(page.locator('#person')).toContainText('atskaičius mokesčius');
});

// As many rows as fill the list's column, which the three people do not.
const crowd = Array.from({ length: 40 }, (_, i) => ({ ...people[2], pid: `eile-${i}`, k: `EILĖ ${i}|`, n: `Eilė ${i}` }));
const crowded = { ...index, people: [...people, ...crowd] };

test('a person opens under the header and stays there while the page is drawn', async ({ page }) => {
  await routeIndex(page, crowded);
  for (const width of [page.viewportSize().width, 430]) {
    await page.setViewportSize({ width, height: 1000 });
    await page.goto('/');
    await expect(page.locator('#results .row')).toHaveCount(43);
    await page.locator('#results .row', { hasText: 'Ona NAUJOJI' }).locator('.nm').click();
    await expect(page.locator('#person .tabs button')).toHaveCount(3);
    await page.waitForTimeout(100);
    const top = await page.locator('#person').evaluate(el => el.getBoundingClientRect().top);
    expect(Math.round(top), `at ${width} px`).toBeLessThanOrEqual(77);
  }
});

test('the compare bar is never under the rows it stands on', async ({ page }) => {
  // A window lower than the list's column, where the bar stands on the rows.
  await page.setViewportSize({ width: 1280, height: 800 });
  await routeIndex(page, crowded);
  await page.goto('/');
  await expect(page.locator('#results .row')).toHaveCount(43);
  for (const row of [0, 1]) await page.locator('#results .cmpbox').nth(row).check();
  const covered = await page.evaluate(() => {
    const hits = [], list = document.getElementById('results');
    for (let at = 0; at < 160; at += 8) {
      list.scrollTop = at;
      for (const button of document.querySelectorAll('#cmpbar button')) {
        const box = button.getBoundingClientRect();
        for (const x of [3, 12, box.width / 2]) {
          const hit = document.elementFromPoint(box.left + x, box.top + box.height / 2);
          if (hit !== button) hits.push(`${button.id} ${at}: ${hit && hit.className}`);
        }
      }
    }
    return hits;
  });
  expect(covered).toEqual([]);
});

test('paper and a phone held sideways get the whole table', async ({ page }) => {
  await page.setViewportSize({ width: 1123, height: 794 });
  await page.goto('/apreptis');
  const wrap = page.locator('.tablewrap:has(table.covgrid)');
  const overflow = () => wrap.evaluate(el => getComputedStyle(el).overflowY);
  await expect(wrap).toBeVisible();
  expect(await overflow()).toBe('auto');
  await page.emulateMedia({ media: 'print' });
  expect(await overflow()).toBe('visible');
  expect(await wrap.evaluate(el => getComputedStyle(el).maxHeight)).toBe('none');
  await expect(page.locator('.skip-link').first()).toBeHidden();
  await page.emulateMedia({ media: null });
  await page.setViewportSize({ width: 932, height: 430 });
  expect(await wrap.evaluate(el => getComputedStyle(el).maxHeight)).toBe('none');
});

test('a view that covers everybody says when filters are set beside it', async ({ page }) => {
  await ready(page);
  await openFilters(page);
  const line = page.getByText('šoniniai filtrai jam netaikomi');
  for (const view of ['switchesBtn', 'coverageBtn']) {
    await selectView(page, view);
    await expect(line).toBeHidden();
    await page.locator('#fWon').selectOption('won');
    await expect(line).toBeVisible();
    await page.locator('#fWon').selectOption('');
    await expect(line).toBeHidden();
  }
  await page.locator('#fElection').selectOption('2020-seimo');
  await selectView(page, 'nominatorBtn');
  await expect(page.locator('#person')).toContainText('Rinkimų filtras čia netaikomas');
});

test('clearing the filters leaves what was chosen in the view itself', async ({ page }) => {
  await ready(page);
  await openFilters(page);
  await selectView(page, 'aggBtn');
  await page.locator('#aggElection').selectOption('2020-seimo');
  await page.locator('#fWon').selectOption('won');
  await page.locator('#resetFiltersBtn').click();
  await expect(page.locator('#fWon')).toHaveValue('');
  await expect(page.locator('#aggElection')).toHaveValue('2020-seimo');
  await selectView(page, 'coverageBtn');
  await page.locator('#fWon').selectOption('won');
  await expect(page.getByText('šoniniai filtrai jam netaikomi')).toBeVisible();
  await page.locator('#resetFiltersBtn').click();
  await expect(page.getByText('šoniniai filtrai jam netaikomi')).toBeHidden();
});

test('a sign standing alone between words is not a word', async ({ page }) => {
  await ready(page);
  const row = page.locator('#results .row');
  for (const [query, count] of [['Ona · 1975', 1], ['ONA / SENESNĖ', 1], ['Ona –', 2], ['Ona & nieko', 0]]) {
    await page.locator('#search').fill('');
    await expect(row).toHaveCount(3);
    await page.locator('#search').fill(query);
    await expect(row, query).toHaveCount(count);
  }
});

test('the menu opens and closes over the page without moving it', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 600 });
  await page.goto('/apreptis');
  await expect(page.locator('table.covgrid')).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, 400));
  const at = () => page.evaluate(() => Math.round(window.scrollY));
  // A plain click where the button is: `locator.click` scrolls by itself.
  const { x, y, width, height } = await page.locator('#menuToggle').boundingBox();
  const toggle = () => page.mouse.click(x + width / 2, y + height / 2);
  expect(await at()).toBe(400);
  await toggle();
  await expect(page.locator('#siteMenu .view-button').first()).toBeFocused();
  expect(await at()).toBe(400);
  await toggle();
  await expect(page.locator('#siteMenu')).toBeHidden();
  expect(await at()).toBe(400);
});

// Issue #186: a view fetches the files it reads and waits for no others.
test.describe('loading', () => {
  // An id shaped like a real one, which is what a shared link carries.
  const REAL = { ...people[1], pid: 'p0a1d6eb067f0', n: 'Tikra PAVARDENĖ', k: 'TIKRA PAVARDENĖ|1975-03-04', ph: undefined };
  const withReal = { ...index, stats: { ...index.stats, persons: 4 }, people: [...people, REAL] };

  function watch(page) {
    const asked = [];
    page.on('request', request => {
      const { pathname, search } = new URL(request.url());
      // The page's own requests name the fixture's hashes; a `Link` header
      // from a checkout with a built index names other ones.
      if (/^\/people/.test(pathname) && (!search || /[?&]v=b\d/.test(search))) asked.push(pathname);
    });
    return asked;
  }

  async function serve(page, options, whole = index) {
    await page.unrouteAll({ behavior: 'ignoreErrors' });
    await installFixtures(page);
    await routeIndex(page, whole, options);
  }

  test('a shared link to a person fetches that person and not the list', async ({ page }) => {
    await serve(page, {}, withReal);
    const asked = watch(page);
    await page.goto('/asmuo/bet-kas-p0a1d6eb067f0');
    await expect(page.locator('#person h1')).toHaveText('Tikra PAVARDENĖ');
    await expect(page).toHaveURL(/\/asmuo\/tikra-pavardene-p0a1d6eb067f0$/);
    expect(new Set(asked)).toEqual(new Set(['/people-version.json', '/people-tables.json', '/people/0a.json']));
    // The left column is there all the same, from the tables.
    await expect(page.locator('#results .row')).toHaveCount(4);
    await expect(page.locator('#results .row.active .nm')).toHaveText('Tikra PAVARDENĖ');
    // Turning to it fetches the list; the row stays marked.
    await page.locator('#search').focus();
    await expect.poll(() => asked).toContain('/people-list.json');
    await page.locator('#search').fill('Tikra');
    await expect(page.locator('#results .row')).toHaveCount(1);
    await expect(page.locator('#results .row.active')).toHaveCount(1);
  });

  test('an id nobody has is looked up in the list, then said out loud', async ({ page }) => {
    // An old link: the server answers the path with a 404 of its own (#259).
    await page.goto('/#p0a0000000000');
    await expect(page.locator('#person .placeholder')).toContainText('Nuoroda „p0a0000000000“ nieko neatitinka.');
    await expect(page.locator('#results .row')).toHaveCount(3);
  });

  test('the opening rows do not wait for the list, and a search does', async ({ page }) => {
    await serve(page, { delays: { list: 1200 } });
    await page.goto('/');
    await expect(page.locator('#results .row')).toHaveCount(3, { timeout: 1000 });
    await expect(page.locator('#count')).toHaveText('rasta 3');
    await page.locator('#search').fill('ONA SENESNĖ');
    await expect(page.locator('#count')).toHaveText('kraunama…');
    // The rows stay until there is an answer.
    await expect(page.locator('#results .row')).toHaveCount(3);
    await expect(page.locator('#results .row')).toHaveCount(1, { timeout: 5000 });
    await expect(page.locator('#results .row .nm')).toHaveText('Ona NAUJOJI');
  });

  test('names, parties and facets answer without the workplaces', async ({ page }) => {
    await serve(page, { delays: { workplaces: 60_000, figures: 60_000 } });
    await ready(page);
    await page.locator('#search').fill('Bandymų partija');
    await expect(page.locator('#results .row')).toHaveCount(1);
    await expect(page.locator('#count')).toHaveText('rasta 1 · ieškoma darbovietėse…');
    await page.locator('#search').fill('');
    await openFilters(page);
    await page.locator('#fElection').selectOption('2020-seimo');
    await expect(page.locator('#results .row')).toHaveCount(2);
  });

  test('workplaces are fetched by the first search and join it', async ({ page }) => {
    await serve(page, { delays: { workplaces: 800 } });
    const asked = watch(page);
    await ready(page);
    expect(asked).not.toContain('/people-workplaces.json');
    await page.locator('#search').fill('Bandymų universitetas');
    await expect(page.locator('#count')).toHaveText('rasta 0 · ieškoma darbovietėse…');
    // Not "nobody found" while half the search is still out.
    await expect(page.locator('#results .empty-results')).toHaveCount(0);
    await expect(page.locator('#results .row')).toHaveCount(1, { timeout: 5000 });
    await expect(page.locator('#count')).toHaveText('rasta 1');
  });

  test('a search says what it found when the workplaces do not load', async ({ page }) => {
    await serve(page, { failed: ['workplaces'] });
    await ready(page);
    await page.locator('#search').fill('Niekas');
    await expect(page.locator('#results .empty-results')).toBeVisible();
    await expect(page.locator('#count')).toHaveText('rasta 0 · darbovietėse ieškoti nepavyko');
    await page.locator('#search').fill('');
    await expect(page.locator('#count')).toHaveText('rasta 3');
  });
  test('the late workplaces redraw the results once and leave the reader where they are', async ({ page }) => {
    await serve(page, { delays: { workplaces: 1200 } });
    await ready(page);
    await page.locator('#results').evaluate(el => {
      window.draws = 0;
      new MutationObserver(list => { if (list.some(entry => entry.addedNodes.length)) window.draws += 1; }).observe(el, { childList: true });
    });
    await page.locator('#search').pressSequentially('bandymų', { delay: 20 });
    await expect(page.locator('#results .row')).toHaveCount(1);
    await page.locator('#search').press('ArrowDown');
    const row = page.locator('#results .row', { hasText: 'Ona NAUJOJI' });
    await expect(row.locator('.rowmain')).toBeFocused();
    await expect(page.locator('#count')).toHaveText('rasta 1', { timeout: 5000 });
    await expect(row.locator('.rowmain')).toBeFocused();
    expect(await page.evaluate(() => window.draws)).toBe(2);
    await row.locator('.cmpbox').focus();
    await page.locator('#search').evaluate(el => { el.value = 'ona'; el.dispatchEvent(new Event('input', { bubbles: true })); });
    await expect(page.locator('#results .row')).toHaveCount(2);
    await expect(row.locator('.cmpbox')).toBeFocused();
  });
  test('the late workplaces do not scroll away the person just opened', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 600 });
    const many = Array.from({ length: 40 }, (_, i) => ({ ...people[1], pid: `p${i + 10}`, k: `VARDENIS ${i + 10}|1975-03-04`, n: `Vardenis ${i + 10}` }));
    await serve(page, { delays: { workplaces: 1500 } }, { ...index, stats: { ...index.stats, persons: 43 }, people: [...people, ...many] });
    // The row keeps the focus until the person's records are in.
    await page.route('**/data/**', async route => { await new Promise(resolve => setTimeout(resolve, 4000)); await route.fallback(); });
    await page.goto('/');
    await page.locator('#search').fill('vardenis');
    await expect(page.locator('#results .row')).toHaveCount(40);
    const row = page.locator('#results .rowmain').first();
    await row.click();
    const top = () => page.locator('#person').evaluate(el => Math.round(el.getBoundingClientRect().top));
    await expect.poll(top).toBeLessThan(100);
    await expect(page.locator('#count')).toContainText('ieškoma darbovietėse');
    await expect(page.locator('#count')).toHaveText('rasta 40', { timeout: 5000 });
    expect(await top()).toBeLessThan(100);
  });
  test('a word typed before the script is there is looked up like any other', async ({ page }) => {
    await page.route('**/*.js', async route => { await new Promise(resolve => setTimeout(resolve, 1200)); await route.fallback(); });
    await page.goto('/', { waitUntil: 'commit' });
    await page.locator('#search').fill('Bandymų universitetas');
    await expect(page.locator('#results .row')).toHaveCount(1, { timeout: 8000 });
    await expect(page.locator('#count')).toHaveText('rasta 1');
    await expect(page).toHaveURL('/?q=Bandym%C5%B3+universitetas');
  });
  test('the keyboard keeps its place when the row it is on is not among the results', async ({ page }) => {
    await serve(page, { delays: { list: 1200 } });
    await ready(page);
    await page.locator('#search').fill('ONA SENESNĖ');
    const other = page.locator('#results .row', { hasNotText: 'Ona NAUJOJI' }).first().locator('.rowmain');
    await other.focus();
    await expect(page.locator('#results .row')).toHaveCount(1, { timeout: 5000 });
    await expect(page.locator('#results .rowmain')).toBeFocused();
    await page.locator('#search').evaluate(el => { el.value = 'nieko tokio'; el.dispatchEvent(new Event('input', { bubbles: true })); });
    await expect(page.locator('#results .empty-results')).toBeVisible();
    await expect(page.locator('#search')).toBeFocused();
  });
  test('the pane stops saying the data cannot be reached once it is in', async ({ page }) => {
    await serve(page);
    let down = true;
    await page.route(url => url.pathname === '/people-tables.json', route =>
      down ? route.fulfill({ status: 502, body: '' }) : route.fallback());
    await page.goto('/apreptis');
    await expect(page.locator('#bootError')).toBeVisible();
    down = false;
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.locator('#search').fill('ona');
    await expect(page.locator('#results .row')).toHaveCount(2);
    await expect(page.locator('#person [role=alert]')).toHaveCount(0);
    await expect(page.locator('#person table').first()).toBeVisible();
    await expect(page.locator('#search')).toBeFocused();
    expect(await page.evaluate(() => window.scrollY)).toBe(0);
  });
  test('the CSV button says when it fails, and the list has what it fetched', async ({ page }) => {
    await serve(page);
    const failures = { workplaces: 1, figures: 1 };
    await page.route(url => /^\/people-(workplaces|figures)\.json$/.test(url.pathname), route => {
      const part = new URL(route.request().url()).pathname.slice(8, -5);
      return failures[part]-- > 0 ? route.fulfill({ status: 502, body: '' }) : route.fallback();
    });
    await ready(page);
    await page.locator('#search').fill('Bandymų universitetas');
    await expect(page.locator('#count')).toHaveText('rasta 0 · darbovietėse ieškoti nepavyko');
    await page.locator('#csvBtn').click();
    await expect(page.locator('#csvBtn')).toHaveText('nepavyko, kartoti');
    await expect(page.locator('#announce')).toContainText('nepavyko');
    const download = page.waitForEvent('download');
    await page.locator('#csvBtn').click();
    await download;
    await expect(page.locator('#csvBtn')).toHaveText(/CSV$/);
    await expect(page.locator('#results .row')).toHaveCount(1);
    await expect(page.locator('#count')).toHaveText('rasta 1');
  });
  for (const [file, seen] of [['tables', 'Duomenų įkelti nepavyko.'], ['list', 'Sąrašo įkelti nepavyko.']]) {
    test(`the ${file} failing once leaves no trace when they come later`, async ({ page }) => {
      await serve(page);
      let failures = 1;
      // The fixture's own hash: a `Link` header may name another build's.
      await page.route(url => url.pathname === `/people-${file}.json` && /v=b\d/.test(url.search), route =>
        failures-- > 0 ? route.fulfill({ status: 502, body: '' }) : route.fallback());
      await page.goto('/');
      await expect(page.locator('body')).toContainText(seen);
      await selectView(page, 'aggBtn');
      await expect(page.locator('#aggElection')).toBeVisible();
      await expect(page.locator('#results .row')).toHaveCount(3);
      await expect(page.locator('#count')).toHaveText('rasta 3');
      await selectView(page, 'overviewBtn');
      await expect(page.locator('#topstats')).toContainText('3 asmenys');
    });
  }
  test('a search without the list says so, shows nobody and can be tried again', async ({ page }) => {
    await serve(page);
    let down = true;
    await page.route(url => url.pathname === '/people-list.json' && /v=b\d/.test(url.search), route =>
      down ? route.fulfill({ status: 502, body: '' }) : route.fallback());
    await page.goto('/');
    const failed = page.locator('#listError');
    await expect(failed).toContainText('Sąrašo įkelti nepavyko. Be sąrašo ieškoti ir filtruoti negalima.');
    await expect(page.locator('#announce')).toHaveText('Sąrašo įkelti nepavyko. Be sąrašo ieškoti ir filtruoti negalima.');
    // All of it is in the notice, and none beside the CSV button.
    await expect(page.locator('#count')).toHaveText('');
    // The opening rows are nobody's answer yet, and right.
    await expect(page.locator('#results .row')).toHaveCount(3);
    await openFilters(page);
    await expect(page.locator('#fElection')).toContainText('nepavyko įkelti');
    await page.locator('#search').fill('bandomasis');
    await expect(page.locator('#results .row')).toHaveCount(0);
    await expect(page.locator('#count')).toHaveText('');

    const retry = failed.getByRole('button', { name: 'Įkelti sąrašą dar kartą' });
    await retry.click();
    await expect(retry).toBeFocused();
    await expect(retry).toBeEnabled();
    down = false;
    await retry.click();
    await expect(page.locator('#results .row .nm')).toHaveText(['Jonas BANDOMASIS']);
    await expect(page.locator('#results .rowmain')).toBeFocused();
    await expect(failed).toHaveCount(0);
    await expect(page.locator('#count')).toHaveText('rasta 1');
    await expect(page.locator('#fElection option')).toHaveCount(3);
  });

  // Whatever else asks for the list next, its arrival clears the failure.
  for (const [name, ask] of [
    ['typing', page => page.locator('#search').pressSequentially('bandomasis', { delay: 60 })],
    ['the CSV', page => page.locator('#csvBtn').click()],
    ['a view', page => selectView(page, 'switchesBtn')],
  ]) {
    test(`a list that failed and came with ${name} is no longer said to have failed`, async ({ page }) => {
      await serve(page);
      let down = true;
      await page.route(url => url.pathname === '/people-list.json' && /v=b\d/.test(url.search), async route => {
        if (down) return route.fulfill({ status: 502, body: '' });
        await new Promise(resolve => setTimeout(resolve, 300));
        return route.fallback();
      });
      await page.goto('/');
      await expect(page.locator('#listError')).toBeVisible();
      down = false;
      await ask(page);
      await expect(page.locator('#listError')).toHaveCount(0);
      await expect(page.locator('#count')).toHaveText(name === 'typing' ? 'rasta 1' : 'rasta 3');
      await expect(page.locator('#fElection option')).toHaveCount(3);
    });
  }

  test('a slow second try leaves the focus with whoever went on meanwhile', async ({ page }) => {
    await serve(page);
    let answer = { status: 502, body: '' };
    let release = null;
    await page.route(url => url.pathname === '/people-list.json' && /v=b\d/.test(url.search), async route => {
      if (release) await release.promise;
      return answer ? route.fulfill(answer) : route.fallback();
    });
    await page.goto('/');
    const retry = page.locator('#listError button');
    await expect(retry).toBeVisible();
    for (const comes of [false, true]) {
      release = Promise.withResolvers();
      if (comes) answer = null;
      await retry.click();
      await expect(retry).toHaveText('kraunama…');
      await expect(retry).toBeFocused();
      await page.locator('#search').focus();
      release.resolve();
      if (comes) await expect(page.locator('#listError')).toHaveCount(0);
      else await expect(retry).toHaveText('Įkelti sąrašą dar kartą');
      await expect(page.locator('#search')).toBeFocused();
    }
  });

  test('a second try that shows no row, or cannot help, still leaves the focus somewhere', async ({ page }) => {
    const files = splitIndex(index);
    await serve(page);
    let answer = { status: 502, body: '' };
    await page.route(url => url.pathname === '/people-list.json' && /v=b\d/.test(url.search), route =>
      answer ? route.fulfill(answer) : route.fallback());
    const retry = page.locator('#listError button');
    for (const newer of [false, true]) {
      answer = { status: 502, body: '' };
      await page.goto('/');
      await page.locator('#search').fill('qqqqq');
      await expect(retry).toBeVisible();
      answer = null;
      if (newer) {
        for (const part of ['list', 'version']) {
          await page.route(url => url.pathname === `/people-${part}.json`, route =>
            route.fulfill({ contentType: 'application/json', body: JSON.stringify({ ...files[part], build: 'newer' }) }));
        }
      }
      await retry.press('Enter');
      await expect(retry).toHaveCount(0);
      await expect(newer ? page.locator('#newerData button') : page.locator('#search')).toBeFocused();
    }
    await page.unrouteAll({ behavior: 'ignoreErrors' });
  });

  test('when nothing loads, the list says so too and brings everything back', async ({ page }) => {
    await serve(page);
    let down = true;
    await page.route(url => url.pathname === '/people-tables.json' && /v=b\d/.test(url.search), route =>
      down ? route.fulfill({ status: 502, body: '' }) : route.fallback());
    await page.goto('/');
    await expect(page.locator('#bootError')).toBeVisible();
    // In the first screen of a phone, where the pane's own message is not.
    await expect(page.locator('#listError')).toBeInViewport();
    down = false;
    await page.locator('#listError button').click();
    await expect(page.locator('#results .row')).toHaveCount(3);
    await expect(page.locator('#bootError')).toHaveCount(0);
    await expect(page.locator('#topstats')).toContainText('3 asmenys');
  });

  test('newer data on the server is offered, not forced, on someone with a selection', async ({ page }) => {
    const files = splitIndex(index);
    let loads = 0;
    page.on('load', () => { loads += 1; });
    await ready(page);
    await openFilters(page);
    await page.locator('#fElection').selectOption('2024-seimo');
    await expect(page.locator('#results .row')).toHaveCount(2);
    for (const part of ['workplaces', 'figures', 'version']) {
      await page.route(url => url.pathname === `/people-${part}.json`, route =>
        route.fulfill({ contentType: 'application/json', body: JSON.stringify({ ...files[part], build: 'newer' }) }));
    }
    await page.locator('#csvBtn').click();
    await expect(page.locator('#newerData')).toContainText('Duomenys atnaujinti');
    await expect(page.locator('#csvBtn')).toBeEnabled();
    await expect(page.locator('#fElection')).toHaveValue('2024-seimo');
    await expect(page.locator('#announce')).toContainText('Duomenys atnaujinti');
    expect(loads).toBe(1);
    // A view that needs a new file offers the same where the reader looks:
    // asking for the file again could not help.
    await selectView(page, 'aggBtn');
    await expect(page.locator('#person [role=alert]')).toContainText('Duomenys atnaujinti');
    await expect(page.getByRole('button', { name: 'dar kartą' })).toHaveCount(0);
    await page.unrouteAll({ behavior: 'ignoreErrors' });
    await installFixtures(page);
    await page.locator('#person').getByRole('button', { name: 'Įkelti iš naujo' }).click();
    await expect(page.locator('#newerData')).toHaveCount(0);
    await expect(page.locator('#results .row')).toHaveCount(3);
  });

  test('the statistics wait for the figures and the other views do not', async ({ page }) => {
    await serve(page, { delays: { figures: 1000 } });
    await page.goto('/suvestine');
    await expect(page.locator('#person .loading')).toHaveText('kraunama…');
    await expect(page.locator('#aggBtn')).toHaveAttribute('aria-current', 'page');
    await expect(page.locator('#person h1')).toHaveText('Rinkimų suvestinė', { timeout: 5000 });
    const asked = watch(page);
    await page.goto('/partiju-keitimai');
    await expect(page.locator('#person h1').first()).toBeVisible();
    expect(asked).not.toContain('/people-figures.json');
  });

  test('leaving a view that is still loading does not bring it back', async ({ page }) => {
    await serve(page, { delays: { figures: 700 } });
    await ready(page);
    await selectView(page, 'aggBtn');
    await expect(page.locator('#person .loading')).toHaveText('kraunama…');
    await page.goBack();
    await expect(page.locator('#person .overview')).toBeVisible();
    await page.waitForTimeout(900);
    await expect(page.locator('#person .overview')).toBeVisible();
    await expect(page).toHaveURL(/\/$/);
  });

  test('clearing the filters while the statistics load is not an error', async ({ page }) => {
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await serve(page, { delays: { figures: 700 } });
    await page.goto('/suvestine');
    await openFilters(page);
    await page.locator('#resetFiltersBtn').click();
    await expect(page.locator('#person h1')).toHaveText('Rinkimų suvestinė', { timeout: 5000 });
    expect(errors).toEqual([]);
  });

  test('a view whose file fails says so, and tries again when asked', async ({ page }) => {
    await serve(page, { failed: ['figures'] });
    await page.goto('/pokyciai');
    await expect(page.locator('#person [role="alert"]')).toContainText('people-figures.json: HTTP 503');
    // The rest of the page is unharmed.
    await expect(page.locator('#results .row')).toHaveCount(3);
    await routeIndex(page, index);
    await page.locator('#person').getByRole('button', { name: 'Įkelti dar kartą' }).click();
    await expect(page.locator('#person h1')).toHaveText('Didžiausi pokyčiai');
  });

  test('the CSV button waits for the workplaces and the figures', async ({ page }) => {
    await serve(page, { delays: { workplaces: 700, figures: 700 } });
    await ready(page);
    const download = page.waitForEvent('download');
    await page.locator('#csvBtn').click();
    await expect(page.locator('#csvBtn')).toHaveText('kraunama…');
    expect((await download).suggestedFilename()).toBe('vrk-atranka.csv');
    await expect(page.locator('#csvBtn')).not.toHaveText('kraunama…');
  });

  test('comparing two people from the list fetches each', async ({ page }) => {
    await ready(page);
    await page.locator('#results .cmpbox').nth(0).check();
    await page.locator('#results .cmpbox').nth(1).check();
    await page.locator('#cmpGo').click();
    await expect(page.locator('#person h1')).toHaveText('Asmenų palyginimas');
    await expect(page.locator('#person table.cmp th').nth(1)).toContainText('Ona NAUJOJI');
    await expect(page.locator('#results .cmpbox:checked')).toHaveCount(2);
  });

  test('a file from another build is fetched again, not merged', async ({ page }) => {
    // A deploy between two requests: the first answer is the other build's,
    // which must never be merged into the tables on screen.
    const files = splitIndex(index);
    let requests = 0;
    await page.route(url => url.pathname === '/people-list.json', route => {
      if (!/v=b\d/.test(route.request().url())) return route.fallback();
      requests += 1;
      const body = requests === 1 ? { ...files.list, build: 'other', n: 'Kitas\nKitas\nKitas' } : files.list;
      return route.fulfill({ contentType: 'application/json', body: JSON.stringify(body) });
    });
    await ready(page);
    await page.locator('#search').fill('Jonas');
    await expect(page.locator('#results .row .nm')).toHaveText('Jonas BANDOMASIS');
    expect(requests).toBe(2);
  });

  test('a newer build on the server reloads the page once, not forever', async ({ page }) => {
    const files = splitIndex(index);
    let loads = 0;
    page.on('framenavigated', () => { loads += 1; });
    // Every list is a newer build than the tables ever become.
    await page.route(url => url.pathname === '/people-list.json', route =>
      route.fulfill({ contentType: 'application/json', body: JSON.stringify({ ...files.list, build: 'newer' }) }));
    let versions = 0;
    await page.route(url => url.pathname === '/people-version.json', route => {
      versions += 1;
      return route.fulfill({ contentType: 'application/json', body: JSON.stringify({ ...files.version, build: versions % 2 ? files.version.build : 'newer' }) });
    });
    await page.goto('/');
    await expect(page.locator('#listError')).toContainText('Sąrašo įkelti nepavyko.', { timeout: 10_000 });
    expect(loads).toBe(2);
  });

  test('nothing moves when the rows and the person arrive', async ({ page }) => {
    // Enough rows to fill the column, as the real list does.
    const many = Array.from({ length: 40 }, (_, i) => ({ ...people[2], pid: `eile-${i}`, k: `EILĖ ${i}|`, n: `Eilė ${i}` }));
    await serve(page, { delays: { tables: 400, list: 600, shards: 600 } }, { ...withReal, people: [...withReal.people, ...many] });
    await page.addInitScript(() => {
      window.shift = 0;
      new PerformanceObserver(list => { for (const entry of list.getEntries()) if (!entry.hadRecentInput) window.shift += entry.value; })
        .observe({ type: 'layout-shift', buffered: true });
    });
    for (const [path, drawn] of [['/', '#results .row'], ['/asmuo/p0a1d6eb067f0', '#person .phead h1']]) {
      await page.goto(path);
      await expect(page.locator(drawn).first()).toBeVisible();
      await page.waitForTimeout(300);
      // Below 0.1 is "good" on web.dev's scale; the page used to be at 0.6.
      expect(await page.evaluate(() => window.shift), path).toBeLessThan(0.1);
    }
  });

  test('the tab is named after what is on screen', async ({ page }) => {
    await ready(page);
    const site = await page.title();
    await page.locator('#results .row .rowmain').first().click();
    await expect(page).toHaveTitle('Ona NAUJOJI – Viešpirkiai');
    await selectView(page, 'aggBtn');
    await expect(page).toHaveTitle('2024 Seimas – rinkimų suvestinė – Viešpirkiai');
    await page.locator('#aggElection').selectOption('2020-seimo');
    await expect(page).toHaveTitle('2020 Seimas – rinkimų suvestinė – Viešpirkiai');
    await page.goBack();
    await expect(page).toHaveTitle('Ona NAUJOJI – Viešpirkiai');
    await page.goBack();
    await expect(page).toHaveTitle(site);
  });

  // The index here is made up, so the server knows no person or election:
  // tests/test_serve_dashboard.py has those.
  test('each page names its own address, and a shared one has a picture', async ({ page, request }) => {
    const SITE = 'https://vrk.viespirkiai.org';
    for (const path of ['/', '/mcp', '/iskelejai', '/suvestine', '/palyginti/a,b']) {
      const html = await (await request.get(path)).text();
      expect(html).toContain(`<link rel="canonical" href="${SITE}${path}">`);
      expect(html).toContain(`<meta property="og:url" content="${SITE}${path}">`);
      expect(html).toContain(`<meta property="og:image" content="${SITE}/branding/share.png">`);
    }
    expect((await request.get('/branding/share.png')).headers()['content-type']).toBe('image/png');
    // A phone would share it instead of the address in the bar.
    await ready(page);
    await expect(page.locator('link[rel="canonical"]')).toHaveCount(0);
  });
});
