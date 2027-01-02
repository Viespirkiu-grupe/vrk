# Person Dashboard

A browser over the corpus that joins every election a person has stood in: a
searchable people list, per-election answers, and a comparison table of how
selected fields changed across their elections.

The interface is in Lithuanian. Counts use `Intl.PluralRules("lt")` (1 asmuo,
2 asmenys, 11 asmenų, 21 asmuo), and numbers are formatted `lt-LT`, with a
decimal comma (3,4528 Lt/€).

## Run it

Prerequisites: Python 3.11+ and Node.js 22.12+. `frontend/` is an independent
npm project: a static Astro site with local fonts and bundled scripts. Its
build needs no corpus, and its output `frontend/dist/` is separate from the
root `dist/`, which holds data releases.

From the repository root:

```bash
python scripts/build_person_index.py   # requires data/; writes dashboard/people-*.json and people/
python scripts/build_web_portraits.py  # requires data/ + the index; writes portraits/, flags the index
cd frontend
npm ci
npm run build
npm run preview
```

Open <http://127.0.0.1:8791/>. `npm run preview` runs
`scripts/serve_dashboard.py`, the server production runs
([DEPLOY.md](DEPLOY.md)); `python3 scripts/serve_dashboard.py 8792` picks
another port. After a corpus change, rebuild the index, then the portraits.

For development, `cd frontend && npm run dev` starts Astro at
<http://127.0.0.1:4321/> and a data server on port 8793 (`VRK_DATA_PORT`).
Astro proxies the index, labels, concept map, records and portraits to it.
The dev server answers only `/` and `/mcp/` (with the slash, which the links
to `/mcp` leave out), so a reload on a view path is a 404; use
`npm run preview` to try direct links. Ctrl-C stops both.

To verify the frontend:

```bash
cd frontend
npm run check
npm run build
npx playwright install chromium        # once per machine
npm test
```

Browser tests run the built site against synthetic records, so they work on a
clean clone. `pytest` separately runs the domain and formatting regressions
against the client modules.

A missing corpus or index shows as a loading error, not an empty result. Get
the corpus from the release (see the README), then build the index.

## The server

`scripts/serve_dashboard.py` serves:

- the Astro build at `/`, and `frontend/dist/index.html` for each view path;
- the index and `field-labels.json` from `dashboard/`;
- `data/`, `portraits/` and, of `docs/`, only `concept-map.json`;
- `/mcp`: a POST is an AI assistant's ([MCP.md](MCP.md)), a browser gets
  `frontend/src/pages/mcp.astro`, the page that says how to connect one.

Everything else resolves inside the build, so no repository path is
reachable and there are no directory listings. It listens on 127.0.0.1:8791
and accepts loopback `Host` names only; `--bind`, `--allow-host` (or
`VRK_BIND`, `VRK_PORT`, `VRK_ALLOW_HOSTS`) open it to a public name. Every
response carries `nosniff`, a narrow CSP and `no-referrer`.

### URL layout

| Path | View |
|---|---|
| `/?q=…&rinkimai=…&partija=…&savivaldybe=…&apygarda=…&pareigos=…&rezultatas=…&tautybe=…` | front page (Kandidatai) with its search and filters; every key is optional |
| `/asmuo/<slug>-<pid>` | a person, e.g. `/asmuo/birute-vesaite-p7d185515b624` |
| `/palyginti/<pid>,<pid>,…` | comparison of the selected people |
| `/suvestine?rinkimai=…&zemelapis=…&rodyti=pokytis&turas=2&savivaldybe=…&sarasas=…` | Rinkimų suvestinė; every key is optional |
| `/iskelejai` | Iškėlėjai |
| `/apreptis` | Anketų aprėptis |
| `/pokyciai` | Didžiausi (deklaracijų) pokyčiai |
| `/partiju-keitimai` | Partijų keitimai |
| `/mcp` | how to connect an AI assistant; a page of its own, without the dashboard's script |

- `frontend/src/lib/routes.js` holds the slugs. A person resolves by pid
  alone; the name slug is decoration.
- A wrong or missing slug, a bare pid, an old `/#<pid>` hash, a `name|birth`
  key or a merged-away key is rewritten to the canonical path with
  `replaceState`. Clicks use `pushState`, so Back and Forward work.
- The server puts a person's or an election's own title, description, `og:` tags
  and canonical address in the page's head (`page_head` in
  `scripts/serve_dashboard.py`), for link previews and crawlers; the other views
  get only their address. A description names the elections, never what somebody
  declared or a conviction. `frontend/public/branding/share.png` is the picture
  of every page.
- A path naming nobody shows „Nuoroda … nieko neatitinka.“
- The election summary writes what the reader chooses into its query, in the
  same history entry (`frontend/src/lib/summary-address.js`). The query wins
  over the sidebar and the kept choice; a value nobody knows is ignored.
- The front page's address holds the search and the filters, in the same
  history entry; an unknown value is ignored. Beside another view the list
  keeps its filters, but they are not in that view's address.
- What is chosen in a view's own selects is kept in its history entry (`keepChoices`), so Back, Forward
  and a reload show the same figures.

| URL | File |
|---|---|
| `/`, `/_astro/*`, `/branding/*`, `/fonts/*` | `frontend/dist/` |
| `/people-{version,tables,list,workplaces,figures,list-order}.json`, `/people/<xx>.json`, `/field-labels.json` | `dashboard/` |
| `/data/<election>/<file>.json` | `data/` |
| `/portraits/<pid>.webp?v=<version>` | `portraits/` |
| `/docs/concept-map.json` | `docs/concept-map.json` |

The page fetches these by absolute URL. Only the view paths fall back to
`index.html`; a mistyped asset or data URL stays a 404. So is `/asmuo/` with a
person id nobody has; an id a merge has replaced still opens its person. A
browser gets `frontend/src/pages/404.astro` with the 404, anything else the
standard error. The server's
`ROUTE_PATHS`/`ROUTE_PREFIXES` must equal the page's list
(`tests/test_dashboard_ui.py` checks), so a new view is added in both.

### Caching

| URL | `Cache-Control` |
|---|---|
| `/_astro/*` | `public, max-age=31536000, immutable` (content-hashed names) |
| `/portraits/<pid>.webp?v=<version>` | `public, max-age=31536000, immutable` (`v` is the portrait set's hash) |
| `/people-<part>.json?v=<hash>`, `/people/<xx>.json?v=<hash>` | immutable **only while `<hash>` is the content hash of the file on disk** (or its first 8 digits), else `no-cache` |
| everything else | `no-cache` |

- `no-cache` keeps the copy but revalidates it; the page's fetches say the
  same. An unchanged file costs a 304.
- The server answers `If-Modified-Since` alone with 304 (Cloudflare drops
  the `ETag` when it recompresses), but only for the exact date the file has
  now: a file rolled back to an older one is sent again. `If-None-Match`
  decides when both are sent.
- The HTML has an `ETag` and no `Last-Modified`: it changes with the build and
  with the index its `Link` header names, and one date cannot show both.
- `HEAD` gets the headers of the same `GET`. A request with a body is refused
  (400) and its connection closed.
- Only 200 and 304 carry `Cache-Control`; a 404 is never immutable. Every
  compressible response carries `Vary: Accept-Encoding`.
- `build_person_index.py` writes `.br` (quality 11, needs `brotli`) and
  `.gz` (level 9) beside every index file, and `npm run build` writes `.br`
  beside the page, its scripts, styles and icons. The server sends the best
  one the client accepts, if it is not older than the file; anything else is
  gzipped on the fly into an mtime-keyed LRU.
- The HTML of a view names the index files that view reads in a
  `Link: …; rel=preload` header (`ROUTE_READS`, held to the page's `route()`
  by `tests/test_dashboard_ui.py`), so the browser fetches them alongside the
  script instead of after it.

`tests/test_serve_dashboard.py` holds all of this. The Cloudflare rule is in
[DEPLOY.md](DEPLOY.md).

## The index files

Written to `dashboard/` by `scripts/person_index_files.py` (sizes from the
2026-10-24 index):

| File | Holds | Raw | brotli |
|---|---|---|---|
| `people-version.json` | `build`, and the content hash of every other file (blake2s; 16 hex digits, 8 for a shard) | 4 KB | 1 KB |
| `people-tables.json` | every top-level table but `campaigns`, and `first`, the list's 300 opening rows | 106 KB | 22 KB |
| `people-list.json` | per person `n`, `b`, `ph`, `ak`; per candidacy election, nominator, outcome, place, office, nationality | 3.9 MB | 0.7 MB |
| `people-workplaces.json` | per candidacy `wp` | 4.6 MB | 0.7 MB |
| `people-figures.json` | `campaigns`; per candidacy `m`, `lt`, `ds`, `me`, `vg`, `ed`, `v`, `cv`, `ck` | 4.4 MB | 1.0 MB |
| `people-list-order.json` | per candidacy `lp`, `pp`, `lk`, `ls`: the places on the party's list ([below](#how-voters-changed-the-lists)) | 1.0 MB | 0.2 MB |
| `people/<xx>.json` | everything about the people whose pid starts `p<xx>`, and their campaigns | 256 × 126 KB | 256 × 27 KB |

What a view fetches, besides the version and the tables:

| View | Files |
|---|---|
| front page | the list, after the opening rows are drawn |
| a person, a comparison | one shard per person; the list once the reader turns to it |
| search | the list, then the workplaces |
| `/suvestine` | the list and the figures; then the list order, for an election with lists, and the two map files, for one from 2016 |
| `/iskelejai`, `/pokyciai` | the list and the figures |
| `/partiju-keitimai` | the list |
| `/apreptis` | nothing more until the reader turns to the list |
| ⬇ CSV | the list, the workplaces and the figures |

A person, a comparison and `/apreptis` also read `docs/concept-map.json` and
`dashboard/field-labels.json`.

- The list, workplaces, figures and list order are columnar: one array per field, over
  every candidacy in list order, `len` saying how many each person has.
  Fields few candidacies fill are `[gaps, values]`. The decoder is
  `frontend/src/lib/people.js`.
- `ei` indexes `elections`; `pi` indexes the sorted keys of `parties`.
- The natural key `k` is not sent: the page rebuilds it as
  `n.toUpperCase() + "|" + (b || "")`, and `kn` carries it where that would
  be wrong. Nor is the pid, which the page hashes from `k`
  (`frontend/src/lib/pid.js`).
- Every hashed file but the shards carries the same `build`. A page holding
  files from two builds re-reads the version file and reloads once. With a
  search, a filter or people ticked it offers the reload instead, and what
  needed the file says so.

What waits for a file says „kraunama…“ until it lands. Python reads the
joined index with `person_index_files.load_index()`; `join_index` over the
tables and shards of `split_index(x)` is `x`, byte for byte.

## Identity: how candidacies become persons

VRK publishes no cross-election person id, so a person is **normalized name +
birth key**:

- Names are NFC-normalized, uppercased and whitespace-collapsed. Diacritics
  stay in the key (ŠIMONYTĖ ≠ SIMONYTE) and are folded only in search.
- The birth key is the birth date; records with only a year (the 1996–1999
  Seimas archive) use `~year`, and records with neither use `?`.
- The pair never collides within one election, and 1,849 names are shared by
  distinct birth keys (real namesakes).
- The join yields 60,568 persons, 23,204 of them in more than one election.

**The pid.** `p` + 12 hex digits of blake2s over the natural key, derived for
a merged person from the fragment with the earliest candidacy. It survives
rebuilds. Old `name|birth` links and merged-away keys (in `ak`) still resolve.

**Splits are healed by hand.** `scripts/find_identity_merge_candidates.py`
lists plausible splits, each under its own label:

- `strong`, `given-name`: a surname kept beside a new one, a key shorter than
  a birth date (`NAME|?`, `NAME|~YYYY`), two spellings of a given name.
- `married-form`: one birth date, one given name, one surname stem under two
  women's endings (-ienė, -ė, -ytė, the Russian -a and -aja).
- `respelled`: one birth date and one name in two spellings (Tomaševski,
  Tomaszewski), or within two letters of it.
- `near-date`: one name and two birth dates a slip apart: one digit, two
  digits swapped, or one day (31 March for 1 April).

Two facts rule a pair out: both halves in one election (nobody is on a ballot
twice), or one half a minor at an election the other contested. A pair a
letter or a digit off is listed only when a fact other than the party agrees.

Under each pair the script prints both halves' birthplace, education, spouse,
children, workplace, municipality, party, elections and wins, and which of
them agree. Everything else is `weak` and only in the CSV, most agreements
first: 385 weak pairs agree on three facts or more, mostly women whose
surname changed whole at marriage. Nobody has reviewed those yet.

Decisions go in `scraper/person_overrides.json`, one entry per pair with its
evidence: `merge` folds the fragments (old keys land in `ak`), `distinct`
records two people. The builder fails if any override key stops matching.

## What the page offers

- **Info line** on the front page: people, candidacies, people in two or more
  elections, and `duomenys <date>`, the day the newest record was parsed. Its
  tooltip has both times in full. No git commit is shown; `parserCommit` is in
  the records' `provenance` ([OUTPUT_SCHEMA.md](OUTPUT_SCHEMA.md#provenance)).
- **Search and facets**, answered from the list file and, for workplaces, the
  workplaces file: free text over names, party names and workplace; selects for election, nominator, municipality,
  constituency, office, outcome and declared nationality. A person matches
  when one candidacy passes every active filter.
- **Election picker:** terms, newest first. Picking a general election
  (`2016 Seimas (visa kadencija)`) includes its by-elections; each
  by-election is also pickable alone.
- **Nominator picker:** a lineage is a group whose `… ir pirmtakai` row
  matches all of it; a party that ran in coalitions gets a
  `… su koalicijomis` row. Order (`partyOrder` in
  `frontend/src/lib/parties.js`): most distinct people elected, a lineage
  counting each person once, then people who ran, then name; nominators that
  elected nobody follow alphabetically, *Išsikėlė pats* last.
- **⬇ CSV** exports the whole selection: `;`-separated, BOM-prefixed, decimal
  commas, an apostrophe before a cell starting with `= + - @ TAB CR`, and
  `rinkimu_pavadinimas` beside `rinkimai`.
- **Palyginti** compares checked people side by side, each cell the newest
  answer tagged with its election.
- **Votes over the years:** a closed row on a person's page and on a
  comparison ([below](#votes-over-the-years)).
- **📊 Rinkimų suvestinė** summarizes one election: party mix, votes,
  campaign finance, nationality, education, money medians, each figure with
  its denominator. **🏛 Iškėlėjai** is the same per nominator. **▦ Aprėptis**
  is the concept × election grid. **📈 Didžiausi pokyčiai** ranks
  first-to-last declared money changes.
- **The election map:** results per municipality, a part of the election
  summary from 2016 ([below](#the-election-map)).
- **How voters changed the lists:** a part of the election summary
  ([below](#how-voters-changed-the-lists)).
- *Rinkimų suvestinė* and *Didžiausi pokyčiai* apply every active facet and
  name them above their figures; *Iškėlėjai* applies all but the election and
  has a nominator picker of its own; *Partijų keitimai* and *Anketų aprėptis*
  cover everybody and say so.
- Lists and cards show the newest elections first; charts stay chronological.

Display rules:

- A failed record load shows a banner saying the empty cells are not answers.
- When the list does not load, a line under the count says so and offers
  another try; under a search or a filter the opening rows go, because they
  are not its answer.
- A wide table keeps its first column in sight when scrolled sideways, a
  ranking its second, the name.
- A cell whose concept the election never asked is dimmed („form never
  asked“), apart from an unanswered question.
- Charts scale to `ceil(max/tick) * tick` and fit their pane down to 52 px a
  column, then scroll, opening on the latest election.
- Under 900 px the document scrolls and the filters fold behind **Filtrai**.
- Bare URLs render as links (`rel="noopener noreferrer"`).
- An election card opens with a link to the record's
  `source.candidateSourceUrl`, if that is an http(s) address on vrk.lt. All
  113,073 records have one (2026-12-28), and `vrkPageLink` names it for the
  page behind it: *Anketa* (94,565), *Kandidato duomenys* (18,486; 1996–2000)
  or *Kandidatų sąrašas* (22; the presidential elections of 2002 and 2004,
  which have one page for all candidates).
- Result rows are a link plus a checkbox; Space ticks the box, Enter opens
  the person. After a move inside the page the pane takes the focus and a
  `role="status"` region announces the view; at the address the page was
  opened at it does not, and a skip link leads to it. Search is debounced 120 ms.
- Each render carries a `renderToken`, so a slow load cannot draw over a
  later view.

**Labels.** `labelFor` tries the record sections, the concept map's
`label-lt`, the map's path segments, `dashboard/field-labels.json`, then
`deslug`. Each entry in the labels file states its proof, which
`tests/test_dashboard_field_labels.py` checks:

- `printed` — VRK's string, with `slugify(label) == key`;
- `header` — the column heading VRK prints above the value;
- `restored` — the key's own words with diacritics restored;
- `structural` — a key the parsers invented, from an enumerated list.

A key whose de-slugged form is already right needs no entry. The file is not
fatal: without it the page de-slugs.

## The comparison table

`CONCEPT_ROWS` in the page names concepts from `docs/concept-map.json`, which
supplies the labels and per-election paths. The JS resolver mirrors
`field_coverage.concept_value`; `tests/test_dashboard_concept_rows.py` holds
the two together. Rows split across page eras chain concepts
(`einamos-pareigos` falls back to `pagrindine-darboviete`). To add a row, add
a concept id to `CONCEPT_ROWS`; for a new concept, map it in the concept map
and run `field_coverage.py --update-baseline`. An entry may carry a
`(value, record, candidacy) => string` formatter.

The derived *Pareiškimai* row lists only the statutory declarations whose
answer departs from the usual one (the concept map's `iprastas-atsakymas`,
also read by `scraper/shared/pareiskimai.py`), else
`Įprasti atsakymai (N klausimų)`, else `Neklausta`. Spouse's and children's
names and the address are left out on purpose.

### Per-candidacy fields

| Field | Meaning |
|---|---|
| `w` | elected: `true`, `false`, or absent where VRK published no results (the five 2000-kovo-19 municipalities). From `kandidatura(record, kind)["isrinktas"]` |
| `r` | offices of a council-and-mayor ballot: `m` mayor alone, `tm` council and mayor; absent for a council run |
| `wt`, `wm` | on a `tm` candidacy, the council seat's and the mayoralty's own outcomes |
| `p` / `pi` | nominator id from `scraper/parties.json`; absent on presidential elections whose pages name none |
| `sv` | index into `municipalities` (62 official names); `municipalityCounties` parallel, `counties` the filter's order |
| `ap` | index into `constituencies` (one name across label eras; a name reused for a different place is one entry per era, e.g. *Dainavos (iki 2016)*); `constituencyCounties` and `constituencyGroups` parallel |
| `v` | preference votes on the list |
| `cv` | votes in the single-winner race's last contested round |
| `wp` | workplace/position, via `einamos-pareigos`/`pagrindine-darboviete` |
| `ed` | education rank on `scraper/shared/education.py`'s 13-tier ordinal; `educationLevels` holds the labels |
| `m` | money series, in `MONEY_FIELDS` order |
| `lt` | the declaration was in litas and has been converted |
| `ds` | the income figure is the employment row, not a declared total |
| `me` | the indexes into `m` whose figure another one of the same form contradicts (33 candidacies, reviewed in `scraper/shared/source_errors.py`); the amount stays as printed |
| `vg` | a resident's own asset declaration, without the spouse's assets (`deklaracijos-apimtis` is `gyventojo`; in 2002–2003 it includes minor children's). Absent where it is the family's, where the page does not say (1996–2000, whose forms cover the declarant and minor children, and a few later records), and from 2008 on, when one heading serves both; absent too where no amount in `m` is declared |
| `ck` | index into `campaigns` (`{k, d, n}`: campaignKey, donations in euro, candidacies sharing it) |
| `tb` | index into `nationalities` (45 groups; an unclaimed spelling fails the build) |
| `c` | record ids |

Everything comes from the shared resolvers: `kandidatura()`,
`issilavinimas()`, `field_coverage.concept_value()`,
`scraper/shared/kampanija.py`, `scraper/shared/tautybe.py`,
`scraper/shared/apygardos.py`. `scraper/constituency_counties.json` is built
from VRK's precinct lists by `scripts/build_constituency_counties.py`.

Top-level tables: `elections`, `parties` (`{n, t, f, pr, nr}`), `campaigns`,
`municipalities`, `constituencies`, `nationalities`, `educationLevels`,
`coverage` (the Aprėptis matrix: filled count per concept per election,
`null` where the form never asks) and `portraits` (`{v, n}`).

- **Outcome.** The page shows `laimėta: N` and `be rezultatų duomenų: M`
  apart, and the outcome facet offers all three states. *Meras* + *tik
  išrinkti* means mayors elected, not council seats.
- **Campaign money** is per campaign, not per candidate: a party's campaign
  covers its whole list. Every figure carries its count
  (`… — visa kampanija, bendra 105 kandidatavimams`), and the CSV adds
  `kampanijos_aukos_eur` beside `kampanijos_kandidatavimu`.
- **Amounts** are printed as declared, in euro. What makes two of them
  incomparable is said beside them: income is after tax in the forms before
  2004 and before tax later; the assets of a `vg` declaration leave the
  spouse's out; a `me` figure contradicts another one of the same form, so it is
  marked and kept out of the ranking and the chart's scale. The CSV says the same in
  `pajamos_atskaicius_mokescius`, `deklaracija_be_sutuoktinio` and
  `priestaringa_suma`.
- **Search** wants every word, in any order, among a person's names (former
  ones too), birth date, nominators and workplaces. People with the words
  side by side come first.
- **Votes** show inside the opened election card, not its header. An
  election without votes says so in the summary.

### Nominator labels

`n` comes from `scraper/shared/parties.py::display_name`:

1. the registry's `shortName`, if any;
2. for a coalition named only by its members, their labels joined with ` + `
   (`LLRA-KŠS + Rusų aljansas`);
3. for another coalition with a quoted brand, the first brand
   (`„Valdemaro Tomaševskio blokas“`);
4. else the name.

`f` is the full name whenever `n` differs, shown on hover. A coalition gets a
muted `koalicija` before its label unless the label says so; the CSV omits
it. `pr` lists predecessors (lineages), `nr` a coalition's member ids. The
comparison's *Iškėlė / sąrašas* row shows the raw per-election string.

## The election map

„Rezultatai žemėlapyje“ on the election summary (issue #234): the share of one
party list, or one candidate for president, in each of the 60 municipalities,
and the change since the last election of the same kind.

- **Elections:** the general ones from 2016, nine so far (`hasMap` in
  `frontend/src/lib/election-map.js`).
- **Files:** `municipality-votes.json` and `municipality-map.json` in
  `frontend/src/data/`, made by `scripts/build_election_map.py`. They are part
  of the build and of `/_astro/`, not of the index, so a new corpus does not
  touch them. [ADDING_AN_ELECTION.md](ADDING_AN_ELECTION.md) says how to add an
  election.
- **Shares** are of the valid ballots, votes abroad included in the national
  one. VRK also prints a share of everyone who voted.
- **Change** needs the same list both times. The script decides that and says
  why not (`was`); the page then disables „Pokytis“ and gives the reason. A
  list compared with its predecessors names them. Councils have no change:
  parties skip too many municipalities.
- **Councils:** a list has a map if it stood in at least 10 municipalities. The
  rest show in the table of a chosen municipality. Hatched means the list did
  not stand.
- **Address:** `zemelapis` is a party id or a candidate's name slug, `rodyti`
  is `pokytis` or absent, `turas` is `2` or absent. `savivaldybe` is one choice
  for the whole page: on a council election the part below reads it too, and
  with a `sarasas` in the address the table beside the map then stays the whole
  country's.
- **The table beside the map** is the chosen municipality's, or the whole
  country's, so nothing moves when one is picked. Where the section is too
  narrow for two columns, only a municipality's shows.
- **Votes abroad** are in no municipality, whatever constituency VRK files them
  under. They are the globe on the map, the last choice of the select
  (`savivaldybe=uzsienyje`) and the last row of the table, and are part of the
  national figures. Councils have none.
- **Colours** are `--map-*` in `tokens.css`: six steps of blue for a share, and
  orange, grey and blue for a loss, no change and a gain. Red and green would
  judge the result and are hard to tell apart for colour-blind readers. Each
  theme has its own steps. One scale per election; the runoff and a president's
  change have their own. The legend always shows the whole scale, also the
  steps a map does not reach.
- **Shapes** are simplified a lot (`TOLERANCE` in the script), and borders are
  gaps in the background's colour, not lines. Neringa, too thin for one, has none.
- For the pointer there is the map, and for everybody the select and the
  table „Visos savivaldybės lentelėje“.
- The two presidential elections have no „Balsai“ part: the map says it all.

## How voters changed the lists

A party hands its list in in one order, preference votes put it into another,
and the list's seats follow that one. The election summary shows both (issue
#231): one list at a time, as a chart and a table in the election map's
colours, with how many of its people were elected because of the voters.

- **The rule** is in `scraper/shared/saraso_vietos.py`. As many seats as the
  list won are given out again by the party's order. Whoever won a
  constituency or the mayor's office is left out: they need no list seat.
- **`ls`** is its answer for one candidacy: `0` no seat in either order, `1`
  a seat in both, `2` a seat because of the voters, `3` a seat only in the
  party's order, `4` not compared. A list has as many `2`s as `3`s. It is
  absent where the list won nothing or the person has no final place, having
  been struck off the list.
- **`4`** is somebody passed over, or seated later in another member's place.
  There are three, each looked up (`REVIEWED_LEFT_OUT`); the index build
  reports a new one and exits non-zero.
- `lp` is the party's place, `pp` the final one, and `lk` whose list it was,
  where that is not the nominator `p`: a member of a coalition.
- **The final order is VRK's**, never rebuilt from the votes. In the 2000
  Seimas election the two differ, and 8 seats would move.
- **Elections:** the general ones with lists, from 2000; not before, when
  there was no such order, and not by-elections. Five councils of 2000 have no
  results at VRK and are not offered. The June 2015 repeats have their own.
- **One list with the map:** a list picked in either part shows in both. The
  address has `zemelapis` when it was picked on the map and `sarasas` when it was
  picked here, and then opens at this part. Unasked, both show the map's default,
  or this part the largest list where that one won nothing. A picked list without
  a seat says so; a council's local list has no map, and the map stays, its
  party then in `zemelapis`. The lists do not wait for the map's file; they are
  drawn again when it comes.
- `frontend/src/lib/list-order.js` draws the section, and the line with both
  places on an election card, which links to the list. The sidebar's filters
  do not narrow the section, except that its municipality picks the council;
  the section says so.
- Its file loads after the summary. If that fails, the message stands in the
  section's place and the rest of the page works.

## Votes over the years

`frontend/src/lib/votes.js` decides which results share a line, and
`votes-chart.js` draws them, on the frame the money chart uses
(`chartFrame` in `chart.js`). A person's page and a comparison take the votes
from the records they load anyway.

| Line | Elections | Votes | Share of |
|---|---|---|---|
| `Seimas` | general, from 2000 | preference votes | the list's voters |
| `Europos Parlamentas` | all | preference votes | the list's voters |
| `Taryba: <municipality>` | councils of that municipality, from 2000 | preference votes | the list's voters |
| `Prezidentas` | all | first round | valid ballots |

- **Two results make a line.** Without one there is no row. In a comparison
  one result per person is enough, but two people must have one.
- **By-elections stay out**, with one exception: in Trakai and Šilutė the
  repeat of June 2015 stands in for the void vote of March, also for people
  who did not stand again (`REPEATED_COUNCILS`; no record says so).
- **1996 stays out:** its list votes were marks for and against.
- **Presidents:** round one, read from the record. The index's `cv` is the
  last round.
- **A missing result is a gap**, never a zero, and the table says why:
  `nekandidatavo`, `kandidatavo kitur` (another municipality), `kandidatavo ne
  sąraše` (only in a constituency, for mayor or on their own), `balsai
  nepaskelbti`, `įrašas neįkeltas`. A record without a list total is of
  somebody who stood on no list. The line is dashed across a gap.
- **A hollow point** is a party switch since the previous result of the same
  line, by the test of `partySwitches`: a rename or a coalition with the
  person's own party is none. A result without a party in the data
  (presidents before 2024) marks nothing.
- The closed row shows the line with the most results, the newest if tied,
  and names the last result and the best one.
- A comparison draws the first three people who have a result on the line,
  says how many have one, and names those who have none.
- With a record that failed to load, the closed row names that election
  instead of a best result, and there is no sentence about the largest change.
- Votes VRK never published stay on the line as a gap, also at its end, and
  the best result is then `geriausias iš paskelbtų`.

On the 2026-12-30 corpus 19,581 people have a row, among them 535 of the 633
ever elected to the Seimas, the European Parliament or as president.

## Photos

The page shows one **web portrait** per person, built by
`scripts/build_web_portraits.py` from the `data/*/photos/` sidecars:

- **Source:** the newest candidacy with a decodable sidecar.
- **Shape:** EXIF orientation applied, transparency on white, sRGB, cropped
  3:4 from the top, 192×256.
- **Encoding:** WebP q75, method 6, with no EXIF, XMP or ICC.
- **Output:** `portraits/<pid>.webp` (gitignored) and
  `portraits/manifest.json`, which makes re-runs incremental.

On the 2026-10-24 corpus: 19,402 portraits for 60,568 people, 75.3 MB, 3.8 KB
on average.

Both scripts stamp `ph: 1` on people with a portrait and the top-level
`portraits: {v, n}` (set hash and count). The page asks for
`/portraits/<pid>.webp?v=<version>` only when `ph` is set, and inserts the
image only once it decodes.

## Money

**Currency.** 1996–2015 declarations are in litas (`valiuta: "Lt"`); 2016 on
in euro. The index builder (`money_of`) and the page's `moneyEUR`,
`moneyCell` and `incomeCell` convert at 3.4528 Lt/€, so every figure shown is
euro, with no marker. The records keep the litas as published; the index
flags `lt` on a converted candidacy. That is 79,098 of 112,218 records with
a declaration block.

**Assets.** The first three chart series are the keys every election from
2007 declares. The fourth, **Turtas ir piniginės lėšos (metų pabaigoje)**, is
the 1996–1997 form's single summed figure: a different measure, so its own
series and row. The comparison table adds three archive-only rows: start of
year, acquired during the year, and **Gautos pajamos (darbo santykiai)**.

**Income** resolves through `deklaruotos-pajamos`
(`scraper/shared/deklaracijos.py`, mirrored as `declaredIncome()`), which
falls back to the employment row where the archive total is refused. The
table appends "(darbo santykiai)", the chart marks the cell `*`, and the index
sets `ds`.

`MONEY_SERIES` in the page and `MONEY_FIELDS` in
`scripts/build_person_index.py` must stay in the same order: `m` follows
`MONEY_FIELDS`, and the movers picker indexes it by position.

## Election names and terms

`scraper/elections.json` is the one election registry; the index copies its
entries, so the frontend holds no election list. A scraped `data/<id>/`
without an entry makes the builder exit non-zero and
`tests/test_elections_registry.py` fail. Same-day elections keep the file's
order.

- **`shortName`** — `YYYY <Institucija>` for a general election, `YYYY-MM
  <Institucija>` otherwise (Seimas, Savivaldybės, Prezidentas, EP, Merai); the
  day is added only to break a collision (`2015-06-07 Savivaldybės`). At most
  24 characters.
- **`name`** — VRK's heading form: the date in words (`2019 m. kovo 3 d.`),
  `nauji` or `pakartotiniai` when not a general, the body phrase, and for a
  Seimas by-election its constituencies.
- **`parent`** — on a by-election, repeat or re-vote, the general election
  whose term it fills: the latest earlier general of the same family, `mero`
  folding into `savivaldybiu`. Absent on a general. `vrk.sqlite` carries it,
  so `COALESCE(parent, id)` is the term key.
- **`note`** — optional: one Lithuanian sentence for an election whose figures
  mislead without it. Only the 1996 Seimas has one.

Ids are frozen. New ones follow
[ADDING_AN_ELECTION.md](ADDING_AN_ELECTION.md); the registry test pins every
rule.

## Files

- `scraper/elections.json` — the election registry.
- `scraper/person_overrides.json` — identity decisions with evidence.
- `docs/concept-map.json` — concepts → per-election paths;
  `scripts/field_coverage.py` gates it.
- `dashboard/field-labels.json` — label overrides with their proofs.
- `scripts/build_person_index.py` — builds the index and its `.br`/`.gz`
  copies (gitignored), applies overrides, assigns pids, prints audit counts.
- `scripts/build_web_portraits.py` — builds `portraits/` and stamps `ph`.
- `scripts/serve_dashboard.py` — the server.
- `scripts/find_identity_merge_candidates.py` — lists undecided splits with
  their evidence; writes `dashboard/merge-review.csv` (gitignored; it holds
  spouses' and children's names, and the server does not serve it).
- `frontend/src/pages/`, `layouts/`, `components/` — the Astro page and shell.
- `frontend/src/styles/` — tokens and responsive styles.
- `frontend/src/scripts/`, `lib/` — interactions and domain helpers.
- `frontend/tests/` — browser tests on synthetic data.

Tests: `test_person_index.py`, `test_person_index_files.py`,
`test_identity_merge_review.py`, `test_elections_registry.py`,
`test_serve_dashboard.py`, `test_web_portraits.py`,
`test_dashboard_ui.py`, `test_dashboard_votes.py`, `test_saraso_vietos.py`, `test_election_map.py`,
`test_election_map_page.py`,
`test_dashboard_money_rendering.py`,
`test_dashboard_field_labels.py`, `test_dashboard_concept_rows.py`,
`test_pareiskimai.py`, `test_tautybe.py`.
