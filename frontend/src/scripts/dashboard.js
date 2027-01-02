import { fold, PLURAL, plural, fmtInt, capitalize, deslug, csvField, csvMoney, median, pct, fmtEUR } from "../lib/format.js";
import { recordFile, resolvePath, ROOT_SECTIONS, isFilledValue, walkValue } from "../lib/records.js";
import { partyTypeWord, partyText, partyTitle, partyCoalitions, partyOrder } from "../lib/parties.js";
import { DECLARATION_SCOPES, readableDeclaration, MONEY_SERIES, parseMoney, LITAS_PER_EURO, declaredInLitas, INCOME_PATH, EMPLOYMENT_INCOME_PATH, declaredIncome, incomeIsEmploymentOnly, moneyEUR } from "../lib/finance.js";
import { collapseRuns, electionKinds, nominatorRuns, runYears, organisationRoots, partySwitches } from "../lib/nominators.js";
import { VIEW_PATHS, SITE_TITLE, nameSlug, personPath, comparePath, parsePath, resolvePersonKey, isRoutableClick } from "../lib/routes.js";
import { attachTooltip, closeTooltip } from "../lib/tooltip.js";
import { personPid, pidIn } from "../lib/pid.js";
import { decodeList, decodeFirst, addWorkplaces, addFigures, addListOrder } from "../lib/people.js";
import { once, fetchJson, openIndex } from "../lib/index-files.js";
import { svgNode, chartFrame } from "../lib/chart.js";
import { constituencyRounds, voteSeries, voteComparison, voteSummary } from "../lib/votes.js";
import { votesRow } from "../lib/votes-chart.js";
import { SUMMARY_PATH, readSummary, summaryPath } from "../lib/summary-address.js";
import { listOrderSection, hasPlaces, withoutPlaces, placesLine } from "../lib/list-order.js";
import { electionMapSection, hasMap } from "../lib/election-map.js";
// As addresses and not as modules: a module that failed to load is not asked
// for again.
import mapUrl from "../data/municipality-map.json?url";
import mapVotesUrl from "../data/municipality-votes.json?url";

// Election names come from the index, which copies them from the one
// registry (scraper/elections.json). No election list lives in this file:
// three hand-maintained copies is what let 2011-vasario-27-savivaldybiu and
// six others ship as raw slugs (issue #63). An id the registry does not know
// falls back to itself, and the builder reports it.
let ELECTIONS = new Map();

const electionName = (id) => (ELECTIONS.get(id) || {}).name || id;
const electionShortName = (id) => (ELECTIONS.get(id) || {}).shortName || id;
// The general election whose term a by-election, repeat or re-vote fills --
// the registry's `parent` (issue #122); a general election has none.
const electionParent = (id) => (ELECTIONS.get(id) || {}).parent || null;
// Selecting an election means its term: the general itself and every
// seat-fill grouped under it. Matching the id alone made "2016 Seimas"
// exclude the 2017-2019 by-elections of that same Seimas, and nobody wants
// one seat-fill on its own -- though each stays pickable from its group.
const inElection = (e, id) => e.id === id || electionParent(e.id) === id;

// A nominator's lineage (issue #123): the index's parties table carries
// `pr`, the registry's `predecessors` -- the organisations an entry
// continues, by a merger under a new name (TS-LKD from Tėvynės sąjunga and
// LKD), a change of legal form (the Vieningas Kaunas party from its
// committee from its 2011 independents' coalition), a registration taken
// over, or a re-brand that kept a third of its candidates. The links form a
// forest, so an entry has at most one successor and one root; the party
// facet offers each root once more as "<name> ir pirmtakai", and that row
// matches the whole lineage where the plain row matches the one nominator.
// A party that ran on joint lists (issue #189, the coalitions' "nr") gets a
// "su koalicijomis" row the same way: itself plus those coalitions, which
// stay their own nominators everywhere else.
const PARTY_LINEAGE_PREFIX = "+";
const PARTY_COALITIONS_PREFIX = "&";
let PARTY_SETS = new Map();
const inParty = (e, value) => PARTY_SETS.has(value) ? PARTY_SETS.get(value).has(e.p) : e.p === value;

// Render a declared figure the way the assets pane does: litas converted at
// the changeover rate and formatted as euro. Without this the compare table
// printed the stored number raw, so a 2008 income sat next to a 2024 one
// 3.4528x too large and unlabelled -- half the corpus declares in litas.
// A function declaration, so CONCEPT_ROWS below can reference it.
function moneyCell(value, record) {
  const n = parseMoney(value);
  if (n == null) return null;
  return fmtEUR(declaredInLitas(record) ? n / LITAS_PER_EURO : n);
}

//: The forms filed for elections before 2004 state income after tax, and
//: every later one before it („Gauta pajamų (be mokesčių) suma“, then „Gautų
//: pajamų suma“; scraper/shared/deklaracijos.py). The figures are shown as
//: declared, so whatever sets them side by side says which is which.
const incomeIsNet = (id) => ((ELECTIONS.get(id) || {}).date || "9") < "2004";
const NET_INCOME_NOTE = "Iki 2004\u00a0m. rinkimų pajamos deklaruotos atskaičius mokesčius (2002\u00a0m. šeimos deklaracijose — "
  + "kartu su sutuoktinio), vėliau — prieš mokesčius, todėl tiesiogiai nepalyginamos.";

//: A figure that another one of the same form contradicts (`me` in the index:
//: 334 million litas of income beside 11 thousand of wages). It is printed as
//: published, marked, and left out of whatever ranks or scales. The note does
//: not call it the wrong one: the form does not always say which of them is.
const isContradicted = (e, series) => (e.me || []).includes(series);
const CONTRADICTED_NOTE = "prieštarauja kitai tos pačios deklaracijos sumai";
//: The comparison rows that print a figure of MONEY_SERIES, in its order.
const SERIES_CONCEPTS = ["privalomas-registruoti-turtas", "pinigines-lesos", "gautos-pajamos", "turtas-ir-pinigines-lesos"];

//: A resident's declaration and not a family's (`vg`: a third of 2002, most of
//: 2007, some of 2004) beside one that may be either. Only the assets differ:
//: the income return is a person's own in every form since 2004, and
//: NET_INCOME_NOTE covers the 2002 family's.
const SCOPE_NOTE = "„Be sutuoktinio“ — gyventojo, ne šeimos deklaracija: sutuoktinio turto joje nėra. Kitos gali apimti ir šeimos turtą, "
  + "todėl skirtumas tarp jų nebūtinai yra paties asmens turto pokytis.";

function conceptCell(row, value, record, e) {
  const shown = row.format ? row.format(value, record, e) : compactValue(value);
  return shown != null && isContradicted(e, SERIES_CONCEPTS.indexOf(row.concept)) ? `${shown} (${CONTRADICTED_NOTE})` : shown;
}

// The income row resolves through the `deklaruotos-pajamos` concept, so the
// 1996-2000 records whose declared total the page contradicts show the
// employment row they do publish, said in so many words rather than left
// blank. See declaredIncome() in lib/finance.js.
function incomeCell(value, record, candidacy) {
  const income = declaredIncome(record.normalized || {});
  if (income.value == null) return null;
  const shown = fmtEUR(declaredInLitas(record) ? income.value / LITAS_PER_EURO : income.value);
  const notes = [
    income.employmentOnly && "darbo santykiai",
    candidacy && incomeIsNet(candidacy.id) && "atskaičius mokesčius",
  ].filter(Boolean);
  return notes.length ? `${shown} (${notes.join(", ")})` : shown;
}

// Education is an object -- {aprasas, irasai:[{issilavinimas,
// mokymo-istaigos-pavadinimas, specialybe, baigimo-metai}]} -- so the generic
// compactValue() rendered it as "irasai: issilavinimas: Aukštasis;
// mokymo-istaigos-pavadinimas: ..." across every column. One line per entry
// reads as what it is. (The 1997 municipal archive published a bare level
// string and is reshaped into this same object by
// scripts/reshape_1997_education.py, so there is one shape to render.)
//
// The concept map hands this cell two shapes, not one: `issilavinimas` maps
// to the object (`anketa.issilavinimas`) on the 1996-2002 elections and to
// the entry ARRAY (`….issilavinimas.irasai`) on the 43 others -- the fill
// gate measures the entries, not the container. Reading `value.irasai` off
// an array gave null, and the row rendered an em dash for 69,726
// candidacies whose records carry an education (issue #131).
function educationCell(value) {
  if (value == null || value === "") return null;
  if (typeof value !== "object") return String(value);
  const entries = Array.isArray(value) ? value : (value.irasai || []);
  const lines = entries.map((entry) => {
    // 2004-ep spells the institution key from its own column heading
    // ("Mokyklos įstaigos pavadinimas") on 360 of its 361 entries; reading
    // only the corpus-wide spelling rendered those institutions blank.
    const institution = entry["mokymo-istaigos-pavadinimas"] || entry["mokyklos-istaigos-pavadinimas"];
    const where = [institution, entry["specialybe"]].filter(Boolean).join(", ");
    const year = entry["baigimo-metai"] ? ` (${entry["baigimo-metai"]})` : "";
    return [entry.issilavinimas, where && `${where}${year}`].filter(Boolean).join(" — ")
        || (year ? year.trim() : "");
  }).filter(Boolean);
  if (!Array.isArray(value) && value.aprasas) lines.unshift(value.aprasas);
  return lines.length ? lines.join("\n") : null;
}

// The 2020-era biography's work-history table (`biografija.darbo-patirtis`,
// 17,666 records across 11 elections) -- one line per job, newest first as
// published. compactValue() would dump its raw keys.
function workHistoryCell(value) {
  if (value == null || value === "") return null;
  if (typeof value !== "object") return String(value);
  const lines = (value.irasai || []).map((entry) => {
    const span = [entry["darbo-pradzia"], entry["darbo-pabaiga"]].filter(Boolean).join("–");
    const what = [entry["darboviete"], entry["pareigos"]].filter(Boolean).join(", ");
    return [span, what].filter(Boolean).join(" — ");
  }).filter(Boolean);
  if (value.aprasas) lines.unshift(value.aprasas);
  return lines.length ? lines.join("\n") : null;
}

// A field that is a plain string in some eras and {id, number, name} in
// others -- `savivaldybe` and the 2019/2023 party list (issue #93's type
// split). Mirrors scraper/shared/kandidatura.py::_name_of.
function nameCell(value) {
  if (value && typeof value === "object" && !Array.isArray(value)) value = value.name;
  if (value == null || value === "") return null;
  return String(value);
}

// A criminal conviction is published in three shapes across the corpus -- a
// structured detail table (2016 on), a free-text explanation (2000-2015), and
// a bare yes/no -- so the compare row used to print the yes/no alone and lose
// the substance. This mirrors scraper/shared/conviction_details.teistumas():
// the same four states, resolved the same way. "Neklausta" is printed rather
// than left blank because a question VRK never asked is not a denial, and the
// two used to render identically.
// Each question is worded to suit its own paragraph, and the answer follows the
// wording: Taip/Ne, Yra/Nėra, Buvo/Nebuvo, Turiu/Neturiu.
const AFFIRMATIVE_ANSWERS = ["taip", "yra", "buvo", "turiu"];
const isAffirmative = (v) => typeof v === "string" && AFFIRMATIVE_ANSWERS.includes(v.trim().toLowerCase());

const RELATED_DECLARATIONS = {
  "ar-buvote-pripazintas-kaltu-del-sunkaus-nusikaltimo": "sunkus nusikaltimas",
  "ar-buvote-pripazintas-kaltu-uzsienyje": "užsienio teismas",
  "ar-buvote-pripazintas-kaltu-uzsienyje-del-politinio-persekiojimo": "užsienio teismas, politinis persekiojimas",
  "ar-buvote-pripazintas-kaltu-del-politinio-persekiojimo": "politinis persekiojimas",
  "ar-nebaigta-teismo-paskirta-bausme": "neatlikta bausmė",
};

function convictionCell(_value, record) {
  const anketa = (record.normalized || {}).anketa || {};
  const pareiskimai = anketa["pareiskimai"] || {};
  const declaration = pareiskimai["ar-buvote-pripazintas-kaltu"];
  const freeText = pareiskimai["teisiniai-argumentai"] || null;
  const entries = ((anketa["teistumo-detales"] || {}).irasai || []).filter(e => e && typeof e === "object");
  const declared = isAffirmative(declaration);
  // The neighbouring paragraphs of the 2000-2014 forms: a different question,
  // so it does not turn a "Ne" into a "Taip", but 20 records in the corpus
  // declare a conviction there and deny the main question, and printing the
  // "Ne" alone calls all 20 unconvicted.
  const related = Object.entries(RELATED_DECLARATIONS)
    .filter(([key]) => isAffirmative(pareiskimai[key]))
    .map(([, label]) => label);

  if (typeof declaration !== "string" || !declaration.trim()) {
    if (entries.length) return convictionLines(declaration, entries, freeText, related);
    return related.length ? ["Neklausta", `Taip: ${related.join("; ")}`].join("\n") : "Neklausta";
  }
  if (!declared) {
    return related.length ? [declaration, `Taip: ${related.join("; ")}`].join("\n") : declaration;
  }
  if (!entries.length && !freeText) {
    return convictionLines(`${declaration} — detalių nepaskelbta`, [], null, related);
  }
  return convictionLines(declaration, entries, freeText, related);
}

// The offence sits under one name in the 2016-2021 tables and another inside
// the nested offence records of the Rinkimų kodekso block.
const OFFENCE_KEYS = ["nusikalstama-veika", "kesinimosi-objektas-baudziamojo-kodekso-skyriaus-ir-straipsnio-pavadinimas"];

function convictionLines(declaration, entries, freeText, related) {
  const lines = [declaration];
  for (const entry of entries) {
    const offences = [entry, ...(entry["nusikalstamos-veikos"] || [])]
      .filter(o => o && typeof o === "object")
      .flatMap(o => OFFENCE_KEYS.map(k => o[k]).filter(v => typeof v === "string" && v));
    const where = [entry["nuosprendzio-data"], entry["nuosprendzio-institucija"]].filter(Boolean).join(", ");
    lines.push([where, offences.join("; ")].filter(Boolean).join(" — ") || "—");
  }
  if (freeText) lines.push(freeText);
  if (related && related.length) lines.push(`Taip: ${related.join("; ")}`);
  return lines.join("\n");
}

// The votes (issue #133): 29.5 million preference votes on 59,275
// candidacies reached no consumer. `votesCell` renders a count; the
// constituency row reads every round of the single-winner race off the
// record, mirroring scraper/shared/kandidatura.py's `apygardos-turai` --
// the root block's vienmandatesBalsai / vienmandatesBalsai2 (2000 on), the
// presidential and 2003 pages' turai[], the 1996-1999 archive's per-candidacy
// turai -- because a dotted path can address round one only.
function votesCell(value) {
  const n = typeof value === "number" ? value : parseInt(value, 10);
  return Number.isFinite(n) ? fmtInt(n) : null;
}

// The concepts VRK publishes as results: no questionnaire ever asked for them.
const VOTE_CONCEPTS = new Set(["pirmumo-balsai", "apygardos-balsai", "sarasas-balsai"]);

const ROUND_NUMERALS = ["I", "II", "III"];
function constituencyVotesCell(value, record) {
  const rounds = constituencyRounds(record);
  // A record whose rounds cannot be read still has the mapped round-one
  // figure the resolver handed over; show that rather than a dash.
  if (!rounds.length) return votesCell(value);
  return rounds.map(r =>
    `${ROUND_NUMERALS[r.turas - 1] || r.turas} turas: ${fmtInt(r.balsai)}`
    + (r.procentai != null ? ` (${r.procentai.toLocaleString("lt-LT")} %)` : "")
    + (r.vieta != null ? `, ${r.vieta} vieta` : "")
  ).join("\n");
}

// "Anksčiau išrinktas" (issue #162): the questionnaire's block of offices the
// candidate was elected to before -- {aprasas, irasai:[{institucijos-
// pavadinimas-pareigos, laikotarpis}]} -- one line per office, or the bare
// "Nebuvo" the block carries for someone never elected, which is an answer.
function priorOfficeCell(value) {
  if (value == null || value === "") return null;
  if (typeof value !== "object") return String(value);
  const entries = Array.isArray(value) ? value : (value.irasai || []);
  const lines = entries
    .filter(entry => entry && typeof entry === "object")
    .map(entry => {
      const office = entry["institucijos-pavadinimas-pareigos"];
      const period = entry["laikotarpis"];
      return office ? (period ? `${office} (${period})` : String(office)) : null;
    })
    .filter(Boolean);
  if (lines.length) return lines.join("\n");
  return !Array.isArray(value) && value.aprasas ? String(value.aprasas) : null;
}

function declarationScopeCell(value) {
  if (value == null || value === "") return null;
  if (typeof value !== "string") return compactValue(value);
  return DECLARATION_SCOPES[value] || deslug(value);
}

// Campaign money (issue #162): the campaign the candidacy points at, which
// comes with the person's own file, never a per-candidate figure. A party campaign
// is one participant for its whole list, so its total is printed with the
// number of candidacies it covers -- summed once per candidate, the corpus's
// campaigns read €2.68 bn where they declared €25.7 M (issue #97).
function campaignCell(_value, _record, e) {
  const campaign = e && e.campaign;
  if (!campaign) return null;
  const shared = campaign.n > 1
    ? ` — visa kampanija, bendra ${fmtInt(campaign.n)} ${plural(campaign.n, "kandidatavimui", "kandidatavimams", "kandidatavimų")}`
    : "";
  if (campaign.d == null) return `aukų suma nepaskelbta${shared}`;
  return `${fmtEUR(campaign.d)}${shared}`;
}

// The declarations block (issue #162), mirrored from
// scraper/shared/pareiskimai.py and held to it by tests/test_pareiskimai.py:
// every concept the map groups under "pareiskimai" and maps for this
// election, and the answers that depart from the question's usual one --
// "Ne" for most, "Taip" for the presidential eligibility questions, as the
// map's `iprastas-atsakymas` says. The answer word echoes the question's verb
// (Esu/Nesu, Turiu/Neturiu, Einu/Neinu), so the classes are word lists.
const DECLARATION_NEGATIVE = new Set(["ne", "nesu", "neturiu", "neturi", "neinu", "nėra", "nebuvo", "nebuvau", "nesu/nebuvau", "neapribota"]);
const DECLARATION_AFFIRMATIVE = new Set(["taip", "esu", "turiu", "turi", "einu", "yra", "buvo", "buvau", "esu/buvau"]);
function declarationAnswerClass(value) {
  if (typeof value !== "string") return null;
  const word = value.trim().toLowerCase();
  if (DECLARATION_NEGATIVE.has(word)) return "neigiamas";
  if (DECLARATION_AFFIRMATIVE.has(word)) return "teigiamas";
  return null;
}
function declarationsCell(_value, record, e) {
  const electionId = e ? e.id : null;
  const departures = [];
  let asked = 0;
  for (const [id, spec] of Object.entries(CONCEPTS)) {
    if (spec.grupe !== "pareiskimai") continue;
    const { mapped, value } = resolveConcept(record, electionId, id);
    if (!mapped) continue;
    asked += 1;
    if (value == null) continue;
    if (declarationAnswerClass(value) !== (spec["iprastas-atsakymas"] || "neigiamas")) {
      departures.push(`${spec.trumpas || spec["label-lt"] || id}: ${String(value).trim()}`);
    }
  }
  if (!asked) return "Neklausta";
  return departures.length
    ? departures.join("\n")
    : `Įprasti atsakymai (${fmtInt(asked)} ${plural(asked, "klausimas", "klausimai", "klausimų")})`;
}

// Comparison rows. Each names a concept from docs/concept-map.json -- the
// checked-in, corpus-verified bridge whose per-election paths
// scripts/field_coverage.py gates against the data -- so this file carries
// no dotted path of its own and cannot drift from the corpus the way its
// old hand-maintained FIELD_MAP did (issue #87). `fallbacks` chains concepts
// that are one question split across page eras: einamos-pareigos is the
// 2020-on wording of the pre-2020 pagrindine-darboviete, and without the
// chain each half rendered permanently empty for the other's era. A `format`
// is (value, record, candidacy) => string for concepts a bare compactValue()
// renders wrongly -- `candidacy` is the index's entry, which the campaign
// and declaration rows read; `derived: true` marks concepts the formatter
// resolves from the whole record (the map's `derived` block), so no path
// lookup happens.
const CONCEPT_ROWS = [
  { concept: "einamos-pareigos", fallbacks: ["pagrindine-darboviete"], label: "Einamos pareigos / darbovietė" },
  { concept: "darbo-patirtis", format: workHistoryCell },
  { concept: "issilavinimas", format: educationCell },
  { concept: "iskele", format: nameCell },
  { concept: "naryste-politinese-organizacijose" },
  { concept: "anksciau-isrinktas", format: priorOfficeCell },
  { concept: "savivaldybe", format: nameCell },
  { concept: "seimine-padetis" },
  { concept: "tautybe" },
  { concept: "uzsienio-kalbos" },
  { concept: "visuomenine-veikla" },
  { concept: "pomegiai" },
  { concept: "pirmumo-balsai", format: votesCell },
  { concept: "apygardos-balsai", label: "Balsai apygardoje, savivaldybėje ar šalyje", format: constituencyVotesCell },
  { concept: "sarasas-balsai", format: votesCell },
  { concept: "privalomas-registruoti-turtas", format: moneyCell },
  { concept: "pinigines-lesos", format: moneyCell },
  { concept: "gautos-pajamos", format: incomeCell },
  { concept: "turtas-ir-pinigines-lesos", format: moneyCell },
  { concept: "turtas-ir-vertybiniai-popieriai", format: moneyCell },
  { concept: "turtas-ir-pinigines-lesos-metu-pradzioje", format: moneyCell },
  { concept: "kalendoriniais-metais-isigytas-turtas", format: moneyCell },
  { concept: "gautos-pajamos-darbo-santykiu", format: moneyCell },
  { concept: "deklaracijos-forma" },
  { concept: "deklaracijos-apimtis", format: declarationScopeCell },
  { concept: "kampanijos-aukos", derived: true, format: campaignCell },
  { concept: "teistumas", derived: true, format: convictionCell },
  { concept: "pareiskimai", derived: true, format: declarationsCell },
];

// The offices a candidacy ran for: the election's kind decides it everywhere
// except the council-and-mayor ballots, where the record itself says which
// via "r" (scripts/build_person_index.py, from scraper/shared/kandidatura.py):
// "m" a mayoral run alone, "tm" council and mayor on one ballot, absent a
// council run. A dual candidacy is two offices with two outcomes -- 448
// people in 2019/2023 won a council seat and lost the mayoralty -- so it
// carries "wt"/"wm", the per-office flags, beside "w", the any-office one;
// collapsing it to one office made those 448 "elected mayors" (issue #140).
const ROLE_LABELS = new Map([
  ["s", "Seimo narys"], ["t", "Tarybos narys"], ["m", "Meras"],
  ["p", "Prezidentas"], ["e", "EP narys"],
]);
const ROLE_BY_KIND = { seimo: "s", ep: "e", prezidento: "p", mero: "m" };
function rolesOf(e) {
  const kind = (ELECTIONS.get(e.id) || {}).kind;
  if (ROLE_BY_KIND[kind]) return [ROLE_BY_KIND[kind]];
  return [...(e.r || "t")];
}
// The outcome for one office: the per-office flag where the ballot had two
// offices, the candidacy's flag everywhere else.
function electedAs(e, role) {
  if (role === "m" && e.wm !== undefined) return e.wm;
  if (role === "t" && e.wt !== undefined) return e.wt;
  return e.w;
}
function roleLabel(e) {
  return rolesOf(e).map(c => ROLE_LABELS.get(c) || c).join(" / ");
}
// The offices actually won -- "Tarybos narys" for a dual candidate who took
// the council seat and lost the mayoralty; empty when nothing was won.
function electedLabel(e) {
  return rolesOf(e).filter(c => electedAs(e, c) === true).map(c => ROLE_LABELS.get(c) || c).join(" / ");
}

// ---------------------------------------------------------------------------
// Labels. Section headings and dt keys used to render as raw slugs
// ("turto-ir-pajamu-deklaracijos", 1,234 pairs on one person page). The
// Lithuanian labels come from docs/concept-map.json (label-lt, built at boot
// into CONCEPT_LABELS/SEGMENT_LABELS); the record sections and the keys that
// name no concept are listed below; anything else de-slugs, which cannot
// restore diacritics but beats the slug.
// ---------------------------------------------------------------------------
const SECTION_LABELS = {
  "profilis": "Profilis",
  "anketa": "Anketa",
  "biografija": "Biografija",
  "kandidatavimas": "Kandidatavimas",
  "gyvenamoji-vieta": "Gyvenamoji vieta",
  "turto-ir-pajamu-deklaracijos": "Turto ir pajamų deklaracijos",
  "privaciu-interesu-deklaracija": "Privačių interesų deklaracija",
  "politines-kampanijos-dalyvio-duomenys": "Politinės kampanijos dalyvio duomenys",
  "programa": "Programa",
  "kita": "Kita",
  "patiketiniai": "Patikėtiniai",
  // High-frequency keys that are not concepts and whose de-slug loses its
  // diacritics badly.
  "vardas-pavarde": "Vardas ir pavardė",
  "pastaba": "Pastaba",
  "pareiskimai": "Pareiškimai",
  "anksciau-isrinktas": "Anksčiau išrinktas",
  "politine-organizacija": "Politinė organizacija",
  "kandidatuoja-i": "Kandidatuoja į",
  "isrinktas": "Išrinktas",
  "isrinktasKaip": "Išrinktas kaip",
  "valiuta": "Valiuta",
  "seimos-nariai": "Šeimos nariai",
  "teisiniai-argumentai": "Teisiniai argumentai",
  // The root kandidatavimas block's camelCase keys, which would otherwise
  // de-slug into English ("Vrk candidate id").
  "vrkCandidateId": "VRK kandidato id",
  "roles": "Kandidatuoja į",
  "vienmandate": "Vienmandatė apygarda",
  "daugiamandate": "Daugiamandatė (sąrašas)",
  "sarasas": "Sąrašas",
  "numerisSarase": "Numeris sąraše",
  "porinkiminisNumerisSarase": "Porinkiminis numeris sąraše",
  "listNumber": "Sąrašo numeris",
  "listPosition": "Numeris sąraše",
  "postElectionPosition": "Porinkiminis numeris sąraše",
  "rezultatuSaltinis": "Rezultatų šaltinis",
  "name": "Pavadinimas",
  "number": "Numeris",
  // The keys a value is stored under, whatever the field. The concept map's
  // paths end in them too, so without a label of their own they took one
  // concept's: every school and every past office was headed „Teistumo
  // detalės“, and a biography „Narystė politinėse organizacijose“.
  "irasai": "Įrašai",
  "aprasas": "Aprašymas",
  "tekstas": "Tekstas",
  "pavadinimas": "Pavadinimas",
  "reiksme": "Reikšmė",
  "isViso": "Iš viso",
  "balsai": "Balsai",
};
//: The parts of one answer: the table the page printed, and the text beside
//: or instead of it. `renderValue` prints them under the field's own name.
const ANSWER_PARTS = new Set(["aprasas", "irasai", "tekstas"]);
//: A question the concept puts the other way round: „Neapribota“ under
//: „Rinkimų teisė apribota…“ would turn the answer over, so the question
//: keeps its own words (dashboard/field-labels.json).
const NEGATED_QUESTIONS = new Set(["ar-pasyvioji-rinkimu-teise-neapribota"]);

let CONCEPT_LABELS = {};
let SEGMENT_LABELS = {};
// dashboard/field-labels.json: the keys deslug spells wrong. Measured over all
// 113,073 records (issue #149): 480 distinct keys reach a label and 398 fell
// through to deslug, 125 of them provably mis-spelled ("Pavarde",
// "Numeris sarase", "Seimos nariu skaicius") and 47 printed in English
// ("Row number", on 4,020,284 cells). Each entry there carries the proof of
// its label; the page just reads them.
let FIELD_LABELS = {};
function labelFor(key) {
  return SECTION_LABELS[key] || CONCEPT_LABELS[key] || SEGMENT_LABELS[key]
    || (FIELD_LABELS[key] || {}).lt || deslug(key);
}

//: How long the search box waits for the next keystroke before re-rendering.
//: Long enough to swallow a burst of typing, short enough that a pause
//: between words shows results (issue #147).
const SEARCH_DEBOUNCE_MS = 120;

//: What the page holds of the index (issue #186): the tables from
//: people-tables.json, and `people` and `campaigns` once their files are in.
let INDEX = null;
let CONCEPTS = {};
//: The rows an unfiltered list opens with, which come with the tables.
let FIRST_PEOPLE = [];
//: Every candidacy in the list's order, which the other files follow.
let CANDIDACIES = [];

//: One file per kind of question, each fetched when a view first asks it:
//: a shared link to a person needs the tables, the labels and that person's
//: own file, and none of the 60,568-person list.
const index = openIndex((build) => {
  // What someone has chosen would be gone after a reload, and the file they
  // asked for with it: they are told instead.
  if (compareSet.size || searchWords().length || activeFilters().any) {
    offerReload();
    throw Object.assign(new Error("serveryje naujesni duomenys"), { newerData: true });
  }
  // Once per build, and never without a memory of it: a page that cannot
  // tell it has just reloaded would reload forever.
  try {
    if (sessionStorage.getItem("vrk-index-reloaded") === build) return false;
    sessionStorage.setItem("vrk-index-reloaded", build);
  } catch { return false; }
  location.reload();
  return true;
});
const TABLES = once(async () => {
  INDEX = await index.tables.get();
  ELECTIONS = new Map((INDEX.elections || []).map(e => [e.id, e]));
  FIRST_PEOPLE = decodeFirst(INDEX.first || [], INDEX);
  // Here and not at boot, so that a second try after a failure draws them too.
  drawStats();
  renderList();
  // The pane may still say that nothing could be reached. Whoever made this
  // try is typing in the search box, so the page stays where it is.
  if (document.getElementById("bootError")) {
    const at = window.scrollY;
    route();
    window.scrollTo(0, at);
  }
});
//: What the search, the facets and the counts read. Whoever asks for it --
//: the CSV, the workplaces, a statistics view, an old link -- `wantList`
//: draws what came of it, or a failure it had shown would stay on screen.
const LIST = once(async () => {
  queueMicrotask(wantList);
  const [list] = await Promise.all([index.part("list"), TABLES.get()]);
  const { people, candidacies } = decodeList(list, INDEX);
  INDEX.people = people;
  CANDIDACIES = candidacies;
});
//: Workplaces, for the search box and the CSV.
const WORKPLACES = once(async () => {
  const [workplaces] = await Promise.all([index.part("workplaces"), LIST.get()]);
  addWorkplaces(CANDIDACIES, workplaces);
  await foldInSlices("_w", p => p.e.map(e => e.wp));
});
//: Declared money, votes, education and campaigns, for the statistics.
const FIGURES = once(async () => {
  const [figures] = await Promise.all([index.part("figures"), LIST.get()]);
  addFigures(CANDIDACIES, figures);
  INDEX.campaigns = figures.campaigns;
});
//: The places on the parties' lists, for one part of the election summary,
//: which asks for them once the rest of it is drawn.
const ORDER = once(async () => {
  const [order] = await Promise.all([index.part("order"), LIST.get()]);
  addListOrder(CANDIDACIES, order);
});
//: The borders and the votes of the election map, built files of the page: they
//: come with it, not with the corpus.
const ELECTION_MAP = once(async () => {
  const [map, votes] = await Promise.all([fetchJson(mapUrl), fetchJson(mapVotesUrl)]);
  return { map, votes };
});
//: The concept map the comparison rows resolve through, so the page carries
//: no path list of its own, and the labels of the record fields.
const LABELS = once(async () => {
  const [conceptMap, labels] = await Promise.all([
    fetchJson("/docs/concept-map.json", { cache: "no-cache" }),
    // Not fatal: a page without the labels de-slugs, which is what it did
    // before the file existed. It says so once, in the console.
    fetchJson("/field-labels.json", { cache: "no-cache" }).catch((err) => {
      console.warn(`field-labels.json neįkeltas (${err.message}); laukų vardai bus be diakritikų`);
      return {};
    }),
  ]);
  FIELD_LABELS = labels.labels || {};
  readConceptMap(conceptMap);
});
const recordCache = new Map();
const compareSet = new Map();

const NEWER_DATA = "Duomenys atnaujinti. Įkelkite puslapį iš naujo, kad pamatytumėte naujausius.";
function retryButton(text, act) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = text;
  button.addEventListener("click", act);
  return button;
}
const reloadButton = () => retryButton("Įkelti iš naujo", () => location.reload());

//: The data on the server has moved on from what this tab holds.
function offerReload() {
  announce(NEWER_DATA);
  if (document.getElementById("newerData")) return;
  const line = document.createElement("p");
  line.id = "newerData";
  line.append(NEWER_DATA, " ", reloadButton());
  document.getElementById("filterrow").after(line);
}
// Keep the populated introduction when another view replaces the content pane.
const intro = document.getElementById("intro");
const topstats = document.getElementById("topstats");  // inside it

function bootFailed(err) {
  console.error("VRK duomenų nepavyko įkelti", err);
  renderToken += 1;  // whatever was being drawn waits for the same files
  topstats.textContent = "Duomenų įkelti nepavyko.";
  const root = document.getElementById("person");
  const div = document.createElement("div");
  div.id = "bootError";
  div.className = "placeholder error-state";
  div.setAttribute("role", "alert");
  const title = document.createElement("h2");
  title.textContent = "Duomenų šiuo metu pasiekti nepavyko";
  const message = document.createElement("p");
  message.textContent = "Duomenų failai šiuo metu nepasiekiami. Bandykite dar kartą. Jei tai nepadeda, praneškite projekto komandai.";
  div.append(title, message, retryButton("Įkelti dar kartą", () => location.reload()));
  root.replaceChildren(intro, div);
}

//: Draw a view once the files it reads are in; until then the pane says so.
//: A newer view started meanwhile wins (`renderToken`).
function whenLoaded(resources, draw) {
  if (resources.every(r => r.ready)) { draw(); return; }
  const token = ++renderToken;
  const div = document.createElement("div");
  div.className = "loading";
  div.textContent = "kraunama…";
  document.getElementById("person").replaceChildren(div);
  Promise.all(resources.map(r => r.get())).then(
    () => { if (token === renderToken) draw(); },
    (err) => { if (token === renderToken) viewFailed(div, err); },
  );
}

const viewFailed = (div, err) => loadFailed(div, err, route);

//: Say in `div` that something did not load; `again` tries once more.
function loadFailed(div, err, again) {
  console.error("Rodinio duomenų nepavyko įkelti", err);
  div.className = "placeholder error-state";
  div.setAttribute("role", "alert");
  const message = document.createElement("p");
  // Asking again cannot help when the server has moved on.
  message.textContent = err.newerData ? NEWER_DATA : `Duomenų įkelti nepavyko (${err.message}).`;
  div.replaceChildren(message, err.newerData ? reloadButton() : retryButton("Įkelti dar kartą", again));
}

//: The CSV needs every candidacy's figures: the button waits for them, and
//: says itself when they do not come.
let csvLabel = null;
async function exportCSVWhenReady() {
  const button = document.getElementById("csvBtn");
  if (!WORKPLACES.ready || !FIGURES.ready) {
    csvLabel ??= [...button.childNodes];
    const focused = document.activeElement === button;
    button.disabled = true;
    button.textContent = "kraunama…";
    let failure = null;
    try {
      await Promise.all([WORKPLACES.get(), FIGURES.get()]);
    } catch (err) {
      console.error("CSV duomenų nepavyko įkelti", err);
      failure = err;
    }
    button.disabled = false;
    if (failure && !failure.newerData) {
      button.textContent = "nepavyko, kartoti";
      announce("CSV duomenų įkelti nepavyko. Bandykite dar kartą.");
    } else button.replaceChildren(...csvLabel);
    if (focused && document.activeElement === document.body) button.focus({ preventScroll: true });
    // The list beside the button may be of a search without the workplaces.
    if (searchWords().length) renderList();
    if (failure) return;
  }
  exportCSV();
}

// A merged person answers to every name they ran under, so the search text
// folds in each natural key's name — the canonical key's (the display name
// follows the latest election and can differ from it: the
// Gerasimovičienė→Gasperavičienė remarriage displays only the second name)
// and every merged-away fragment's from "ak" — plus the canonical names of
// every party that nominated them. Each candidacy's workplace/position string
// is searched beside it once that file is in, so the box also answers
// "valstiečių" or "Vilniaus universitetas" (issue #87).
//: The birth date tells namesakes apart: 1,849 names belong to more than one
//: person.
function searchText(p) {
  const names = [p.k, ...(p.ak || [])].map(k => k.slice(0, k.lastIndexOf("|")));
  const partyNames = [...new Set(p.e.map(e => e.p).filter(Boolean))]
    .flatMap(id => { const party = INDEX.parties[id] || {}; return [party.n, party.f]; });
  return [p.n, p.b, ...names, ...partyNames];
}

//: `fold` over many people's texts at once: normalising one long string costs
//: a third of normalising each apart.
function foldTexts(people, field, textOf) {
  const texts = people.map(p => [...new Set(textOf(p))].filter(Boolean).join(" ").replaceAll("\n", " "));
  const folded = fold(texts.join("\n")).split("\n");
  people.forEach((p, i) => { p[field] = folded[i]; });
}

//: The same over everybody, a slice at a time so that typing is not held up.
async function foldInSlices(field, textOf) {
  const SLICE = 4000;
  for (let i = 0; i < INDEX.people.length; i += SLICE) {
    if (i) await new Promise(resolve => setTimeout(resolve));
    foldTexts(INDEX.people.slice(i, i + SLICE), field, textOf);
  }
}

//: Names and parties made ready while nothing else is happening; a search
//: that comes sooner folds what is left itself.
let foldedPeople = 0;
function foldNames(limit) {
  const people = INDEX.people.slice(foldedPeople, foldedPeople + limit);
  if (!people.length) return;
  foldTexts(people, "_f", searchText);
  foldedPeople += people.length;
}
const whenIdle = window.requestIdleCallback
  ? (work) => window.requestIdleCallback(work, { timeout: 2000 })
  : (work) => setTimeout(work, 50);
function warmUp() {
  if (!filtersBuilt) buildFilters();
  else if (foldedPeople < INDEX.people.length) foldNames(4000);
  else return;
  whenIdle(warmUp);
}

function readConceptMap(conceptMap) {
  CONCEPTS = conceptMap.concepts || {};
  for (const [id, spec] of Object.entries(CONCEPTS)) {
    if (!spec["label-lt"]) continue;
    CONCEPT_LABELS[id] = spec["label-lt"];
    // The last path segment usually spells the concept's own id, but not
    // always (issilavinimas resolves biografija.issilavinimas and friends);
    // both spellings label the raw per-election pane.
    for (const path of Object.values(spec.paths || {})) {
      for (const p of Array.isArray(path) ? path : [path]) {
        const segment = p.split(".").pop();
        if (!NEGATED_QUESTIONS.has(segment)) SEGMENT_LABELS[segment] = spec["label-lt"];
      }
    }
  }
  for (const [id, spec] of Object.entries(conceptMap.derived || {})) {
    if (spec["label-lt"]) CONCEPT_LABELS[id] = spec["label-lt"];
  }
}

function drawStats() {
  const s = INDEX.stats;
  // The corpus vintage rides in stats (issue #89): the newest record's
  // provenance.parsedAt. An index built before 2026-12-28 also names a git
  // commit (`parserCommit`), which says nothing to a visitor: not shown.
  const vintage = s.corpusParsedAt ? `duomenys ${s.corpusParsedAt.slice(0, 10)}` : "";
  const statPhrases = [
    `${fmtInt(s.persons)} ${plural(s.persons, "asmuo", "asmenys", "asmenų")}`,
    `${fmtInt(s.records)} ${plural(s.records, "kandidatavimas", "kandidatavimai", "kandidatavimų")}`,
    `${fmtInt(s.personsInMultipleElections)} dalyvavo 2+ rinkimuose`,
    vintage,
  ];
  topstats.replaceChildren(...statPhrases.filter(Boolean).flatMap((phrase, index) => {
    const span = document.createElement("span");
    span.className = "stat-phrase";
    span.textContent = phrase;
    return index ? [" · ", span] : [span];
  }));
  if (s.corpusParsedAt) {
    topstats.title = `korpuso naujausias įrašas ${s.corpusParsedAt}` +
      (s.generatedAt ? `; indeksas sugeneruotas ${s.generatedAt}` : "");
  }
}

//: Everything on the page answers from the first moment: a control used
//: before its file is in waits for that file, not for all of them.
function boot() {
  // A phone shares the canonical address rather than the one in its bar, and
  // this one stays that of the page the visit began at.
  document.querySelector('link[rel="canonical"]')?.remove();
  // Typing rebuilds 300 rows -- some 2,000 elements -- per keystroke, over a
  // scan that costs 14.0 ms for "SIMONYTE" and 13.2 ms with two facets on:
  // "KAZLAUSKAS" was ten of those. A short debounce collapses a burst of
  // keystrokes into one render; the facet `change` handlers stay immediate,
  // because a select fires once (issue #147).
  let searchTimer = 0;
  document.getElementById("search").addEventListener("input", (ev) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { writeListAddress(); renderList(); }, SEARCH_DEBOUNCE_MS);
    if (ev.target.value.trim()) wantWorkplaces();
  });
  document.getElementById("search").addEventListener("keydown", (ev) => {
    if (ev.key === "ArrowDown") {
      const first = document.querySelector("#results .row .rowmain");
      if (first) { ev.preventDefault(); first.focus(); }
    }
  });
  // Filters start folded at every width so the candidate results remain visible.
  const filterToggle = document.getElementById("filterToggle");
  const filters = document.getElementById("filters");
  const setFilters = (open) => {
    filters.hidden = !open;
    filterToggle.setAttribute("aria-expanded", String(open));
    updateFilterToggle();
  };
  setFilters(false);
  filterToggle.addEventListener("click", () => {
    setFilters(filters.hidden);
    if (!filtersBuilt) wantList();
  });
  document.getElementById("overviewBtn").addEventListener("click", () => {
    navigate("/");
    document.getElementById("search").focus({ preventScroll: true });
    document.getElementById("searchbox").scrollIntoView({ block: "start" });
  });
  document.getElementById("resetFiltersBtn").addEventListener("click", resetFilters);
  for (const [id, path] of Object.entries(VIEW_PATHS)) {
    document.getElementById(id).addEventListener("click", () => { navigate(path); focusPane(); });
  }
  document.getElementById("csvBtn").addEventListener("click", exportCSVWhenReady);
  document.getElementById("cmpGo").addEventListener("click", () => navigate(comparePath([...compareSet.keys()])));
  document.getElementById("cmpClear").addEventListener("click", () => {
    compareSet.clear();
    updateCompareBar();
    renderList();
  });
  // On a person's own page the list waits until someone turns to it. Once it
  // has failed they are on their way to the button that asks again.
  const turnedTo = () => { if (!listFailed) wantList(); };
  for (const type of ["pointerenter", "focusin"]) document.getElementById("left").addEventListener(type, turnedTo, { once: true });
  prefetchPeople(document.getElementById("results"));
  // One way in, for a click, a shared link and the Back button alike
  // (issue #147): the hash was read once at boot and assigned by showPerson,
  // so history moved while the pane kept the previous person and the URL no
  // longer matched the screen. Since issue #184 every view has a path of its
  // own; a click on a link to one is handled here rather than reloading.
  document.addEventListener("click", (ev) => {
    const a = ev.target instanceof Element ? ev.target.closest("a[href]") : null;
    if (!a || !isRoutableClick(ev, a)) return;
    ev.preventDefault();
    navigate(a.pathname + a.search);
  });
  window.addEventListener("popstate", () => {
    // A fragment-only move (an in-page anchor) is not a new view, except a
    // pasted `/#<pid>` on the front page, which is the legacy person link.
    if (location.pathname + location.search === routedPath && !(location.pathname === "/" && location.hash.length > 1)) return;
    arriving = false;
    route();
  });
  TABLES.get().catch(bootFailed);
  route();
}

//: Ask for the list. The opening rows are already right, so they are redrawn
//: only for a search or a facet that had to wait (`renderList`): replacing
//: them would take the focus off the one a reader has tabbed to.
let listWanted = false;
let listAwaited = false;
let listFailed = false;
const LIST_FAILED = ["Sąrašo įkelti nepavyko.", "Be sąrašo ieškoti ir filtruoti negalima."];
const LIST_RETRY = "Įkelti sąrašą dar kartą";
function wantList() {
  if (listWanted) return;
  listWanted = true;
  // The button stays the same one throughout, and not `disabled`: either
  // would drop the focus of whoever pressed it.
  const retry = document.querySelector("#listError button");
  if (retry) {
    retry.setAttribute("aria-disabled", "true");
    retry.textContent = "kraunama…";
    announce("");  // so that a second failure is said again
    labelUnbuiltFilters("kraunama…");
  }
  LIST.get().then(
    () => {
      const redraw = listAwaited || listFailed;
      // The workplaces wait for the list, so its failure was theirs too.
      if (listFailed) workplacesFailedAt = null;
      listFailed = false;
      if (redraw) renderList();
      const waiting = !!retry && document.activeElement === retry;
      document.getElementById("listError")?.remove();
      if (waiting) (document.querySelector("#results .rowmain, #results button") || document.getElementById("search")).focus({ preventScroll: true });
      warmUp();
    },
    (err) => {
      listWanted = false;
      listFailed = true;
      console.error("people-list.json neįkeltas", err);
      showListFailed(err);
    });
}

//: A notice in place of the count, with a way to try again. The opening rows
//: are right without the list, but under a search or a filter they passed for
//: its answer, so then they go.
function showListFailed(err) {
  document.getElementById("count").textContent = "";
  labelUnbuiltFilters("nepavyko įkelti");
  if (listAwaited) document.getElementById("results").replaceChildren();
  let line = document.getElementById("listError");
  // `offerReload` has said it already, and asking again cannot help.
  if (err.newerData) {
    if (line?.contains(document.activeElement)) document.querySelector("#newerData button").focus({ preventScroll: true });
    line?.remove();
    return;
  }
  announce(LIST_FAILED.join(" "));
  if (line) {
    const retry = line.querySelector("button");
    retry.removeAttribute("aria-disabled");
    retry.textContent = LIST_RETRY;
    return;
  }
  line = document.createElement("p");
  line.id = "listError";
  const title = document.createElement("strong");
  title.textContent = LIST_FAILED[0];
  line.append(title, " ", LIST_FAILED[1], " ", retryButton(LIST_RETRY, wantList));
  document.getElementById("filterrow").after(line);
}

//: Ask for the workplaces, three quarters of a megabyte that only a search
//: reads, and draw the results once more when they are in: once, however
//: many letters were typed meanwhile. After a failure the next letters wait
//: a while before asking again, and the count says what was not searched.
let workplacesWanted = false;
let workplacesFailedAt = null;
function wantWorkplaces() {
  if (WORKPLACES.ready || workplacesWanted) return;
  if (workplacesFailedAt !== null && performance.now() - workplacesFailedAt < 10_000) return;
  workplacesWanted = true;
  WORKPLACES.get().then(
    () => { workplacesFailedAt = null; },
    (err) => {
      workplacesFailedAt = performance.now();
      console.error("people-workplaces.json neįkeltas", err);
    },
  ).then(() => {
    workplacesWanted = false;
    // Without the list they failed with it, and it says so itself.
    if (LIST.ready) renderList();
  });
}

//: A row someone points at or tabs to is about to be opened: its person's
//: file is some 30 KB, and having it saves the click one round trip.
function prefetchPeople(results) {
  let timer = 0;
  const prefetch = (ev, delay) => {
    const row = ev.target.closest(".row");
    clearTimeout(timer);
    if (row) timer = setTimeout(() => index.person(row.dataset.key).catch(() => {}), delay);
  };
  results.addEventListener("pointerover", (ev) => prefetch(ev, 80));
  results.addEventListener("pointerdown", (ev) => prefetch(ev, 0));
  results.addEventListener("focusin", (ev) => prefetch(ev, 80));
  results.addEventListener("pointerleave", () => clearTimeout(timer));
}

//: A person of the list by any key a link may carry: the pid (the durable
//: deep link, issue #96), a pre-pid name|birth key, or a merged-away
//: fragment's key or the pid it had. Built once, on the first link that
//: names nobody by pid.
let personKeys = null;
function personByKey(key) {
  if (!personKeys) {
    personKeys = new Map();
    const add = (k, p) => { if (k && !personKeys.has(k)) personKeys.set(k, p); };
    for (const p of INDEX.people) personKeys.set(p.pid, p);
    for (const p of INDEX.people) for (const k of [p.k, ...(p.ak || [])]) add(k, p);
    for (const p of INDEX.people) for (const k of p.ak || []) add(personPid(k), p);
  }
  return personKeys.get(key) || null;
}

//: The person a link names, with everything their page reads, or null.
//: A pid leads straight to that person's file; anything else is looked up in
//: the list first.
async function findPerson(key) {
  const pid = pidIn(key);
  let person = pid ? await index.person(pid) : null;
  if (!person) {
    await LIST.get();
    const listed = resolvePersonKey(key, personByKey);
    person = listed ? await index.person(listed.pid) : null;
  }
  // The page will want them, and nothing else has to arrive first.
  if (person) person.e.forEach(fetchRecord);
  return person;
}

//: The path, with its query, the screen was last routed from.
let routedPath = null;

//: Go to a view: a new history entry, then the router draws it. The same
//: path again redraws without a second entry.
function navigate(path) {
  // A word typed a moment ago may not be in the address yet.
  writeListAddress();
  if (path === "/") path = listPath();
  if (path !== location.pathname + location.search || location.hash) history.pushState(null, "", path);
  arriving = false;
  route();
}

//: Whether the view on screen is the one the page was opened at. Its pane is
//: not focused: nobody has moved yet, and the browser draws its keyboard
//: ring around all of it.
let arriving = true;

//: Bring the pane's top into view, below the list on a phone.
function revealPane() {
  document.getElementById("person").scrollIntoView({ block: "start" });
}

//: Point the URL at what is on screen without a history entry or a reroute.
function canonicalize(path) {
  // The election summary's choices are in its query, and belong to the path.
  const query = path === SUMMARY_PATH ? location.search : "";
  if (location.pathname + location.hash !== path) history.replaceState(null, "", path + query);
  routedPath = location.pathname + location.search;
}

//: The router (issues #147, #184): the path picks the view. A person is
//: `/asmuo/<slug>-<pid>`, resolved by pid alone; a missing or wrong slug, a
//: bare pid or a legacy key is rewritten to the canonical path. The old
//: `/#<pid>` and name|birth hashes still work on the front page and are
//: rewritten the same way, so links shared before the paths keep opening
//: the right person. Anything naming nobody says so, rather than leaving the
//: last view on screen under a URL that does not match it.
function route() {
  routedPath = location.pathname + location.search;
  setTitle();
  const { view, key } = parsePath(location.pathname);
  if (view === "front") {
    let legacy = location.hash.slice(1);
    try { legacy = decodeURIComponent(legacy); } catch { /* keep it raw */ }
    if (legacy) { openPeople([legacy], openPerson); return; }
    readListAddress();
    showPlaceholder();
    wantList();
    return;
  }
  if (view === "person") { openPeople([key], openPerson); return; }
  if (view === "compare") { openPeople(key, openComparison); return; }
  const [show, ...reads] = {
    aggBtn: [showAggregates, LIST, FIGURES],
    nominatorBtn: [showNominator, LIST, FIGURES],
    coverageBtn: [showCoverage, TABLES, LABELS],
    moversBtn: [showMovers, LIST, FIGURES],
    switchesBtn: [showSwitches, LIST],
  }[view] || [];
  if (!show) { nobody(key); return; }
  canonicalize(VIEW_PATHS[view]);
  setActiveView(view);
  setTitle(document.getElementById(view).textContent.trim());
  if (reads.includes(LIST)) wantList();
  whenLoaded(reads, show);
  if (arriving) revealPane();
}

function nobody(key) {
  showPlaceholder(`Nuoroda „${key}“ nieko neatitinka.`);
  const search = document.createElement("a");
  search.href = "/";
  search.textContent = "Kandidatų paieška";
  const line = document.createElement("p");
  line.append(search);
  document.querySelector("#person .placeholder").append(line);
  wantList();
}

//: Look the people of a link up, then draw them.
function openPeople(keys, draw) {
  setActiveView("overviewBtn");
  let people = [];
  const lookup = { ready: false, get: async () => { people = await Promise.all(keys.map(findPerson)); } };
  whenLoaded([lookup, TABLES, LABELS], () => {
    const found = [...new Map(people.filter(Boolean).map(p => [p.pid, p])).values()];
    if (found.length !== keys.length || !draw(found)) nobody(keys.join(","));
  });
  // Before the records are in, or a tap on a phone, where the pane is below
  // the list, showed nothing until they were: 0.6 to 3.5 seconds.
  const row = [...document.querySelectorAll("#results .row")]
    .find(el => el.querySelector(".rowmain").pathname === location.pathname);
  if (row) markActiveRow(row.dataset.key);
  revealPane();
}

function openPerson([person]) {
  canonicalize(personPath(person));
  showPerson(person);
  return true;
}

function openComparison(persons) {
  if (persons.length < 2) return false;
  compareSet.clear();
  for (const p of persons) compareSet.set(p.pid, p);
  updateCompareBar();
  renderList();
  canonicalize(comparePath(persons.map(p => p.pid)));
  showCompare();
  return true;
}

//: The tab, the history entry and a bookmark name what is on screen.
function setTitle(name) {
  document.title = name ? `${name} – Viešpirkiai` : SITE_TITLE;
}

//: Which render is current. `fetchRecord` memoises by file, so clicking an
//: uncached 20-election person and then a cached one used to end with the
//: first rendered under the second's URL and row highlight; every await in a
//: view is followed by a check that its token is still the live one.
let renderToken = 0;

//: The pane's own empty state, and the end of whatever was being rendered.
function showPlaceholder(message) {
  renderToken += 1;
  setActiveView("overviewBtn");
  clearActiveRows();
  const root = document.getElementById("person");
  const div = document.createElement("div");
  if (message) {
    div.className = "placeholder";
    div.textContent = message;
  } else {
    div.className = "overview";
    const grid = document.createElement("div");
    grid.className = "overview-grid";
    div.append(intro, grid);
    for (const [title, description, path] of [
      ["Rinkimų suvestinė", "Kandidatų sudėtis, rinkimų rezultatai ir deklaracijų rodikliai. Prie skaičių – jų aprėptis.", VIEW_PATHS.aggBtn, "01"],
      ["Iškėlėjai", "Partijų, komitetų ir koalicijų kandidatai skirtinguose rinkimuose. Galima įtraukti organizacijų pirmtakus.", VIEW_PATHS.nominatorBtn, "02"],
      ["Deklaracijų pokyčiai", "Palyginkite pirmą ir paskutinę turimą asmens turto ar pajamų deklaraciją.", VIEW_PATHS.moversBtn, "03"],
      ["Duomenų aprėptis", "Sužinokite, ko klausė skirtingų metų anketos ir kiek kandidatų pateikė atsakymą.", VIEW_PATHS.coverageBtn, "04"],
      ["Partijų keitimai", "Kas dažniausiai keitė iškėlusią organizaciją, o kas daugiausiai rinkimų liko ištikimas vienai.", VIEW_PATHS.switchesBtn, "05"],
    ]) {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "overview-card";
      const heading = document.createElement("strong");
      heading.textContent = title;
      const body = document.createElement("span");
      body.className = "overview-description";
      body.textContent = description;
      const arrow = document.createElement("span");
      arrow.className = "overview-arrow";
      arrow.textContent = "Atverti →";
      arrow.setAttribute("aria-hidden", "true");
      card.append(heading, body, arrow);
      card.addEventListener("click", () => { navigate(path); focusPane(); });
      grid.appendChild(card);
    }
    const note = document.createElement("p");
    note.className = "overview-note";
    note.textContent = "Šaltinis – VRK viešai paskelbti kandidatų duomenys. Skirtingų metų anketos ir jų aprėptis skiriasi: trūkstamas atsakymas nėra nulinė reikšmė.";
    div.appendChild(note);
  }
  root.replaceChildren(div);
  if (message) announce(message);
}

function setActiveView(id) {
  for (const button of document.querySelectorAll(".view-button")) {
    const active = button.id === id;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
}

function focusPane() {
  const root = document.getElementById("person");
  root.focus({ preventScroll: true });
  if (window.matchMedia("(max-width: 900px)").matches) root.scrollIntoView({ block: "start" });
}

function updateFilterToggle() {
  const count = [...document.querySelectorAll("#filters select")].filter(select => select.value).length;
  const toggle = document.getElementById("filterToggle");
  const open = !document.getElementById("filters").hidden;
  toggle.textContent = `Filtrai${count ? ` (${count})` : ""} ${open ? "▴" : "▾"}`;
}

//: A statistics view follows the sidebar's facets while it is on screen. It
//: gives its own redraw rather than being opened anew, which would lose the
//: choices made in it.
let facetedView = null;
function followFacets(redraw) {
  facetedView = { token: renderToken, redraw };
}

//: What is chosen in a view's own selects stays with its history entry, so
//: that Back and a reload show the figures that were on screen. Returns what
//: saves them, for a choice made without the reader's hand on the select.
function keepChoices(...selects) {
  const kept = (history.state && history.state.choices) || {};
  for (const select of selects) {
    if ([...select.options].some(option => option.value === kept[select.id])) select.value = kept[select.id];
  }
  const save = () => {
    history.replaceState({ choices: Object.fromEntries(selects.map(select => [select.id, select.value])) }, "");
  };
  for (const select of selects) select.addEventListener("change", save);
  return save;
}

//: The line for a view that covers everybody whatever the sidebar says.
function facetsIgnoredLine() {
  const line = document.createElement("div");
  line.className = "aggnote";
  line.textContent = "Šis rodinys apima visus kandidatus; šoniniai filtrai jam netaikomi.";
  const redraw = () => { line.hidden = !activeFilters().any; };
  followFacets(redraw);
  redraw();
  return line;
}

function facetChanged(selectId) {
  renderList();
  writeListAddress();
  if (facetedView && facetedView.token === renderToken) facetedView.redraw(selectId);
}

function resetFilters() {
  unreadFilters = null;
  document.getElementById("search").value = "";
  for (const id of ["fElection", ...FACET_LABELS.map(([, selectId]) => selectId)]) {
    document.getElementById(id).value = "";
  }
  facetChanged();
  announce("Paieška ir filtrai išvalyti.");
}

//: Said out loud, once, into the page's live region. A screen reader gets
//: nothing from a pane that changes under it (issue #147 measured zero
//: aria-live nodes on the page).
function announce(text) {
  const region = document.getElementById("announce");
  if (region) region.textContent = text;
}

// ---------------------------------------------------------------------------
// The left pane: search + facets over the index (issue #87). Every filter
// works off the index alone — no record fetches — and they conjoin at the
// candidacy level: a person matches when at least one of their candidacies
// passes every active filter.
// ---------------------------------------------------------------------------

//: The front page's address holds the search and the filters (issue #257), so
//: a link, a reload and Back show the same list. Beside another view the list
//: keeps its filters, but the address is that view's.
const LIST_KEYS = [
  ["rinkimai", "fElection"], ["partija", "fParty"], ["savivaldybe", "fMunicipality"], ["apygarda", "fConstituency"],
  ["pareigos", "fRole"], ["rezultatas", "fWon"], ["tautybe", "fNationality"],
];
//: Filters an address named before the selects were built.
let unreadFilters = null;
//: An option's value in the address. Some values are positions in the index,
//: which the next corpus may move, so those options carry a name.
const addressValue = (option) => option?.dataset.slug ?? option?.value;

function listPath() {
  const filters = unreadFilters ||
    Object.fromEntries(LIST_KEYS.map(([key, id]) => [key, addressValue(document.getElementById(id).selectedOptions[0])]));
  const choices = { q: document.getElementById("search").value.trim(), ...filters };
  const params = new URLSearchParams(Object.entries(choices).filter(([, value]) => value));
  return params.size ? `/?${params}` : "/";
}

function writeListAddress() {
  if (parsePath(location.pathname).view !== "front") return;
  const path = listPath();
  if (path === location.pathname + location.search) return;
  // Safari throws after a hundred of these in half a minute. The list goes on,
  // and the next change brings the address up to date.
  try { history.replaceState(history.state, "", path); } catch { return; }
  routedPath = path;
}

function readListAddress() {
  if (listPath() === location.pathname + location.search) return;
  const params = new URLSearchParams(location.search);
  const search = document.getElementById("search");
  // What was typed before this script ran stays.
  const typed = arriving && search.value;
  if (!typed) search.value = params.get("q") || "";
  const filters = Object.fromEntries(LIST_KEYS.map(([key]) => [key, params.get(key)]).filter(([, value]) => value));
  if (filtersBuilt) chooseFilters(filters);
  else unreadFilters = Object.keys(filters).length ? filters : null;
  renderList();
  if (typed) writeListAddress();
}

//: A value that no option has chooses nothing.
function chooseFilters(filters) {
  for (const [key, id] of LIST_KEYS) {
    const select = document.getElementById(id);
    select.value = [...select.options].find(option => addressValue(option) === filters[key])?.value ?? "";
  }
}

function addOption(select, value, label) {
  const option = document.createElement("option");
  option.value = value;
  option.textContent = label;
  // A select in a 360px pane clips its options: 299 of the 338 nominator
  // labels and 50 of the 63 municipality ones were wider than the box, the
  // widest 7.1x over, and only 25 of them carried a title (issue #147). The
  // label is the tooltip unless the caller overrides it.
  option.title = label;
  select.appendChild(option);
  return option;
}

// The election dropdowns show terms, newest first: a general election is one
// row, or a group holding itself and its seat-fills when it has any (issue
// #122 -- 55 peers in one list hid which by-election belonged to which
// Seimas). The index lists elections chronologically and a parent always
// precedes its children, so one pass suffices. Prepending each child shows
// the newest seat-fill first; a child whose parent the
// index does not carry (a subset build) stands on its own rather than vanish.
function electionTree(elections) {
  const groups = new Map();
  for (const e of elections) {
    const parent = e.parent && groups.get(e.parent);
    if (parent) parent.children.unshift(e);
    else groups.set(e.id, { election: e, children: [] });
  }
  return [...groups.values()].reverse();
}

function fillElectionSelect(select) {
  for (const { election, children } of electionTree(INDEX.elections || [])) {
    const label = election.shortName || election.id;
    if (!children.length) {
      addOption(select, election.id, label).title = election.name || "";
      continue;
    }
    const group = document.createElement("optgroup");
    group.label = label;
    select.appendChild(group);
    addOption(group, election.id, `${label} (visa kadencija)`).title =
      "Kartu su tos kadencijos naujais ir pakartotiniais rinkimais";
    for (const e of children) addOption(group, e.id, e.shortName || e.id).title = e.name || "";
  }
}

let filtersBuilt = false;
//: What the selects say until the list they are made from is in.
function labelUnbuiltFilters(text) {
  if (filtersBuilt) return;
  for (const option of document.querySelectorAll("#filters option")) option.textContent = text;
}

function buildFilters() {
  if (filtersBuilt) return;
  filtersBuilt = true;
  // The placeholder option each select was built with.
  for (const select of document.querySelectorAll("#filters select")) select.replaceChildren();
  const fElection = document.getElementById("fElection");
  addOption(fElection, "", "— visi rinkimai —");
  fillElectionSelect(fElection);

  // People, not candidacies (issue #176): the filter lists a person once when
  // any candidacy's nominator is in the option's set, so a count is the
  // distinct people across that set -- the rows the option returns.
  const partyPeople = new Map();
  for (const p of INDEX.people) {
    for (const e of p.e) if (e.p) (partyPeople.get(e.p) || partyPeople.set(e.p, new Set()).get(e.p)).add(p);
  }
  const peopleIn = ids => ids.length === 1
    ? (partyPeople.get(ids[0]) || new Set()).size
    : new Set(ids.flatMap(id => [...(partyPeople.get(id) || [])])).size;
  // One row per nominator, most people elected first (issue #212;
  // partyOrder in lib/parties.js), self-nomination last -- except that a
  // lineage root becomes a group: its "ir pirmtakai" row first, then itself
  // and every organisation it continues, indented by depth, each with its
  // own count. A group sorts by everyone the lineage got elected, so
  // Vieningas Kaunas sits where its history puts it. Nothing is listed twice: an
  // organisation inside a lineage has its row in the group only. The
  // brackets stay the people who ran (#176).
  const fParty = document.getElementById("fParty");
  addOption(fParty, "", "— visi iškėlėjai —");
  const partyLabel = (id) => partyText(INDEX.parties, id, { start: true });
  // A short label's tooltip adds the full legal name.
  const addPartyOption = (select, id, label) => {
    const option = addOption(select, id, label);
    const full = (INDEX.parties[id] || {}).f;
    if (full) option.title = `${label}\n${full}`;
    return option;
  };
  // The "su koalicijomis" row after a party's own, when its joint lists
  // have candidacies here.
  const coalitionsOf = partyCoalitions(INDEX.parties || {});
  const addCoalitionsOption = (select, id, indent) => {
    const coalitions = (coalitionsOf.get(id) || []).filter(c => partyPeople.has(c));
    if (!coalitions.length) return;
    const count = peopleIn([id, ...coalitions]);
    PARTY_SETS.set(PARTY_COALITIONS_PREFIX + id, new Set([id, ...coalitions]));
    const option = addOption(select, PARTY_COALITIONS_PREFIX + id, `${indent}${partyLabel(id)} su koalicijomis (${fmtInt(count)})`);
    option.title = "Kartu su bendraisiais sąrašais, kuriuose ji dalyvavo: " + coalitions.map(c => partyText(INDEX.parties, c)).join("; ");
    option.dataset.slug = `${id}-su-koalicijomis`;
  };
  PARTY_SETS = new Map();
  for (const { root, lineage, ran } of partyOrder(INDEX.parties || {}, INDEX.people)) {
    if (lineage.length < 2) {
      addPartyOption(fParty, root, `${partyLabel(root)} (${fmtInt(ran)})`);
      addCoalitionsOption(fParty, root, "");
      continue;
    }
    PARTY_SETS.set(PARTY_LINEAGE_PREFIX + root, new Set(lineage.map(l => l.id)));
    const group = document.createElement("optgroup");
    group.label = partyLabel(root);
    group.title = partyTitle(INDEX.parties, root);
    fParty.appendChild(group);
    const whole = addOption(group, PARTY_LINEAGE_PREFIX + root, `${partyLabel(root)} ir pirmtakai (${fmtInt(ran)})`);
    whole.dataset.slug = `${root}-ir-pirmtakai`;
    whole.title = "Kartu su organizacijomis, iš kurių ši išaugo: susijungimai, pakeista teisinė forma, perimta registracija";
    for (const { id, depth } of lineage) {
      addPartyOption(group, id, `${"· ".repeat(depth)}${partyLabel(id)} (${fmtInt(peopleIn([id]))})`);
      addCoalitionsOption(group, id, "· ".repeat(depth));
    }
  }

  const fMunicipality = document.getElementById("fMunicipality");
  addOption(fMunicipality, "", "— visos savivaldybės —");
  // One group per county (issue #213), in the index's fixed order -- the most
  // populous first (scraper/municipalities.json cites the OSP figure) --
  // alphabetical inside. The option values stay the "sv" indexes, so the
  // filter itself is unchanged; a wording no registry entry claims has no
  // county and follows the groups ungrouped.
  const municipalityCounties = INDEX.municipalityCounties || [];
  const municipalityGroups = new Map((INDEX.counties || []).map(county => [county, fMunicipality]));
  for (const county of municipalityGroups.keys()) {
    const group = document.createElement("optgroup");
    group.label = `${county} apskritis`;
    fMunicipality.appendChild(group);
    municipalityGroups.set(county, group);
  }
  const ungrouped = [];
  (INDEX.municipalities || [])
    .map((name, i) => [name, i])
    .sort((a, b) => a[0].localeCompare(b[0], "lt"))
    .forEach(([name, i]) => {
      const group = municipalityGroups.get(municipalityCounties[i]);
      if (group) addOption(group, String(i), name).dataset.slug = nameSlug(name);
      else ungrouped.push([name, i]);
    });
  for (const group of municipalityGroups.values()) if (!group.children.length) group.remove();
  for (const [name, i] of ungrouped) addOption(fMunicipality, String(i), name).dataset.slug = nameSlug(name);

  // The single-mandate constituency by name (issue #133): one name per
  // district across the four label eras (scraper/shared/apygardos.py), which
  // is a name and not a boundary -- Kėdainių in 2000 and in 2020 are one row.
  const fConstituency = document.getElementById("fConstituency");
  addOption(fConstituency, "", "— visos apygardos —");
  // Grouped by county the way the municipalities are (issue #217), from
  // VRK's precinct lists (scraper/constituency_counties.json). A district
  // that crossed a county line is an option under each county it touched,
  // all with the same "ap" value, so any of them filters the same rows. A
  // name with no county -- the district abroad -- gets a labelled group last.
  // The five big cities each get a group just ahead of their county's (an
  // optgroup cannot nest). The groups are decided per map: a map whose
  // precincts lie mostly in a big city lists the name in that city's group,
  // any other map under the counties it touched -- so Pajūrio, a Klaipėda
  // city majority on some maps only, is in both kinds. A name reused for a
  // different place is one entry per era (issue #219): "Dainavos (iki 2016)"
  // under Kauno miestas, "Dainavos (nuo 2020)" under Kauno and Alytaus
  // apskritis, each its own "ap" and so its own candidates.
  const memberships = INDEX.constituencyGroups || [];
  const constituencyGroups = new Map();
  for (const label of [...(INDEX.constituencyGroupOrder || []), "Be apskrities"]) {
    const group = document.createElement("optgroup");
    group.label = label;
    fConstituency.appendChild(group);
    constituencyGroups.set(label, group);
  }
  (INDEX.constituencies || [])
    .map((name, i) => [name, i])
    .sort((a, b) => a[0].localeCompare(b[0], "lt"))
    .forEach(([name, i]) => {
      const groups = (memberships[i] || []).map(label => constituencyGroups.get(label)).filter(Boolean);
      for (const group of groups.length ? groups : [constituencyGroups.get("Be apskrities")]) addOption(group, String(i), name).dataset.slug = nameSlug(name);
    });
  for (const group of constituencyGroups.values()) if (!group.children.length) group.remove();

  // Declared nationality by group (issue #162; scraper/shared/tautybe.py):
  // the census's names, the largest first, each with its count of people.
  const fNationality = document.getElementById("fNationality");
  addOption(fNationality, "", "— visos tautybės —");
  // People, not candidacies (issue #176): the filter lists a person once when
  // any candidacy declared the group, so the count is the rows it returns.
  const nationalityCounts = new Map();
  for (const p of INDEX.people) {
    for (const tb of new Set(p.e.map(e => e.tb))) if (tb != null) nationalityCounts.set(tb, (nationalityCounts.get(tb) || 0) + 1);
  }
  (INDEX.nationalities || []).forEach((n, i) => {
    addOption(fNationality, String(i), `${capitalize(n.label)} (${fmtInt(nationalityCounts.get(i) || 0)})`).dataset.slug = nameSlug(n.label);
  });

  const fRole = document.getElementById("fRole");
  addOption(fRole, "", "— visos pareigos —");
  for (const [code, label] of ROLE_LABELS) addOption(fRole, code, label).dataset.slug = nameSlug(label);

  const fWon = document.getElementById("fWon");
  addOption(fWon, "", "— visi rezultatai —");
  addOption(fWon, "won", "tik išrinkti").dataset.slug = "isrinkti";
  addOption(fWon, "lost", "tik neišrinkti").dataset.slug = "neisrinkti";
  addOption(fWon, "unknown", "be rezultatų duomenų").dataset.slug = "be-duomenu";

  if (unreadFilters) chooseFilters(unreadFilters);
  unreadFilters = null;
  for (const [, id] of LIST_KEYS) {
    document.getElementById(id).addEventListener("change", () => facetChanged(id));
  }
}

function activeFilters() {
  const f = {
    election: document.getElementById("fElection").value,
    party: document.getElementById("fParty").value,
    municipality: document.getElementById("fMunicipality").value,
    constituency: document.getElementById("fConstituency").value,
    role: document.getElementById("fRole").value,
    won: document.getElementById("fWon").value,
    nationality: document.getElementById("fNationality").value,
  };
  f.any = !!(f.election || f.party || f.municipality || f.constituency || f.role || f.won || f.nationality);
  return f;
}

// The tri-state elected flag (issue #87): `w` is true, false, or absent —
// absent meaning VRK published no results for that ballot (five 2000
// municipalities; the 1997 pair joined its results in #92), not a loss.
function candidacyMatches(e, f) {
  if (f.election && !inElection(e, f.election)) return false;
  if (f.party && !inParty(e, f.party)) return false;
  if (f.municipality !== "" && e.sv !== +f.municipality) return false;
  if (f.constituency && e.ap !== +f.constituency) return false;
  if (f.nationality && e.tb !== +f.nationality) return false;
  if (f.role && !rolesOf(e).includes(f.role)) return false;
  // With an office chosen, the outcome is that office's: "Meras" + "tik
  // išrinkti" is the 60 mayors of a year, not the 60 plus the council
  // winners who also ran for mayor (issue #140).
  const w = f.role ? electedAs(e, f.role) : e.w;
  if (f.won === "won" && w !== true) return false;
  if (f.won === "lost" && w !== false) return false;
  if (f.won === "unknown" && w !== undefined) return false;
  return true;
}

const saysOf = (p, text) => p._f.includes(text) || (p._w ? p._w.includes(text) : false);

//: Every word somewhere, not the query as one string: a skipped middle name
//: („Kazimira Prunskienė“ is recorded with two given names, as 2,214 people
//: are) or a name with a party beside it („Kubilius TS-LKD“) found nobody.
function personMatches(p, words, f) {
  if (!words.every(word => saysOf(p, word))) return false;
  if (f.any && !p.e.some(e => candidacyMatches(e, f))) return false;
  return true;
}

//: Without the punctuation round them: „Kubilius, Andrius“, „A. Kubilius“,
//: „(TS-LKD)“. What is inside a word stays: „TS-LKD“, „1954-03-05“.
//: A sign standing alone is not a word either („Zuokas / LLS“, or a row of
//: the list copied with its „·“), unless there is nothing else.
function searchWords() {
  const typed = fold(document.getElementById("search").value).split(/[\s,;]+/).filter(Boolean);
  const words = typed.map(word => word.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "")).filter(Boolean);
  return words.length ? words : typed;
}

// Only the first RENDER_LIMIT rows are built. The count says both numbers --
// it used to report the match count alone ("5,000+ shown") while 300 rows
// existed, which read as a claim about what was on screen.
const RENDER_LIMIT = 300;

function latestPartyId(p) {
  for (let i = p.e.length - 1; i >= 0; i--) if (p.e[i].p) return p.e[i].p;
  return null;
}

//: The people a search and the facets leave: those with the words side by
//: side first, so that „Vilniaus universitetas“ is not lost among everyone
//: who has a „Vilniaus“ and a „universitetas“. Without either it is
//: everybody, whose first rows the tables already carry.
function matchingPeople(words, f) {
  if (!words.length && !f.any) {
    return LIST.ready
      ? { rows: INDEX.people, total: INDEX.people.length }
      : { rows: FIRST_PEOPLE, total: INDEX.stats.persons };
  }
  if (words.length) foldNames(INDEX.people.length);
  const phrase = words.join(" ");
  const rows = [], scattered = [];
  for (const p of INDEX.people) {
    if (personMatches(p, words, f)) (words.length < 2 || saysOf(p, phrase) ? rows : scattered).push(p);
  }
  return { rows: rows.concat(scattered), total: rows.length + scattered.length };
}

function renderList() {
  if (unreadFilters && LIST.ready) buildFilters();
  updateFilterToggle();
  if (!INDEX) return;
  const words = searchWords();
  const f = activeFilters();
  const countLine = document.getElementById("count");
  // Here as well as on typing: a word may be in the box before this script is.
  if (words.length) wantWorkplaces();
  if ((words.length || f.any || unreadFilters) && !LIST.ready) {
    // The rows on screen stay until there is an answer to replace them with.
    countLine.textContent = "kraunama…";
    listAwaited = true;
    wantList();
    return;
  }
  listAwaited = false;
  const { rows, total } = matchingPeople(words, f);
  const shown = Math.min(rows.length, RENDER_LIMIT);
  // Workplaces are their own file, asked for by the first search.
  const searching = words.length > 0 && WORKPLACES.loading;
  countLine.textContent = listFailed ? "" : `rasta ${fmtInt(total)}` +
    (shown < total ? ` · rodoma ${fmtInt(shown)}` : "") +
    (searching ? " · ieškoma darbovietėse…" : "") +
    (words.length && !WORKPLACES.ready && !searching && workplacesFailedAt !== null ? " · darbovietėse ieškoti nepavyko" : "");
  const frag = document.createDocumentFragment();
  for (const p of rows.slice(0, RENDER_LIMIT)) {
    const div = document.createElement("div");
    div.className = p.pid === activePid ? "row active" : "row";
    div.dataset.key = p.pid;
    const box = document.createElement("input");
    box.type = "checkbox";
    box.className = "cmpbox";
    box.title = "Pažymėti palyginimui";
    // ARIA gives a role="button" element presentational children, so inside
    // the old row this checkbox had no exposed role, name or checked state
    // (issue #147). It is a checkbox in a plain row now, and it says whom it
    // would compare.
    box.setAttribute("aria-label", `Pažymėti palyginimui: ${p.n}`);
    box.checked = compareSet.has(p.pid);
    box.addEventListener("change", () => {
      if (box.checked) compareSet.set(p.pid, p);
      else compareSet.delete(p.pid);
      updateCompareBar();
    });
    // The name is a real link to the person's own URL: Enter opens them,
    // Space is left to the checkbox, and a middle click or ⌘-click opens a
    // second person in a new tab. Navigation goes through the router, so one
    // path serves a click, a shared link, and the Back button.
    const main = document.createElement("a");
    main.className = "rowmain";
    main.href = personPath(p);
    const nm = document.createElement("span"); nm.className = "nm"; nm.textContent = p.n;
    const bd = document.createElement("span"); bd.className = "bd";
    bd.textContent = p.b ? `· ${p.b}` : "· gimimo data nežinoma";
    main.append(nm, " ", bd);
    const partyId = latestPartyId(p);
    if (partyId) {
      const pt = partyNode(partyId, { start: true }); pt.classList.add("pt");
      main.appendChild(pt);
    }
    const cnt = document.createElement("span");
    cnt.className = "cnt";
    cnt.textContent = `Rinkimų: ${p.e.length}`;
    const mark = document.createElement("label");
    mark.className = "cmpmark";
    mark.append(box);
    div.append(mark, main, cnt);
    main.addEventListener("keydown", (ev) => {
      const move = (row) => row && row.querySelector(".rowmain");
      if (ev.key === "ArrowDown" && move(div.nextElementSibling)) {
        ev.preventDefault(); move(div.nextElementSibling).focus();
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        const previous = move(div.previousElementSibling);
        if (previous) previous.focus();
        else document.getElementById("search").focus();
      }
    });
    frag.appendChild(div);
  }
  const results = document.getElementById("results");
  // A redraw behind someone who is on a row leaves them there.
  const active = results.contains(document.activeElement) ? document.activeElement : null;
  const held = active && active.closest(".row");
  const { scrollTop } = results;
  const heldTop = held && held.offsetTop;
  results.replaceChildren(frag);
  const again = held && [...results.children].find(row => row.dataset.key === held.dataset.key);
  if (again) {
    // At the same height, whatever came in above it, and nothing else moves:
    // a phone may be showing the person this row opened.
    results.scrollTop = scrollTop + again.offsetTop - heldTop;
    again.querySelector(active.matches(".cmpbox") ? ".cmpbox" : ".rowmain").focus({ preventScroll: true });
  } else if (active) {
    (results.querySelector(".rowmain") || document.getElementById("search")).focus({ preventScroll: true });
  }
  if (!rows.length && !searching) {
    const empty = document.createElement("div");
    empty.className = "empty-results";
    const title = document.createElement("strong");
    title.textContent = "Kandidatų nerasta";
    const message = document.createElement("p");
    message.textContent = "Pabandykite kitą vardą arba sumažinkite taikomų filtrų skaičių.";
    const reset = document.createElement("button");
    reset.type = "button";
    reset.textContent = "Išvalyti paiešką ir filtrus";
    reset.addEventListener("click", resetFilters);
    empty.append(title, message, reset);
    results.appendChild(empty);
  }
}

function updateCompareBar() {
  const bar = document.getElementById("cmpbar");
  bar.hidden = compareSet.size === 0;
  const n = compareSet.size;
  document.getElementById("cmpcount").textContent =
    `pažymėta: ${n} ${plural(n, "asmuo", "asmenys", "asmenų")}`;
  document.getElementById("cmpGo").disabled = n < 2;
}

// ---------------------------------------------------------------------------
// CSV export of the current selection (issue #87). Runs the same predicate
// as the list but uncapped, one row per matching (person, candidacy) pair;
// with no candidacy filter active a matched person exports whole. Semicolon
// separated and BOM-prefixed, which is what lt-LT Excel expects.
// ---------------------------------------------------------------------------

function exportCSV() {
  const words = searchWords();
  if (words.length) foldNames(INDEX.people.length);
  const f = activeFilters();
  const header = [
    // `rinkimai` is the slug, and `rinkimu_pavadinimas` its registry name:
    // the nominator column pair has had both since #82, while the election
    // — the column a reader groups by — had only the id (issue #149).
    "pid", "vardas_pavarde", "gimimo_data", "rinkimai", "rinkimu_pavadinimas", "data",
    "pareigos", "savivaldybe", "apygarda", "partijos_id", "partija", "isrinktas", "isrinktas_kaip",
    "pirmumo_balsai", "balsai_apygardoje",
    "issilavinimas",
    "turtas_eur", "pinigines_lesos_eur", "pajamos_eur",
    "turtas_ir_lesos_eur", "deklaruota_litais", "tik_darbo_santykiu_pajamos",
    "darboviete",
    // Issue #162: the declared nationality's group, and the candidacy's
    // campaign -- its declared donations *and* how many candidacies share
    // them, because a party campaign's total is its whole list's.
    "tautybe", "kampanijos_aukos_eur", "kampanijos_kandidatavimu",
    // What the page says beside the amounts: a declaration without the
    // spouse's assets, the column whose figure another one of the form
    // contradicts, and an income stated after tax.
    "deklaracija_be_sutuoktinio", "priestaringa_suma", "pajamos_atskaicius_mokescius",
  ];
  const amounts = ["turtas_eur", "pinigines_lesos_eur", "pajamos_eur", "turtas_ir_lesos_eur"];
  const rows = [header];
  for (const p of INDEX.people) {
    if (!personMatches(p, words, f)) continue;
    for (const e of p.e) {
      if (f.any && !candidacyMatches(e, f)) continue;
      const m = e.m || [];
      const campaign = e.ck != null ? (INDEX.campaigns || [])[e.ck] : null;
      rows.push([
        p.pid, p.n, p.b || "",
        e.id,
        (ELECTIONS.get(e.id) || {}).name || (ELECTIONS.get(e.id) || {}).shortName || "",
        (ELECTIONS.get(e.id) || {}).date || "",
        roleLabel(e),
        e.sv != null ? INDEX.municipalities[e.sv] : "",
        e.ap != null ? (INDEX.constituencies || [])[e.ap] : "",
        e.p || "", e.p ? ((INDEX.parties[e.p] || {}).n || "") : "",
        e.w === true ? "taip" : e.w === false ? "ne" : "",
        electedLabel(e),
        e.v ?? "", e.cv ?? "",
        e.ed ? ((INDEX.educationLevels || [])[e.ed - 1] || {}).label || "" : "",
        csvMoney(m[0]), csvMoney(m[1]), csvMoney(m[2]), csvMoney(m[3]),
        e.lt ? "taip" : "", e.ds ? "taip" : "",
        e.wp || "",
        e.tb != null ? ((INDEX.nationalities || [])[e.tb] || {}).label || "" : "",
        campaign && campaign.d != null ? csvMoney(campaign.d) : "",
        campaign ? campaign.n : "",
        e.vg ? "taip" : "", (e.me || []).map(series => amounts[series]).join(", "),
        m[2] != null && incomeIsNet(e.id) ? "taip" : "",
      ]);
    }
  }
  const body = rows.map(r => r.map(csvField).join(";")).join("\r\n");
  const blob = new Blob(["\ufeff" + body], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "vrk-atranka.csv";
  a.click();
  URL.revokeObjectURL(a.href);
}

// A failed record must degrade to an error note on its card — never hang the
// whole person page (one 404 used to reject the Promise.all silently).
//
// no-cache because the staleness it guards against is not theoretical: records are rewritten in place when a
// parser gains a field — the 1996-1997 declarations were backfilled into
// existing files — and a browser holding the pre-backfill copy showed empty
// asset rows against a corpus that had the figures, with no way to tell the
// difference from "never declared". Revalidating every time is enough: a
// rewrite moves the file's mtime, so the If-Modified-Since check misses and
// the new body comes back; only an untouched record is answered with a 304.
async function fetchRecord(e) {
  const file = recordFile(e);
  if (!recordCache.has(file)) {
    recordCache.set(
      file,
      fetch("/" + file, { cache: "no-cache" })
        .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
        .catch(err => { recordCache.delete(file); return { _error: `${file}: ${err.message || err}` }; })
    );
  }
  return recordCache.get(file);
}

// ---------------------------------------------------------------------------
// Concept resolution — the JS twin of field_coverage.concept_value, and held
// to it by tests/test_dashboard_concept_rows.py. "Filled" is not truthiness
// (0 is a declared amount, false a real answer); a path is relative to
// `normalized` and falls back to the record root for the hoisted sections; a
// list met mid-path fans out over its entries; a concept's mapping may be a
// list of alternative paths, first filled one wins.
// ---------------------------------------------------------------------------

// {mapped, value}: mapped=false means the concept map lists no path for this
// election — the form never asked — which the table shows apart from an
// answer the form invited and did not get.
function resolveConcept(record, electionId, conceptId) {
  const spec = CONCEPTS[conceptId];
  const mapping = spec && spec.paths ? spec.paths[electionId] : null;
  if (mapping == null) return { mapped: false, value: null };
  const paths = Array.isArray(mapping) ? mapping : [mapping];
  for (const path of paths) {
    const segments = path.split(".");
    let value = walkValue(record.normalized || {}, segments);
    if (value == null && ROOT_SECTIONS.has(segments[0])) value = walkValue(record, segments);
    if (value != null) return { mapped: true, value };
  }
  return { mapped: true, value: null };
}

// Resolve one comparison row against one record: the row's concept, then its
// era-fallback concepts. A derived row resolves nothing here — its formatter
// reads the whole record.
function resolveRow(row, record, electionId) {
  if (row.derived) return { mapped: true, value: null };
  let mapped = false;
  for (const conceptId of [row.concept, ...(row.fallbacks || [])]) {
    const res = resolveConcept(record, electionId, conceptId);
    mapped = mapped || res.mapped;
    if (res.value != null) return { mapped: true, value: res.value };
  }
  return { mapped, value: null };
}

function rowLabel(row) {
  return row.label || CONCEPT_LABELS[row.concept] || deslug(row.concept);
}

function compactValue(v) {
  if (v == null || v === "") return null;
  if (typeof v === "boolean") return v ? "taip" : "ne";
  if (typeof v !== "object") return String(v);
  if (Array.isArray(v)) {
    const parts = v.map(compactValue).filter(Boolean);
    return parts.length ? parts.join("; ") : null;
  }
  const parts = Object.entries(v)
    .map(([k, x]) => { const c = compactValue(x); return c == null ? null : `${labelFor(k)}: ${c}`; })
    .filter(Boolean);
  return parts.length ? parts.join("; ") : null;
}

// Source links out of a `nuorodos` list — only http(s), textContent only.
function appendSourceLinks(dd, nuorodos) {
  for (const url of Array.isArray(nuorodos) ? nuorodos : []) {
    if (typeof url !== "string" || !/^https?:\/\//.test(url)) continue;
    dd.appendChild(document.createTextNode(" "));
    const a = document.createElement("a");
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener";
    a.textContent = "šaltinis";
    dd.appendChild(a);
  }
}

// A link to the candidate's page on vrk.lt, or null without a usable address.
// It is named for what VRK keeps there: the questionnaire, a data page in
// 1996-2000, or one list of all the candidates (president, 2002 and 2004).
function vrkPageLink(record) {
  let url;
  try { url = new URL(record.source.candidateSourceUrl); } catch { return null; }
  if (!/^https?:$/.test(url.protocol) || !/(^|\.)vrk\.lt$/.test(url.hostname)) return null;
  const page = /anketa/i.test(url.pathname) ? "Anketa"
    : /\/kandidatai[^/]*$/.test(url.pathname) ? "Kandidatų sąrašas"
    : "Kandidato duomenys";
  const a = document.createElement("a");
  a.href = url.href;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  a.className = "external-link";
  a.textContent = `${page} VRK svetainėje`;
  return a;
}

// Wide tables and charts scroll inside a `.tablewrap`, which fades its
// content at an edge that has more to show (issue #190). The fade is a CSS
// mask, so it needs no colour to match whatever panel or page is behind it;
// this marks which side has more, and how wide a sticky first column is so
// the left fade starts after it. A wrapper that fits gets no fade at all.
const scrollWraps = new ResizeObserver(entries => {
  for (const { target } of entries) measureScrollWrap(target.closest(".tablewrap"));
});
const scrollWrapContent = new WeakSet();

function updateScrollWrap(wrap) {
  const max = wrap.scrollWidth - wrap.clientWidth;
  wrap.toggleAttribute("data-more-left", max > 1 && wrap.scrollLeft > 1);
  wrap.toggleAttribute("data-more-right", max > 1 && wrap.scrollLeft < max - 1);
  // Measured at every scroll: a ranking's name column is the second one, and
  // moves until the rank before it has gone.
  const table = wrap.querySelector(":scope > table");
  const cell = table?.rows[0]?.cells[table.classList.contains("ranking") ? 1 : 0];
  const sticky = cell && getComputedStyle(cell).position === "sticky"
    ? cell.getBoundingClientRect().right - wrap.getBoundingClientRect().left : 0;
  wrap.style.setProperty("--sticky", `${Math.max(0, Math.round(sticky))}px`);
}

function measureScrollWrap(wrap) {
  if (!wrap) return;
  // Tables are often filled after the wrapper exists, and a table that grows
  // inside a wrapper of the same size resizes only itself.
  const content = wrap.firstElementChild;
  if (content && !scrollWrapContent.has(content)) { scrollWrapContent.add(content); scrollWraps.observe(content); }
  // A classic scrollbar is part of the box the mask covers; keep it opaque.
  wrap.style.setProperty("--bar", `${wrap.offsetHeight - wrap.clientHeight}px`);
  wrap.style.setProperty("--vbar", `${wrap.offsetWidth - wrap.clientWidth}px`);
  updateScrollWrap(wrap);
}

function watchScrollWrap(wrap) {
  wrap.addEventListener("scroll", () => updateScrollWrap(wrap), { passive: true });
  scrollWraps.observe(wrap);
  return wrap;
}

function makeScrollWrap(content) {
  const wrap = document.createElement("div"); wrap.className = "tablewrap";
  if (content) wrap.appendChild(content);
  return watchScrollWrap(wrap);
}

// A long table shows its first `shown` rows and a "Rodyti dar N" button
// under it, N being the rows it hides (issue #199, shared with the campaign lists of #210). `wrap` is a
// makeScrollWrap holding the table; a table that fits comes back as is.
function truncateRows(wrap, shown) {
  const table = wrap.querySelector(":scope > table");
  const rows = table && table.tBodies[0] ? [...table.tBodies[0].rows] : [];
  if (rows.length <= shown) return wrap;
  const extra = rows.slice(shown);
  for (const tr of extra) tr.hidden = true;
  const more = document.createElement("button");
  more.type = "button"; more.className = "showall";
  const label = `Rodyti dar ${fmtInt(extra.length)}`;
  more.textContent = label;
  more.setAttribute("aria-expanded", "false");
  more.addEventListener("click", () => {
    const open = more.getAttribute("aria-expanded") !== "true";
    for (const tr of extra) tr.hidden = !open;
    more.setAttribute("aria-expanded", String(open));
    more.textContent = open ? "Rodyti mažiau" : label;
    if (!open) wrap.scrollIntoView({ block: "nearest" });
  });
  const out = document.createDocumentFragment();
  out.append(wrap, more);
  return out;
}

// The record keys behind the pirmumo-balsai and apygardos-balsai concepts
// (docs/concept-map.json). The opened card printed them as a raw `11541`
// once the card header stopped repeating them (issue #204); the rest of the
// record's numbers -- list positions, ids, rating scores -- stay verbatim.
const VOTE_COUNT_KEYS = new Set(["pirmumoBalsai", "teigiami-balsai", "sarasoBalsai", "saraso-balsai"]);
const VOTE_COUNT_PARENTS = {
  vienmandatesBalsai: "isViso", vienmandatesBalsai2: "isViso", turai: "balsai",
};

function isVoteCount(key, parent) {
  return VOTE_COUNT_KEYS.has(key) || (parent != null && VOTE_COUNT_PARENTS[parent] === key);
}

function isPlainObject(x) {
  return x != null && typeof x === "object" && !Array.isArray(x);
}

// An object with at least one cell that would render as a nested list or
// table (issue #210).
function isRecordRow(row) {
  return isPlainObject(row) && Object.values(row).some(x =>
    (isPlainObject(x) && Object.keys(x).length) || (Array.isArray(x) && x.some(isPlainObject)));
}

// The file a document URL names, for its link text; the host when the path
// has none.
function urlFileName(url) {
  try {
    const u = new URL(url);
    const last = u.pathname.split("/").filter(Boolean).pop();
    return last ? decodeURIComponent(last) : u.host;
  } catch { return url; }
}

// `key` is the field's own key and `parent` the key of the object or list
// holding it, so the vote counts above can be told from other numbers.
function renderValue(v, key = null, parent = null) {
  if (v == null || v === "") { const s = document.createElement("span"); s.textContent = "—"; s.style.color = "var(--muted)"; return s; }
  if (typeof v === "boolean") { const s = document.createElement("span"); s.textContent = v ? "taip" : "ne"; return s; }
  if (Number.isInteger(v) && isVoteCount(key, parent)) { const s = document.createElement("span"); s.textContent = fmtInt(v); return s; }
  if (typeof v !== "object") {
    const text = String(v);
    // 17 record keys hold a bare http(s) URL, and 802 of a 1,329-record
    // sample (60.3 %) print at least one as an 88-character string —
    // although `appendSourceLinks` has rendered the `nuorodos` shape as
    // anchors all along (issue #149).
    if (/^https?:\/\/\S+$/.test(text)) {
      const a = document.createElement("a");
      a.href = text;
      a.textContent = text;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.className = "record-url";
      return a;
    }
    const s = document.createElement("span"); s.textContent = text; return s;
  }
  if (Array.isArray(v)) {
    // A list of document links (a campaign's report and contract files) as
    // anchors named by their file, not 200-character URLs joined by "; ".
    if (v.length && v.every(x => typeof x === "string" && /^https?:\/\/\S/.test(x))) {
      const s = document.createElement("span");
      v.forEach((url, i) => {
        if (i) s.append(document.createElement("br"));
        const a = document.createElement("a");
        a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer";
        a.className = "record-url";
        a.textContent = urlFileName(url);
        s.append(a);
      });
      return s;
    }
    if (v.every(x => x == null || typeof x !== "object")) {
      const s = document.createElement("span"); s.textContent = v.filter(x => x != null).join("; ") || "—"; return s;
    }
    // A single row whose cells hold objects or lists is one record, not a
    // table (issue #210): the campaign participant rendered as one row of 10
    // columns, 3,992 × 7,908 px, every cell stretched to its tallest
    // neighbour's nested tables. It reads as the key-value list an object
    // gets; a row of plain values, or two rows of anything, stays a table.
    if (v.length === 1 && isRecordRow(v[0])) return renderValue(v[0], key, parent);
    const keys = [...new Set(v.flatMap(x => (x && typeof x === "object" && !Array.isArray(x)) ? Object.keys(x) : []))];
    const t = document.createElement("table"); t.className = "rec";
    t.innerHTML = "<thead><tr></tr></thead><tbody></tbody>";
    for (const k of keys) { const th = document.createElement("th"); th.textContent = labelFor(k); t.tHead.rows[0].appendChild(th); }
    for (const item of v) {
      const tr = t.tBodies[0].insertRow();
      for (const k of keys) tr.insertCell().appendChild(renderValue(item && typeof item === "object" ? item[k] : item, k, key));
    }
    const wrap = makeScrollWrap(t);
    return wrap;
  }
  if (Object.keys(v).every(k => ANSWER_PARTS.has(k))) {
    const parts = Object.values(v).filter(isFilledValue);
    if (parts.length < 2) return renderValue(parts[0], key, parent);
    const div = document.createElement("div");
    div.append(...parts.map(part => renderValue(part, key, parent)));
    return div;
  }
  const dl = document.createElement("dl");
  for (const [k, x] of Object.entries(v)) {
    if (k === "nuotrauka") continue; // rendered as the header photo instead
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    // profilis.kita entries print their own page label; use it over the slug.
    if (x && typeof x === "object" && !Array.isArray(x)
        && typeof x.pavadinimas === "string" && "reiksme" in x) {
      dt.textContent = x.pavadinimas;
      dd.appendChild(renderValue(x.reiksme));
      appendSourceLinks(dd, x.nuorodos);
    } else {
      dt.textContent = labelFor(k);
      dd.appendChild(renderValue(x, k, key));
    }
    dl.append(dt, dd);
  }
  return dl;
}

// The campaign participant section (issue #210). It is usually not the
// candidate's own campaign: 98 participants -- a party's list campaign each
// -- are shared by 15,568 of the 20,199 candidacies with one, the largest by
// 2,414, so the same donor list repeated on every page of the list. The
// section says whose campaign it is, sums it up, and keeps its donations,
// reports, contracts and decisions in closed lists.
//: Rows a campaign list shows before "Rodyti dar N".
const CAMPAIGN_SHOWN = 10;
//: Keys the campaign layout places itself; any other key is listed as is.
const CAMPAIGN_KEYS = new Set([
  "statusas", "registravimo-data", "sprendimo-numeris", "atstovauja",
  "kontaktai", "izdininkas", "auditorius",
  "aukos-pagal-sekcija", "finansavimo-ataskaitos", "sutartys", "sprendimai",
]);
//: A contact block's fields in the order they print, one per line. The
//: phone and e-mail are absent from the public build (#142), and a block
//: with nothing left prints no row at all.
const CONTACT_FIELDS = ["vardas-pavarde", "imones-pavadinimas", "imones-kodas", "telefonas-pasiteirauti", "telefonas", "el-pastas"];

function campaignOwner(e) {
  const { campaign } = e;
  if (!campaign) return null;
  const line = document.createElement("p"); line.className = "campaign-owner";
  if (!(campaign.n > 1)) { line.textContent = "Kandidato kampanija"; return line; }
  const year = ((ELECTIONS.get(e.id) || {}).date || "").slice(0, 4);
  const shared = `${year ? `${year} – ` : ""}bendra ${fmtInt(campaign.n)} ${plural(campaign.n, "kandidatui", "kandidatams", "kandidatų")}`;
  if (e.p) line.append("Iškėlėjo kampanija: ", partyNode(e.p), `, ${shared}`);
  else line.textContent = `Bendra kampanija, ${shared}`;
  return line;
}

function contactLines(block) {
  if (!isPlainObject(block)) return null;
  const lines = CONTACT_FIELDS.filter(k => isFilledValue(block[k])).map(k =>
    k === "imones-kodas" ? `Įmonės kodas ${block[k]}` : String(block[k]));
  return lines.length ? lines.join("\n") : null;
}

// One closed list: "<title> (<count>)", its content built only when opened.
function campaignList(title, count, build) {
  const det = document.createElement("details"); det.className = "campaign-list";
  const sum = document.createElement("summary");
  sum.textContent = `${title} (${fmtInt(count)})`;
  det.appendChild(sum);
  det.addEventListener("toggle", () => {
    if (det.open && det.childElementCount === 1) det.appendChild(build());
  });
  return det;
}

function campaignTable(rows, key) {
  const wrap = renderValue(rows, key);
  return wrap.classList.contains("tablewrap") ? truncateRows(wrap, CAMPAIGN_SHOWN) : wrap;
}

// The donation sections: each its own table under its VRK title, then its
// totals -- VRK's own sums, a `totals` object from 2019 or the earlier
// `suvestine` rows.
function donationSections(sections) {
  const out = document.createElement("div");
  for (const [key, section] of sections) {
    const block = document.createElement("div"); block.className = "campaign-subsection";
    const records = Array.isArray(section.records) ? section.records : [];
    const h = document.createElement("h3");
    h.textContent = `${section.title || labelFor(key)}${records.length ? ` (${fmtInt(records.length)})` : ""}`;
    block.appendChild(h);
    for (const note of [section.message, section.status]) {
      if (!isFilledValue(note) || typeof note !== "string") continue;
      const p = document.createElement("p"); p.className = "aggnote"; p.textContent = note;
      block.appendChild(p);
    }
    if (records.length) block.appendChild(campaignTable(records, key));
    if (isPlainObject(section.totals)) {
      const dl = document.createElement("dl"); dl.className = "campaign-totals";
      for (const [k, x] of Object.entries(section.totals)) {
        if (typeof x !== "number") continue;
        const dt = document.createElement("dt"); dt.textContent = labelFor(k);
        const dd = document.createElement("dd"); dd.textContent = fmtEUR(x);
        dl.append(dt, dd);
      }
      if (dl.childElementCount) block.appendChild(dl);
    } else if (Array.isArray(section.suvestine) && section.suvestine.length) {
      block.appendChild(campaignTable(section.suvestine, "suvestine"));
    }
    out.appendChild(block);
  }
  return out;
}

function renderCampaign(value, e) {
  // Not the participant shape (one object in a list): the generic layout.
  if (!Array.isArray(value) || value.length !== 1 || !isPlainObject(value[0])) return renderValue(value, "politines-kampanijos-dalyvio-duomenys");
  const entry = value[0];
  const out = document.createElement("div"); out.className = "campaign";
  const owner = campaignOwner(e);
  if (owner) out.appendChild(owner);

  const dl = document.createElement("dl"); dl.className = "campaign-summary";
  const row = (label, content) => {
    if (content == null) return;
    const dt = document.createElement("dt"); dt.textContent = label;
    const dd = document.createElement("dd");
    dd.append(content);
    dl.append(dt, dd);
  };
  for (const k of ["statusas", "registravimo-data", "sprendimo-numeris"]) {
    if (isFilledValue(entry[k])) row(labelFor(k), String(entry[k]));
  }
  const rep = entry.atstovauja;
  if (isPlainObject(rep) && isFilledValue(rep.pavadinimas)) {
    let node = document.createTextNode(rep.pavadinimas);
    if (typeof rep.nuoroda === "string" && /^https?:\/\//.test(rep.nuoroda)) {
      node = document.createElement("a");
      node.href = rep.nuoroda; node.target = "_blank"; node.rel = "noopener noreferrer";
      node.textContent = rep.pavadinimas;
    }
    row("Atstovauja", node);
  }
  row("Kontaktai", contactLines(entry.kontaktai));
  row("Iždininkas", contactLines(entry.izdininkas));
  row("Auditorius", contactLines(entry.auditorius));

  const sections = Object.entries(isPlainObject(entry["aukos-pagal-sekcija"]) ? entry["aukos-pagal-sekcija"] : {})
    .filter(([, s]) => isPlainObject(s) && Object.keys(s).length);
  const accepted = sections.find(([k]) => k === "gautos-ir-priimtos-aukos" || k === "aukotoju-sarasas");
  const acceptedCount = accepted && Array.isArray(accepted[1].records) ? accepted[1].records.length : 0;
  const donationCount = sections.reduce((n, [, s]) => n + (Array.isArray(s.records) ? s.records.length : 0), 0);
  const listOf = k => (Array.isArray(entry[k]) ? entry[k] : []);
  const reports = listOf("finansavimo-ataskaitos");
  const contracts = listOf("sutartys");
  const decisions = listOf("sprendimai");
  const audits = isPlainObject(entry.auditorius) && Array.isArray(entry.auditorius.ataskaitos) ? entry.auditorius.ataskaitos : [];

  // The sum is the index's (its campaigns[].d, scraper/shared/
  // kampanija.py donation_total_eur), so this page and the statistics agree.
  const { campaign } = e;
  const totals = [];
  if (accepted || (campaign && campaign.d != null)) {
    totals.push(`${fmtInt(acceptedCount)} ${plural(acceptedCount, "gauta auka", "gautos aukos", "gautų aukų")}` +
      (campaign && campaign.d != null ? `, ${fmtEUR(campaign.d)}` : ""));
  }
  if (reports.length) totals.push(`${fmtInt(reports.length)} ${plural(reports.length, "finansavimo ataskaita", "finansavimo ataskaitos", "finansavimo ataskaitų")}`);
  if (contracts.length) totals.push(`${fmtInt(contracts.length)} ${plural(contracts.length, "sutartis", "sutartys", "sutarčių")}`);
  if (totals.length) row("Iš viso", totals.join(" · "));

  for (const [k, x] of Object.entries(entry)) {
    if (CAMPAIGN_KEYS.has(k) || !isFilledValue(x)) continue;
    row(labelFor(k), renderValue(x, k, "politines-kampanijos-dalyvio-duomenys"));
  }
  if (dl.childElementCount) out.appendChild(dl);

  if (sections.length) out.appendChild(campaignList("Aukos", donationCount, () => donationSections(sections)));
  if (reports.length) out.appendChild(campaignList("Finansavimo ataskaitos", reports.length, () => campaignTable(reports, "finansavimo-ataskaitos")));
  if (contracts.length) out.appendChild(campaignList("Sutartys", contracts.length, () => campaignTable(contracts, "sutartys")));
  if (decisions.length) out.appendChild(campaignList("Sprendimai", decisions.length, () => campaignTable(decisions, "sprendimai")));
  if (audits.length) out.appendChild(campaignList("Auditoriaus ataskaitos", audits.length, () => campaignTable(audits, "ataskaitos")));
  return out;
}

// A record that would not load, said out loud. Every view that fetches
// records uses this one: the comparison view used to drop failures on the
// floor (`records.filter(([, r]) => !r._error)`) and render 16 rows of em
// dashes over them, so a reader concluded those people had answered nothing
// — and the two index-derived rows above still looked authoritative. Neither
// the trailing-slash bug nor a data-less checkout is hypothetical; both
// produce exactly that page (issue #148).
function failureBanner(failed) {
  if (!failed.length) return null;
  console.warn("VRK įrašų nepavyko įkelti", failed.map(([, r]) => r._error));
  const warn = document.createElement("div");
  warn.setAttribute("role", "alert");
  warn.className = "record-warning";
  warn.textContent =
    `Nepavyko įkelti ${failed.length} ${plural(failed.length, "įrašo", "įrašų", "įrašų")}. ` +
    "Žemiau rodomi tik įkelti įrašai, o tušti langeliai nereiškia, kad nebuvo atsakyta. " +
    "Bandykite atverti šį vaizdą dar kartą.";
  return warn;
}

function partyNameOf(e) {
  if (!e.p) return null;
  return partyText(INDEX.parties, e.p, { start: true });
}

// A nominator's label as a node (issue #189): the short label, a muted type
// word before a coalition's, and the full legal name on hover -- as a native
// title unless the caller gives it a custom tooltip (issue #200).
function partyNode(id, { title = true, start = false } = {}) {
  const party = INDEX.parties[id];
  const span = document.createElement("span");
  if (title) span.title = partyTitle(INDEX.parties, id);
  const word = partyTypeWord(party);
  if (word) {
    const type = document.createElement("span"); type.className = "ptype";
    type.textContent = start ? capitalize(word) : word;
    span.append(type, " ");
  }
  const name = document.createElement("span"); name.className = "pname";
  name.textContent = party ? party.n : id;
  span.append(name);
  return span;
}

// What a nominator tooltip says (issue #200), in at most three short lines:
// the full legal name; a coalition's members by short name (`nr`, issue #189)
// when its shown name is a brand that does not already list them; and the
// elections the run covers, grouped by kind. The type word is already on the
// line itself.

function nominatorTip(run) {
  const party = INDEX.parties[run.id];
  const out = document.createDocumentFragment();
  const name = document.createElement("strong");
  name.textContent = partyTitle(INDEX.parties, run.id);
  out.append(name);
  const members = ((party && party.nr) || []).map(m => INDEX.parties[m]).filter(Boolean).map(m => m.n);
  const shown = partyText(INDEX.parties, run.id);
  if (members.length && !members.every(m => shown.includes(m))) {
    const line = document.createElement("span"); line.className = "tip-muted";
    line.textContent = members.join(" + ");
    out.append(line);
  }
  const elections = electionKinds(run.elections || [], ELECTIONS);
  if (elections) {
    const line = document.createElement("span"); line.className = "tip-muted";
    line.textContent = elections;
    out.append(line);
  }
  return out;
}

// The header's nominator line: one item per run with its years, joined by
// arrows, each item with its tooltip (issue #200). A long line folds its
// middle behind a bare "…" (issue #198), which gives way to it for good
// (issue #222). The focus goes to what came, so a keyboard user is not left
// on a control that just disappeared.
function nominatorLine(runs) {
  const line = document.createElement("div");
  line.className = "meta parties";
  const item = run => {
    const node = partyNode(run.id, { title: false });
    node.classList.add("pitem");
    const years = runYears(run);
    if (years) {
      const span = document.createElement("span"); span.className = "pyears";
      span.textContent = years;
      node.append(" ", span);
    }
    // Only the name opens the tooltip, not the type word or the years.
    attachTooltip(node.querySelector(".pname"), nominatorTip(run));
    return node;
  };
  const { head, hidden, tail } = collapseRuns(runs);
  head.forEach((run, i) => line.append(...(i ? [" → "] : []), item(run)));
  if (!hidden.length) return line;

  const more = document.createElement("span");
  const open = document.createElement("button");
  open.type = "button"; open.className = "pfold-toggle";
  open.textContent = "…";
  // The bare ellipsis is enough to see; a screen reader still hears the count.
  open.setAttribute("aria-label", `Rodyti dar ${hidden.length}`);
  open.addEventListener("click", () => {
    closeTooltip();
    const fold = document.createElement("span");
    fold.className = "pfold"; fold.tabIndex = -1;
    for (const run of hidden) fold.append(" → ", item(run));
    more.replaceWith(fold);
    fold.focus();
  });
  more.append(" → ", open);
  line.append(more);
  tail.forEach(run => line.append(" → ", item(run)));
  return line;
}

function clearActiveRows() {
  markActiveRow(null);
}

//: The row of the person on screen, kept through every redraw of the list.
let activePid = null;
function markActiveRow(pid) {
  activePid = pid;
  for (const el of document.querySelectorAll(".row")) el.classList.toggle("active", el.dataset.key === pid);
}

//: The person's web portrait (issue #187): one 192x256 WebP per person,
//: requested only when the index says it exists (`ph`, issue #185), with the
//: portrait set's version as the query so the server can cache it for good.
//: It decodes off-DOM and is inserted only on success, so a failed load never
//: shows the sized, bordered box; the token check keeps a late photo off
//: whichever page replaced this one.
function loadPortrait(p) {
  if (!p.ph) return null;
  const img = new Image();
  img.alt = "";
  img.width = 96;
  img.height = 128;
  const v = INDEX.portraits && INDEX.portraits.v;
  img.src = `/portraits/${encodeURIComponent(p.pid)}.webp${v ? `?v=${encodeURIComponent(v)}` : ""}`;
  return img.decode().then(() => img, () => null);
}

async function showPortrait(head, portrait, token) {
  const img = await portrait;
  if (img && token === renderToken) head.prepend(img);
}

//: What the votes chart (lib/votes-chart.js) takes from this page.
const VOTES_PAGE = {
  electionLabel: electionShortName,
  partyLabel: (id) => partyText(INDEX.parties, id, { start: true }),
  makeScrollWrap,
  watchScrollWrap,
};

async function showPerson(p) {
  const token = ++renderToken;
  setActiveView("overviewBtn");
  // The URL is the router's business, not this function's.
  markActiveRow(p.pid);
  setTitle(p.n);
  const root = document.getElementById("person");
  root.innerHTML = `<div class="loading">Kraunami įrašai (${p.e.length})…</div>`;
  // Started before the records: its URL needs nothing they hold.
  const portrait = loadPortrait(p);
  const records = await Promise.all(p.e.map(e => fetchRecord(e).then(r => [e, r])));
  if (token !== renderToken) return;
  const loaded = records.filter(([, r]) => !r._error);
  const failed = records.filter(([, r]) => r._error);
  // Presentation order must not reverse the chronological financial series.
  const newestLoaded = [...loaded].reverse();

  // Measured while the pane still has its height: read once it is empty, it
  // laid out a page too short to stay scrolled to it, and on a tall phone the
  // view jumped back into the list.
  const width = availableWidth();
  root.innerHTML = "";
  const banner = failureBanner(failed);
  if (banner) root.appendChild(banner);
  const head = document.createElement("div"); head.className = "phead";
  // The newest election's portrait, chosen and shrunk at build time
  // (scripts/build_web_portraits.py): the records' own photos/ sidecars are
  // the full-resolution archive, not something this page loads.
  showPortrait(head, portrait, token);
  const hd = document.createElement("div");
  const heading = document.createElement("h1"); heading.textContent = p.n;
  const meta = document.createElement("div"); meta.className = "meta";
  const won = p.e.filter(e => e.w === true).length;
  const unknown = p.e.filter(e => e.w === undefined).length;
  meta.textContent = (p.b ? `Gimė ${p.b} · ` : "Gimimo data nežinoma · ") +
    `rinkimų: ${p.e.length}, laimėta: ${won}` +
    (unknown ? `, be rezultatų duomenų: ${unknown}` : "");
  hd.append(heading, meta);
  // Who fielded them, in time order (issue #195): consecutive candidacies
  // under one nominator merge into a run with its years, and a return to an
  // earlier nominator is a new run.
  const runs = nominatorRuns(p.e, INDEX.elections || []);
  if (runs.length) {
    hd.appendChild(nominatorLine(runs));
  }
  head.appendChild(hd); root.appendChild(head);
  const voted = voteSeries(records, INDEX);
  if (voted.length) {
    root.appendChild(votesRow("Balsai",
      voted.map(({ label, kind, slots }) => ({ label, kind, series: [{ name: p.n, slots }] })), VOTES_PAGE,
      { text: voteSummary(voted[0], electionShortName), strip: voted[0].slots }));
  }

  const tabs = document.createElement("div"); tabs.className = "tabs";
  root.appendChild(tabs);

  const paneE = document.createElement("div");
  for (const [e, r] of [...records].reverse()) {
    const card = document.createElement("details"); card.className = "ecard";
    if (records.length <= 3) card.open = true;
    const sum = document.createElement("summary");
    sum.textContent = electionName(e.id);
    if (e.p) {
      const party = partyNode(e.p, { start: true }); party.classList.add("party");
      sum.appendChild(party);
    }
    // No vote counts here (issue #204): a bare "11 541 pirmumo balsas" beside
    // the elected badge read as a headline result with no reference point.
    // The opened card lists them with their VRK source; the comparison and
    // statistics views put them in context.
    if (e.w === true) {
      const win = document.createElement("span"); win.className = "win";
      // A council-and-mayor candidacy says which office was won.
      win.textContent = "✓ išrinktas (-a)" + (rolesOf(e).length > 1 ? `: ${electedLabel(e)}` : "");
      sum.appendChild(win);
    }
    else if (e.w === undefined) { const na = document.createElement("span"); na.className = "nores"; na.textContent = "rezultatų duomenų nėra"; sum.appendChild(na); }
    card.appendChild(sum);
    const body = document.createElement("div"); body.className = "body";
    if (r._error) {
      const err = document.createElement("div"); err.className = "sec";
      err.textContent = `Nepavyko įkelti: ${r._error}`;
      body.appendChild(err);
    } else {
      const link = vrkPageLink(r);
      if (link) {
        const origin = document.createElement("p"); origin.className = "origin";
        origin.appendChild(link);
        body.appendChild(origin);
      }
      if (hasPlaces(e)) body.appendChild(placesLine(e, (INDEX.municipalities || [])[e.sv]));
      const sections = Object.entries(r.normalized || {});
      // The root kandidatavimas — the candidacy block from 2000 on — never
      // rendered anywhere: both panes iterated `normalized` alone (issue
      // #87). The archive families keep theirs inside normalized, so only
      // the root-held one needs appending.
      if (r.kandidatavimas && typeof r.kandidatavimas === "object" && !(r.normalized || {}).kandidatavimas) {
        sections.push(["kandidatavimas", r.kandidatavimas]);
      }
      for (const [sec, whole] of sections) {
        let val = hasPlaces(e) ? withoutPlaces(whole, sec) : whole;
        if (sec === "turto-ir-pajamu-deklaracijos") val = readableDeclaration(val, declaredInLitas(r));
        const wrap = document.createElement("div"); wrap.className = "sec";
        const h = document.createElement("h2"); h.textContent = labelFor(sec);
        wrap.appendChild(h);
        wrap.appendChild(sec === "politines-kampanijos-dalyvio-duomenys" ? renderCampaign(val, e) : renderValue(val, sec));
        body.appendChild(wrap);
      }
    }
    card.appendChild(body); paneE.appendChild(card);
  }

  const paneC = document.createElement("div");
  const cmpWrap = makeScrollWrap();
  const cmp = document.createElement("table"); cmp.className = "cmp";
  cmp.innerHTML = "<thead><tr><th>Laukas</th></tr></thead><tbody></tbody>";
  for (const [e] of newestLoaded) {
    const th = document.createElement("th");
    th.textContent = electionShortName(e.id);
    th.title = electionName(e.id);
    cmp.tHead.rows[0].appendChild(th);
  }
  for (const row of CONCEPT_ROWS) {
    const tr = cmp.tBodies[0].insertRow();
    const th = document.createElement("th"); th.textContent = rowLabel(row); tr.appendChild(th);
    for (const [e, r] of newestLoaded) {
      const { mapped, value } = resolveRow(row, r, e.id);
      const td = tr.insertCell();
      const c = conceptCell(row, value, r, e);
      td.textContent = c == null ? "—" : c;
      if (c == null) {
        td.className = mapped ? "null" : "null unmapped";
        const votes = VOTE_CONCEPTS.has(row.concept);
        if (!mapped) td.title = votes ? "Šių rinkimų tokių balsų duomenyse nėra" : "Šių rinkimų anketa šio lauko neskelbė";
        else if (votes) td.title = "Šio kandidato tokių balsų duomenyse nėra";
      }
      else if (row.format === moneyCell) td.style.fontVariantNumeric = "tabular-nums";
    }
  }
  cmpWrap.appendChild(cmp);
  paneC.appendChild(cmpWrap);

  const paneA = buildAssetPane(loaded, failed.length, width);

  const panes = [
    ["Rinkimai ir atsakymai", paneE],
    ["Turtas ir pajamos", paneA],
    ["Palyginimas tarp rinkimų", paneC],
  ];
  for (const [label, pane] of panes) {
    const btn = document.createElement("button");
    btn.textContent = label;
    btn.setAttribute("aria-pressed", "false");
    btn.addEventListener("click", () => {
      for (const [, other] of panes) other.style.display = "none";
      for (const b of tabs.children) { b.className = ""; b.setAttribute("aria-pressed", "false"); }
      pane.style.display = ""; btn.className = "on"; btn.setAttribute("aria-pressed", "true");
      scrollRightOnce(pane);
    });
    tabs.appendChild(btn);
    pane.style.display = "none";
    root.appendChild(pane);
  }
  tabs.children[0].className = "on";
  tabs.children[0].setAttribute("aria-pressed", "true");
  paneE.style.display = "";
  // The pane is the 614th tab stop after 300 rows and their checkboxes, and
  // nothing announced that it had changed (issue #147). Focusing it puts the
  // next Tab inside the person's record and makes a screen reader read the
  // heading; the live region says whose record it is.
  root.scrollTop = 0;  // a new record starts at its top, not where the last one was left
  // `focus()` alone scrolls the nearest edge into view, which on a phone --
  // where the pane is 3,000 px of a scrolling document -- landed 1,095 px
  // *below* the person's name. Focus without scrolling, then align the top.
  // The scrolling was done when the link was followed (`openPeople`).
  if (!arriving) root.focus({ preventScroll: true });
  announce(
    `${p.n}: ${fmtInt(p.e.length)} ${plural(p.e.length, "kandidatavimas", "kandidatavimai", "kandidatavimų")}` +
    (failed.length ? `, ${fmtInt(failed.length)} neįkelta` : "")
  );
}

// ---------------------------------------------------------------------------
// Side-by-side comparison of hand-picked persons (issue #87) — the project's
// own goal sentence, previously absent. Columns are persons; every concept
// row shows each person's newest resolving answer, tagged with its election.
// ---------------------------------------------------------------------------

async function showCompare() {
  const persons = [...compareSet.values()];
  if (persons.length < 2) return;
  const token = ++renderToken;
  setActiveView("overviewBtn");
  clearActiveRows();
  setTitle("Asmenų palyginimas");
  const root = document.getElementById("person");
  const total = persons.reduce((n, p) => n + p.e.length, 0);
  root.innerHTML = `<div class="loading">Kraunami įrašai (${total})…</div>`;
  const perPerson = await Promise.all(persons.map(async p => {
    const records = await Promise.all(p.e.map(e => fetchRecord(e).then(r => [e, r])));
    return [p, records.filter(([, r]) => !r._error), records.filter(([, r]) => r._error)];
  }));
  if (token !== renderToken) return;
  const failed = perPerson.flatMap(([, , bad]) => bad);

  root.innerHTML = "";
  const heading = document.createElement("h1");
  heading.style.cssText = "margin:0 0 4px;font-size:20px";
  heading.textContent = "Asmenų palyginimas";
  root.appendChild(heading);
  const compareBanner = failureBanner(failed);
  if (compareBanner) root.appendChild(compareBanner);
  const note = document.createElement("div");
  note.className = "aggnote";
  note.textContent = "Kiekviename langelyje — naujausias to asmens atsakymas ir rinkimai, kuriuose jis pateiktas.";
  root.appendChild(note);
  const votes = voteComparison(perPerson.map(([p, good, bad]) => [p.n, [...good, ...bad]]), INDEX);
  if (votes.length) {
    root.appendChild(votesRow("Balsai per rinkimus", votes.map(line => ({
      ...line,
      note: [
        line.withVotes > line.series.length ? `Rodomi pirmi ${line.series.length} iš ${line.withVotes} asmenų, turinčių čia balsų.` : null,
        line.without.length ? `Čia neturi balsų duomenų: ${line.without.join(", ")}.` : null,
        line.unread.length ? `Neįkelti įrašai: ${line.unread.join(", ")}.` : null,
      ].filter(Boolean).join(" "),
    })), VOTES_PAGE));
  }

  const wrap = makeScrollWrap();
  const t = document.createElement("table"); t.className = "cmp";
  t.innerHTML = "<thead><tr><th>Laukas</th></tr></thead><tbody></tbody>";
  for (const [p] of perPerson) {
    const th = document.createElement("th");
    th.textContent = `${p.n}\n${p.b || "gimimo data nežinoma"}`;
    t.tHead.rows[0].appendChild(th);
  }

  const infoRow = (label, fill) => {
    const tr = t.tBodies[0].insertRow();
    const th = document.createElement("th"); th.textContent = label; tr.appendChild(th);
    for (const [p, records] of perPerson) {
      const td = tr.insertCell();
      const c = fill(p, records);
      td.textContent = c == null ? "—" : c;
      if (c == null) td.className = "null";
    }
  };
  infoRow("Rinkimų / laimėta", (p) => {
    const won = p.e.filter(e => e.w === true).length;
    const unknown = p.e.filter(e => e.w === undefined).length;
    return `${p.e.length} / ${won}` + (unknown ? ` (be duomenų: ${unknown})` : "");
  });
  infoRow("Iškėlusios partijos", (p) => {
    const ids = [...new Set(p.e.map(e => e.p).filter(Boolean))];
    return ids.length ? ids.map(id => partyText(INDEX.parties, id, { start: true })).join("\n") : null;
  });

  for (const row of CONCEPT_ROWS) {
    const tr = t.tBodies[0].insertRow();
    const th = document.createElement("th"); th.textContent = rowLabel(row); tr.appendChild(th);
    for (const [, records] of perPerson) {
      const td = tr.insertCell();
      let cell = null;
      for (const [e, r] of [...records].reverse()) {
        const { value } = resolveRow(row, r, e.id);
        const c = conceptCell(row, value, r, e);
        // "Neklausta" is a real answer state but not this person's answer —
        // keep scanning back for an election that asked.
        if (c == null || c === "Neklausta") continue;
        cell = `${c}\n(${electionShortName(e.id)})`;
        break;
      }
      td.textContent = cell == null ? "—" : cell;
      if (cell == null) td.className = "null";
      else if (row.format === moneyCell) td.style.fontVariantNumeric = "tabular-nums";
    }
  }
  wrap.appendChild(t);
  root.appendChild(wrap);
  if (!arriving) root.focus({ preventScroll: true });
  announce(`Palyginami ${persons.length} ${plural(persons.length, "asmuo", "asmenys", "asmenų")}.`);
}

// ---------------------------------------------------------------------------
// Per-election aggregates (issue #87): party mix, education mix, money
// medians — every figure with its denominator printed beside it, because the
// higher-education share alone swings up to 28.9 points on that choice.
// Everything computes from the index; no record fetches.
// ---------------------------------------------------------------------------

// Which sidebar facets a header view is honouring, in words (issue #148).
// `showAggregates` used to copy exactly one facet across — the election — and
// then walk every person unconditionally, while `showMovers` read none at
// all: with 2024 Seimas + LSDP + "tik išrinkti" the list said "rasta 52" and
// the summary reported the whole election's 1,740 / 141, with the three
// selects still showing the filters and nothing saying two had been dropped.
// Both views apply them now, and both name them.
const FACET_LABELS = [
  ["party", "fParty", "iškėlėjas"],
  ["municipality", "fMunicipality", "savivaldybė"],
  ["constituency", "fConstituency", "apygarda"],
  ["role", "fRole", "pareigos"],
  ["won", "fWon", "rezultatas"],
  ["nationality", "fNationality", "tautybė"],
];

function facetNote(f, { withElection = false } = {}) {
  const named = [];
  if (withElection && f.election) {
    named.push(`rinkimai: ${electionShortName(f.election)}`);
  }
  for (const [key, selectId, label] of FACET_LABELS) {
    const value = f[key];
    if (!value) continue;
    const select = document.getElementById(selectId);
    const text = select && select.selectedOptions[0] ? select.selectedOptions[0].textContent : value;
    named.push(`${label}: ${text}`);
  }
  return named;
}

// The facet set a header view scopes by: everything the sidebar has, with
// the election taken from the view's own picker.
function scopedFilters(electionId) {
  const f = activeFilters();
  return { ...f, election: electionId, any: true };
}

function appendFacetNote(root, named, onClear) {
  // Nothing when nothing is filtered: the absence of this line is the
  // default and is not a claim, and repeating "no filters applied" on every
  // render is noise. It appears exactly when the numbers are narrower than
  // the heading suggests.
  if (!named.length) return;
  const line = document.createElement("div");
  line.className = "aggnote";
  line.append(document.createTextNode(
    `Taikomi šoniniai filtrai (${named.join("; ")}) — skaičiai apskaičiuoti tik iš jų atitinkančių kandidatavimų. `
  ));
  const clear = document.createElement("button");
  clear.type = "button";
  clear.textContent = "rodyti visus";
  clear.style.cssText = "font:inherit;color:var(--accent);background:none;border:0;padding:0;cursor:pointer;text-decoration:underline";
  clear.addEventListener("click", onClear);
  line.appendChild(clear);
  root.appendChild(line);
}

function showAggregates() {
  renderToken += 1;
  setActiveView("aggBtn");
  clearActiveRows();
  const root = document.getElementById("person");
  root.innerHTML = "";

  const bar = document.createElement("div");
  bar.style.cssText = "display:flex;gap:12px;align-items:center;margin-bottom:4px;flex-wrap:wrap";
  const heading = document.createElement("h1");
  heading.style.cssText = "margin:0;font-size:20px";
  heading.textContent = "Rinkimų suvestinė";
  const select = document.createElement("select");
  select.id = "aggElection";
  select.setAttribute("aria-label", "Suvestinės rinkimai");
  select.style.cssText = "padding:6px 8px;border:1px solid var(--line);border-radius:6px";
  fillElectionSelect(select);
  const filtered = document.getElementById("fElection").value;
  if (filtered) select.value = filtered;
  const save = keepChoices(select);
  // What the address names wins over both.
  let choices = readSummary(location.search);
  if ([...select.options].some(option => option.value === choices.rinkimai)) select.value = choices.rinkimai;
  bar.append(heading, select);
  root.appendChild(bar);
  const note = document.createElement("div");
  note.className = "aggnote";
  note.textContent = "Prie kiekvieno rodiklio nurodyta, iš kelių kandidatavimų jis apskaičiuotas — aprėptis keičia išvadas.";
  root.appendChild(note);
  const facetLine = document.createElement("div");
  root.appendChild(facetLine);
  const holder = document.createElement("div");
  root.appendChild(holder);

  function clearFacets() {
    for (const [, selectId] of FACET_LABELS) document.getElementById(selectId).value = "";
    renderList();
    render();
  }

  //: Put what the reader has chosen into the address, in the same history
  //: entry. Until they choose something it stays as it came.
  let chosen = false;
  function choose(changes) {
    chosen = true;
    choices = { ...choices, rinkimai: select.value, ...changes };
    history.replaceState(history.state, "", summaryPath(choices));
    routedPath = location.pathname + location.search;
  }
  //: Another election keeps the lists, if they stand there, and nothing else.
  function electionChosen() {
    const { sarasas, zemelapis } = choices;
    choices = {};
    opensAtList = false;
    choose({ sarasas, zemelapis });
    render();
    settle();
    // Not known before the lists are in; the map says so itself.
    if (choices.sarasas && !ORDER.ready) ORDER.get().then(settle, () => {});
  }
  //: Take out of the address what does not stand in this election, once that is
  //: known, and draw both parts by what is left. A list without a seat here may
  //: still have a map, and the one picked last goes before an older one.
  function settle() {
    if (token !== renderToken || !chosen) return;
    const id = select.value;
    let { sarasas, zemelapis } = choices;
    if (sarasas && electionMap.stood(id, sarasas) === true) zemelapis = undefined;
    if (sarasas && listOrder.stood(sarasas) === false) {
      const mapped = electionMap.stood(id, sarasas);
      if (mapped) zemelapis = sarasas;
      if (mapped !== undefined) sarasas = undefined;
    }
    if (zemelapis && electionMap.stood(id, zemelapis) === false) zemelapis = undefined;
    if (sarasas !== choices.sarasas || zemelapis !== choices.zemelapis) pick({ sarasas, zemelapis });
  }

  const token = renderToken;
  let opensAtList = !!choices.sarasas;
  const focusedAtStart = document.activeElement;
  const listOrder = listOrderSection({
    order: ORDER,
    mapList: (id, choices) => electionMap.listShown(id, choices),
    // The map shows the party too, or stays as it is if it has none of it.
    // Before its file is in, the party picked last is kept for it.
    mapAfter: (id, party, { sarasas, zemelapis }) => {
      if (electionMap.stood(id, party)) return undefined;
      return sarasas && electionMap.stood(id, sarasas) !== false ? sarasas : zemelapis;
    },
    inElection, makeScrollWrap,
    people: () => INDEX.people,
    election: (id) => ELECTIONS.get(id),
    partyLabel: (id) => partyText(INDEX.parties, id, { start: true }),
    municipalities: INDEX.municipalities || [],
    sidebarMunicipality: () => document.getElementById("fMunicipality").value,
    pick, failed,
    drawn: async () => {
      if (!opensAtList) return;
      // The map above it takes its height first.
      if (hasMap(ELECTIONS.get(select.value))) await ELECTION_MAP.get().catch(() => {});
      if (token !== renderToken || !opensAtList) return;
      // The lists came late, and the reader is busy elsewhere.
      if (document.activeElement !== focusedAtStart) return;
      if (!arriving) listOrder.node.focus({ preventScroll: true });
      listOrder.node.scrollIntoView({ block: "start" });
    },
  });
  const electionMap = electionMapSection({
    data: ELECTION_MAP, makeScrollWrap, pick, failed,
    // The two parts open at the same list, but the lists do not wait for the
    // map: they are drawn again when it comes.
    arrived: () => {
      settle();
      if (token === renderToken && ORDER.ready) showParts(listOrder);
    },
    election: (id) => ELECTIONS.get(id),
    partyLabel: (id) => partyText(INDEX.parties, id, { start: true }),
    // VRK prints the candidates' names in capitals.
    person: (name, id) => INDEX.people.find(p => p.n.toUpperCase() === name && p.e.some(e => e.id === id)),
  });
  //: Show a part of the page, or both, by what is chosen.
  function showParts(...parts) {
    const filtered = facetNote(activeFilters()).length > 0;
    for (const part of parts) part.show(select.value, choices, filtered);
  }
  function pick(changes) {
    choose(changes);
    showParts(electionMap, listOrder);
  }
  function failed(err, again) {
    const div = document.createElement("div");
    loadFailed(div, err, again);
    return div;
  }

  let showAllParties = false;
  function render() {
    const id = select.value;
    setTitle(`${electionShortName(id)} – rinkimų suvestinė`);
    const f = scopedFilters(id);
    facetLine.replaceChildren();
    appendFacetNote(facetLine, facetNote(f), clearFacets);
    const pairs = [];
    for (const p of INDEX.people) for (const e of p.e) if (candidacyMatches(e, f)) pairs.push([p, e]);
    const candidacies = pairs.map(([, e]) => e);
    const total = candidacies.length;
    holder.replaceChildren();

    const summary = document.createElement("div"); summary.className = "ecard";
    summary.style.padding = "14px 16px";
    const won = candidacies.filter(e => e.w === true).length;
    const unknown = candidacies.filter(e => e.w === undefined).length;
    summary.textContent = `${electionName(id)} — kandidatavimų: ${fmtInt(total)}, ` +
      `išrinkta: ${fmtInt(won)}` +
      (unknown ? `, be rezultatų duomenų: ${fmtInt(unknown)}` : "");
    holder.appendChild(summary);
    // What the registry says the figures leave out (1996: list-only members).
    const caveat = (ELECTIONS.get(id) || {}).note;
    if (caveat) {
      const note = document.createElement("div"); note.className = "aggnote";
      note.textContent = caveat;
      holder.appendChild(note);
    }
    // A term's figures cover its seat-fills too; say which, and how many
    // candidacies each adds, so the denominator stays explicit.
    const seatFills = new Map();
    for (const e of candidacies) if (e.id !== id) seatFills.set(e.id, (seatFills.get(e.id) || 0) + 1);
    if (seatFills.size) {
      const dateOf = (eid) => (ELECTIONS.get(eid) || {}).date || "";
      const note = document.createElement("div"); note.className = "aggnote";
      note.textContent = "Skaičiai apima ir tos kadencijos naujus bei pakartotinius rinkimus: " +
        [...seatFills].sort((a, b) => dateOf(b[0]).localeCompare(dateOf(a[0])))
          .map(([eid, n]) => `${electionShortName(eid)} (${fmtInt(n)})`).join(", ") + ".";
      holder.appendChild(note);
    }

    holder.appendChild(electionMap.node);
    showParts(electionMap);

    const section = (title, denominatorText) => {
      const wrap = document.createElement("div"); wrap.className = "sec";
      const h = document.createElement("h2"); h.textContent = title;
      wrap.appendChild(h);
      if (denominatorText) {
        const d = document.createElement("div"); d.className = "aggnote";
        d.textContent = denominatorText;
        wrap.appendChild(d);
      }
      holder.appendChild(wrap);
      return wrap;
    };

    // Party mix
    const withParty = candidacies.filter(e => e.p);
    const partyWrap = section(
      "Iškėlusios partijos ir komitetai",
      `Iškėlėjas žinomas ${fmtInt(withParty.length)} iš ${fmtInt(total)} kandidatavimų (${pct(withParty.length, total)}).`
    );
    if (withParty.length) {
      const counts = new Map();
      for (const e of withParty) counts.set(e.p, (counts.get(e.p) || 0) + 1);
      const top = [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
      const t = document.createElement("table"); t.className = "cmp";
      t.innerHTML = "<thead><tr><th>Iškėlėjas</th><th>Kandidatavimų</th><th>Dalis (iš žinomų)</th><th>Išrinkta</th></tr></thead><tbody></tbody>";
      // Fifteen by default and every nominator on request: 227 of the 312
      // appeared in no aggregate anywhere while the rest were one "kiti"
      // row (issue #162).
      for (const [pid, count] of showAllParties ? top : top.slice(0, 15)) {
        const tr = t.tBodies[0].insertRow();
        const th = document.createElement("th"); th.appendChild(partyNode(pid, { start: true })); tr.appendChild(th);
        tr.insertCell().textContent = fmtInt(count);
        tr.insertCell().textContent = pct(count, withParty.length);
        tr.insertCell().textContent = fmtInt(withParty.filter(e => e.p === pid && e.w === true).length);
      }
      if (!showAllParties && top.length > 15) {
        // The remainder row's Išrinkta cell used to be the empty string
        // while its count and share were filled — and an empty cell in a
        // column of numbers reads as a zero. The column then disagreed with
        // the summary line above it: 2019 municipal said "išrinkta 1 505"
        // over a column summing to 1 184, with 321 winners (21.3 % of the
        // remainder) hidden in the blank. 17 of the 55 terms hid at least
        // one, 1,101 elected candidacies in all (issue #148).
        const restIds = new Set(top.slice(15).map(([pid]) => pid));
        const rest = top.slice(15).reduce((n, [, c]) => n + c, 0);
        const restWon = withParty.filter(e => restIds.has(e.p) && e.w === true).length;
        const tr = t.tBodies[0].insertRow();
        const th = document.createElement("th"); th.textContent = `kiti (${top.length - 15})`; tr.appendChild(th);
        tr.insertCell().textContent = fmtInt(rest);
        tr.insertCell().textContent = pct(rest, withParty.length);
        tr.insertCell().textContent = fmtInt(restWon);
      }
      const wrap = makeScrollWrap(t);
      partyWrap.appendChild(wrap);
      if (top.length > 15) {
        const toggle = document.createElement("button");
        toggle.type = "button";
        toggle.textContent = showAllParties ? "rodyti 15 didžiausių" : `rodyti visus ${fmtInt(top.length)}`;
        toggle.style.cssText = "margin-top:6px;font:inherit;font-size:13px;color:var(--accent);background:none;border:0;padding:0;cursor:pointer;text-decoration:underline";
        toggle.addEventListener("click", () => { showAllParties = !showAllParties; render(); });
        partyWrap.appendChild(toggle);
      }
    }
    holder.appendChild(listOrder.node);
    showParts(listOrder);

    // Votes (issue #133): the preference votes on the list and the votes of
    // the single-winner race, where the records carry them -- and a plain
    // statement where they do not, because an election with no vote data
    // is not an election nobody voted in.
    const withVotes = pairs.filter(([, e]) => e.v != null);
    const withRace = pairs.filter(([, e]) => e.cv != null);
    const votesWrap = section(
      "Balsai",
      withVotes.length
        ? `Pirmumo balsai žinomi ${fmtInt(withVotes.length)} iš ${fmtInt(total)} kandidatavimų (${pct(withVotes.length, total)}): ` +
          `iš viso ${fmtInt(withVotes.reduce((n, [, e]) => n + e.v, 0))}, mediana ${fmtInt(median(withVotes.map(([, e]) => e.v)))}.`
        : withRace.length
          ? `Kandidatų balsai žinomi ${fmtInt(withRace.length)} iš ${fmtInt(total)} kandidatavimų (${pct(withRace.length, total)}).`
          : INDEX.people.some(p => p.e.some(e => (e.v ?? e.cv) != null && inElection(e, id)))
            ? "Pagal šiuos filtrus rodomų kandidatų balsų skaičių duomenyse nėra."
            : ELECTIONS.get(id).date < "2000"  // the councils of 1997, and no other
              ? "VRK paskelbė tik šių rinkimų sąrašų balsus, kandidatų balsų nėra."
              // Above it stands the map, which has the votes of the lists.
              : hasMap(ELECTIONS.get(id)) ? "Kandidatų pirmumo balsų čia dar nėra." : "Šių rinkimų balsų skaičių duomenyse nėra."
    );
    const ranking = (title, key, unit) => {
      const rows = pairs.filter(([, e]) => e[key] != null).sort((a, b) => b[1][key] - a[1][key]).slice(0, 10);
      if (!rows.length) return;
      const h = document.createElement("div"); h.className = "aggnote"; h.textContent = title;
      votesWrap.appendChild(h);
      const t = document.createElement("table"); t.className = "cmp ranking";
      t.innerHTML = `<thead><tr><th>#</th><th>Asmuo</th><th>Iškėlėjas</th><th>${unit}</th><th>Išrinkta</th></tr></thead><tbody></tbody>`;
      rows.forEach(([p, e], i) => {
        const tr = t.tBodies[0].insertRow();
        tr.insertCell().textContent = String(i + 1);
        const cell = tr.insertCell();
        const a = document.createElement("a");
        a.href = personPath(p);
        a.textContent = p.n;
        cell.appendChild(a);
        tr.insertCell().textContent = partyNameOf(e) || "—";
        const votes = tr.insertCell(); votes.textContent = fmtInt(e[key]); votes.style.fontVariantNumeric = "tabular-nums";
        tr.insertCell().textContent = e.w === true ? "taip" : e.w === false ? "ne" : "—";
      });
      const wrap = makeScrollWrap(t);
      votesWrap.appendChild(wrap);
    };
    ranking("Daugiausiai pirmumo balsų", "v", "Pirmumo balsai");
    // The same field holds a constituency's, a municipality's or the whole
    // country's votes; in 2011 only those who stood for a council alone.
    const { kind, date } = ELECTIONS.get(id);
    ranking(
      kind === "prezidento" ? "Daugiausiai balsų (paskutinis turas)"
        : kind === "seimo" ? "Daugiausiai balsų vienmandatėje apygardoje (paskutinis turas)"
        : date.startsWith("2011") ? "Daugiausiai balsų: patys išsikėlę kandidatai"
        : "Daugiausiai balsų mero rinkimuose (paskutinis turas)",
      "cv", "Balsai");

    // The map has said every candidate's votes, round by round.
    if (kind === "prezidento" && hasMap(ELECTIONS.get(id))) votesWrap.remove();

    // Campaign finance (issue #162). Counted per campaign, never per
    // candidacy: one party campaign covers its whole list, and summing its
    // total once per candidate is how €25.7 M of donations read as €2.68 bn.
    const campaignIds = [...new Set(candidacies.filter(e => e.ck != null).map(e => e.ck))];
    const withCampaign = candidacies.filter(e => e.ck != null).length;
    const campaignsHere = campaignIds.map(i => [i, (INDEX.campaigns || [])[i]]).filter(([, c]) => c);
    const funded = campaignsHere.filter(([, c]) => c.d != null);
    const campaignWrap = section(
      "Kampanijų finansavimas",
      withCampaign
        ? `Kampanijos dalyvis žinomas ${fmtInt(withCampaign)} iš ${fmtInt(total)} kandidatavimų (${pct(withCampaign, total)}): ` +
          `${fmtInt(campaignsHere.length)} ${plural(campaignsHere.length, "kampanija", "kampanijos", "kampanijų")}, ` +
          `${fmtInt(funded.length)} iš jų paskelbė gautų aukų sumą.`
        : "Šių kandidatavimų įrašuose kampanijų dalyvių nėra: VRK kampanijų finansavimo puslapius skelbia nuo 2007\u00a0m. spalio ir ne visiems rinkimams."
    );
    if (funded.length) {
      const sum = funded.reduce((n, [, c]) => n + c.d, 0);
      const line = document.createElement("div");
      line.style.margin = "0 0 8px";
      line.textContent = `Gautų aukų iš viso ${fmtEUR(sum)}, kampanijos mediana ${fmtEUR(median(funded.map(([, c]) => c.d)))}. ` +
        "Partijos kampanija yra vienas dalyvis visam jos sąrašui, todėl sumos skaičiuojamos kampanijoms, ne kandidatams.";
      campaignWrap.appendChild(line);
      // A single candidacy's campaign is named by that person; a shared one
      // by the nominators of its candidacies here.
      const byCampaign = new Map();
      for (const [p, e] of pairs) {
        if (e.ck == null) continue;
        if (!byCampaign.has(e.ck)) byCampaign.set(e.ck, []);
        byCampaign.get(e.ck).push([p, e]);
      }
      const ct = document.createElement("table"); ct.className = "cmp ranking";
      ct.innerHTML = "<thead><tr><th>#</th><th>Kampanija</th><th>Kandidatavimų kampanijoje</th><th>Gautos aukos</th><th>Išrinkta (iš čia rodomų)</th></tr></thead><tbody></tbody>";
      funded.sort((a, b) => b[1].d - a[1].d).slice(0, 10).forEach(([i, c], rank) => {
        const members = byCampaign.get(i) || [];
        const tr = ct.tBodies[0].insertRow();
        tr.insertCell().textContent = String(rank + 1);
        const who = tr.insertCell();
        if (c.n === 1 && members.length === 1) {
          const [p] = members[0];
          const a = document.createElement("a");
          a.href = personPath(p);
          a.textContent = p.n;
          who.appendChild(a);
        } else {
          who.textContent = [...new Set(members.map(([, e]) => partyNameOf(e)).filter(Boolean))].join(", ") || "bendra kampanija";
        }
        tr.insertCell().textContent = fmtInt(c.n);
        const money = tr.insertCell();
        money.textContent = fmtEUR(c.d);
        money.style.fontVariantNumeric = "tabular-nums";
        tr.insertCell().textContent = fmtInt(members.filter(([, e]) => e.w === true).length);
      });
      const cwrap = makeScrollWrap(ct);
      campaignWrap.appendChild(cwrap);
    }

    // Declared nationality (issue #162): the census's group names and the
    // share of the candidacies that answered -- a form that never asks says
    // so rather than showing a zero.
    const withNationality = candidacies.filter(e => e.tb != null);
    const nationalityWrap = section(
      "Tautybė",
      withNationality.length
        ? `Tautybę nurodė ${fmtInt(withNationality.length)} iš ${fmtInt(total)} kandidatavimų (${pct(withNationality.length, total)}).`
        : "Šių kandidatavimų anketose tautybė neklausta arba neatsakyta."
    );
    if (withNationality.length) {
      const counts = new Map();
      for (const e of withNationality) counts.set(e.tb, (counts.get(e.tb) || 0) + 1);
      const nt = document.createElement("table"); nt.className = "cmp";
      nt.innerHTML = "<thead><tr><th>Tautybė</th><th>Kandidatavimų</th><th>Dalis (iš nurodžiusiųjų)</th><th>Išrinkta</th></tr></thead><tbody></tbody>";
      for (const [i, count] of [...counts.entries()].sort((a, b) => b[1] - a[1])) {
        const tr = nt.tBodies[0].insertRow();
        const th = document.createElement("th");
        th.textContent = capitalize(((INDEX.nationalities || [])[i] || {}).label || String(i));
        tr.appendChild(th);
        tr.insertCell().textContent = fmtInt(count);
        tr.insertCell().textContent = pct(count, withNationality.length);
        tr.insertCell().textContent = fmtInt(withNationality.filter(e => e.tb === i && e.w === true).length);
      }
      const nwrap = makeScrollWrap(nt);
      nationalityWrap.appendChild(nwrap);
    }

    // Education mix
    const withEducation = candidacies.filter(e => e.ed != null);
    const levels = INDEX.educationLevels || [];
    const higherRank = levels.findIndex(l => l.id === "aukstasis-nedetalizuotas") + 1;
    const eduWrap = section(
      "Išsilavinimas",
      `Lygį galima nustatyti ${fmtInt(withEducation.length)} iš ${fmtInt(total)} kandidatavimų (${pct(withEducation.length, total)}).`
    );
    if (withEducation.length && higherRank) {
      const higher = withEducation.filter(e => e.ed >= higherRank).length;
      const line = document.createElement("div");
      line.style.margin = "0 0 8px";
      line.textContent = `Aukštasis (įskaitant nedetalizuotą „Aukštasis“): ${fmtInt(higher)} — ${pct(higher, withEducation.length)} nurodžiusiųjų, ${pct(higher, total)} visų.`;
      eduWrap.appendChild(line);
      const counts = new Map();
      for (const e of withEducation) counts.set(e.ed, (counts.get(e.ed) || 0) + 1);
      const t = document.createElement("table"); t.className = "cmp";
      t.innerHTML = "<thead><tr><th>Lygis</th><th>Kandidatavimų</th><th>Dalis (iš nurodžiusiųjų)</th></tr></thead><tbody></tbody>";
      for (const [rank, count] of [...counts.entries()].sort((a, b) => b[0] - a[0])) {
        const tr = t.tBodies[0].insertRow();
        const th = document.createElement("th"); th.textContent = (levels[rank - 1] || {}).label || String(rank); tr.appendChild(th);
        tr.insertCell().textContent = fmtInt(count);
        tr.insertCell().textContent = pct(count, withEducation.length);
      }
      const wrap = makeScrollWrap(t);
      eduWrap.appendChild(wrap);
    }

    // Money medians
    const moneyWrap = section("Deklaruotas turtas ir pajamos (mediana, €)", null);
    const t = document.createElement("table"); t.className = "cmp";
    t.innerHTML = "<thead><tr><th>Rodiklis</th><th>Mediana</th><th>Deklaravusių</th></tr></thead><tbody></tbody>";
    MONEY_SERIES.forEach(([label], seriesIndex) => {
      const values = candidacies.map(e => e.m && e.m[seriesIndex]).filter(v => v != null);
      const tr = t.tBodies[0].insertRow();
      const th = document.createElement("th"); th.textContent = label; tr.appendChild(th);
      const mid = median(values);
      const midCell = tr.insertCell();
      midCell.textContent = mid == null ? "—" : fmtEUR(mid);
      midCell.style.fontVariantNumeric = "tabular-nums";
      if (mid == null) midCell.className = "null";
      tr.insertCell().textContent = values.length
        ? `${fmtInt(values.length)} iš ${fmtInt(total)} (${pct(values.length, total)})`
        : "—";
    });
    const wrap = makeScrollWrap(t);
    moneyWrap.appendChild(wrap);
    const dsCount = candidacies.filter(e => e.ds).length;
    if (dsCount) {
      const dsNote = document.createElement("div");
      dsNote.className = "aggnote";
      dsNote.textContent = `Pastaba: ${fmtInt(dsCount)} kandidatavimų pajamų suma — tik darbo santykių pajamos (žr. gautos pajamos), nes deklaracijos bendra eilutė nepatikima.`;
      moneyWrap.appendChild(dsNote);
    }
  }
  select.addEventListener("change", electionChosen);
  followFacets((changed) => {
    const election = document.getElementById("fElection").value;
    if (changed === "fElection" && election) { select.value = election; save(); electionChosen(); return; }
    // The latest choice of a council wins, wherever it was made.
    const municipality = document.getElementById("fMunicipality").value;
    if (changed === "fMunicipality" && municipality && (ELECTIONS.get(select.value) || {}).kind === "savivaldybiu") {
      choose({ savivaldybe: nameSlug(INDEX.municipalities[municipality]) });
    }
    render();
  });
  render();
}

// ---------------------------------------------------------------------------
// One nominator across every election (issue #162): the election summary
// with the grouping key swapped. The summary's party table lists fifteen
// nominators per election, and 227 of the 312 in the registry appeared in no
// aggregate anywhere; 10,791 candidacies were only ever counted in "kiti".
// ---------------------------------------------------------------------------

function showNominator() {
  renderToken += 1;
  setActiveView("nominatorBtn");
  clearActiveRows();
  const root = document.getElementById("person");
  root.innerHTML = "";

  const bar = document.createElement("div");
  bar.style.cssText = "display:flex;gap:12px;align-items:center;margin-bottom:4px;flex-wrap:wrap";
  const heading = document.createElement("h1");
  heading.style.cssText = "margin:0;font-size:20px";
  heading.textContent = "Iškėlėjo suvestinė";
  const select = document.createElement("select");
  select.id = "nominatorPick";
  select.setAttribute("aria-label", "Suvestinės iškėlėjas");
  select.style.cssText = "padding:6px 8px;border:1px solid var(--line);border-radius:6px;max-width:100%";
  // The sidebar facet's own rows, lineage groups included, less its
  // "all nominators" row, which is no nominator.
  select.innerHTML = document.getElementById("fParty").innerHTML;
  if (select.options.length && !select.options[0].value) select.options[0].remove();
  const chosen = document.getElementById("fParty").value;
  if (chosen) select.value = chosen;
  const save = keepChoices(select);
  bar.append(heading, select);
  root.appendChild(bar);
  const note = document.createElement("div");
  note.className = "aggnote";
  note.textContent = "Kiekvieni rinkimai — atskira eilutė; dalis skaičiuojama nuo visų tų rinkimų kandidatavimų.";
  root.appendChild(note);
  const facetLine = document.createElement("div");
  root.appendChild(facetLine);
  const holder = document.createElement("div");
  root.appendChild(holder);

  const electionTotals = new Map();
  for (const p of INDEX.people) for (const e of p.e) electionTotals.set(e.id, (electionTotals.get(e.id) || 0) + 1);

  function clearFacets() {
    for (const [key, selectId] of FACET_LABELS) if (key !== "party") document.getElementById(selectId).value = "";
    renderList();
    render();
  }

  function render() {
    const value = select.value;
    // The sidebar's other facets still apply; its election and nominator do
    // not -- this view is one nominator across every election.
    const f = { ...activeFilters(), party: value, election: "", any: true };
    facetLine.replaceChildren();
    appendFacetNote(facetLine, facetNote({ ...f, party: "" }), clearFacets);
    if (document.getElementById("fElection").value) {
      const line = document.createElement("div"); line.className = "aggnote";
      line.textContent = "Rinkimų filtras čia netaikomas: rodomi visi rinkimai.";
      facetLine.appendChild(line);
    }
    const pairs = [];
    for (const p of INDEX.people) for (const e of p.e) if (candidacyMatches(e, f)) pairs.push([p, e]);
    holder.replaceChildren();
    const label = select.selectedOptions[0] ? select.selectedOptions[0].textContent : value;
    const won = pairs.filter(([, e]) => e.w === true).length;
    const persons = new Set(pairs.map(([p]) => p.pid)).size;
    const elections = new Set(pairs.map(([, e]) => e.id)).size;
    const summary = document.createElement("div"); summary.className = "ecard";
    summary.style.padding = "14px 16px";
    summary.textContent = `${label} — kandidatavimų: ${fmtInt(pairs.length)} ` +
      `(${fmtInt(persons)} ${plural(persons, "asmuo", "asmenys", "asmenų")}), išrinkta: ${fmtInt(won)}, ` +
      `rinkimų: ${fmtInt(elections)}`;
    holder.appendChild(summary);
    if (!pairs.length) return;

    const byElection = new Map();
    for (const pair of pairs) {
      if (!byElection.has(pair[1].id)) byElection.set(pair[1].id, []);
      byElection.get(pair[1].id).push(pair[1]);
    }
    const levels = INDEX.educationLevels || [];
    const higherRank = levels.findIndex(l => l.id === "aukstasis-nedetalizuotas") + 1;
    const t = document.createElement("table"); t.className = "cmp";
    t.innerHTML = "<thead><tr><th>Rinkimai</th><th>Kandidatavimų</th><th>Dalis rinkimuose</th><th>Išrinkta</th>" +
      "<th>Aukštasis (iš nurodžiusiųjų)</th><th>Pajamų mediana</th><th>Kampanijų aukos</th></tr></thead><tbody></tbody>";
    // Newest first, like the election pickers.
    for (const id of (INDEX.elections || []).map(e => e.id).reverse().filter(id => byElection.has(id))) {
      const es = byElection.get(id);
      const tr = t.tBodies[0].insertRow();
      const th = document.createElement("th");
      th.textContent = electionShortName(id);
      th.title = electionName(id);
      tr.appendChild(th);
      tr.insertCell().textContent = fmtInt(es.length);
      tr.insertCell().textContent = pct(es.length, electionTotals.get(id) || 0);
      tr.insertCell().textContent = fmtInt(es.filter(e => e.w === true).length);
      const withEd = es.filter(e => e.ed != null);
      tr.insertCell().textContent = withEd.length && higherRank
        ? `${pct(withEd.filter(e => e.ed >= higherRank).length, withEd.length)} (${fmtInt(withEd.length)})`
        : "—";
      const mid = median(es.map(e => e.m && e.m[2]).filter(v => v != null));
      const income = tr.insertCell();
      income.textContent = mid == null ? "—" : fmtEUR(mid);
      income.style.fontVariantNumeric = "tabular-nums";
      const funded = [...new Set(es.filter(e => e.ck != null).map(e => e.ck))]
        .map(i => (INDEX.campaigns || [])[i])
        .filter(c => c && c.d != null);
      const donations = tr.insertCell();
      donations.textContent = funded.length
        ? `${fmtEUR(funded.reduce((n, c) => n + c.d, 0))} (${fmtInt(funded.length)} ${plural(funded.length, "kampanija", "kampanijos", "kampanijų")})`
        : "—";
      donations.style.fontVariantNumeric = "tabular-nums";
    }
    const wrap = makeScrollWrap(t);
    holder.appendChild(wrap);
    const shownElections = [...byElection.keys()];
    const withIncome = shownElections.filter(id => byElection.get(id).some(e => e.m && e.m[2] != null));
    const caveats = [
      withIncome.some(incomeIsNet) && !withIncome.every(incomeIsNet) && NET_INCOME_NOTE,
      ...shownElections.map(id => ELECTIONS.get(id)).filter(entry => entry && entry.note).map(entry => `${entry.shortName}: ${entry.note}`),
    ].filter(Boolean);
    if (caveats.length) {
      const line = document.createElement("div"); line.className = "aggnote";
      line.textContent = caveats.join(" ");
      holder.appendChild(line);
    }

    // The people it fielded most often.
    const perPerson = new Map();
    for (const [p, e] of pairs) {
      if (!perPerson.has(p.pid)) perPerson.set(p.pid, { p, n: 0, won: 0 });
      const entry = perPerson.get(p.pid);
      entry.n += 1;
      if (e.w === true) entry.won += 1;
    }
    const h = document.createElement("h2");
    h.textContent = "Dažniausiai kelti asmenys";
    h.style.cssText = "margin:16px 0 6px;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)";
    holder.appendChild(h);
    const pt = document.createElement("table"); pt.className = "cmp";
    pt.innerHTML = "<thead><tr><th>Asmuo</th><th>Kandidatavimų</th><th>Išrinkta</th></tr></thead><tbody></tbody>";
    const top = [...perPerson.values()]
      .sort((a, b) => b.n - a.n || b.won - a.won || a.p.n.localeCompare(b.p.n, "lt"))
      .slice(0, 15);
    for (const { p, n, won: w } of top) {
      const tr = pt.tBodies[0].insertRow();
      const cell = tr.insertCell();
      const a = document.createElement("a");
      a.href = personPath(p);
      a.textContent = p.n;
      cell.appendChild(a);
      tr.insertCell().textContent = fmtInt(n);
      tr.insertCell().textContent = fmtInt(w);
    }
    const pwrap = makeScrollWrap(pt);
    holder.appendChild(pwrap);
  }
  select.addEventListener("change", render);
  followFacets((changed) => {
    const party = document.getElementById("fParty").value;
    if (changed === "fParty" && party) { select.value = party; save(); }
    render();
  });
  render();
}

// ---------------------------------------------------------------------------
// What each election's form asks (issue #162): concept x election, each cell
// shaded by how many of the election's records answer. An election missing
// from a concept's paths does not publish it (docs/concept-map.json), and
// that "never asked" is the fact a reader of a 55-schema corpus needs first.
// ---------------------------------------------------------------------------

function showCoverage() {
  renderToken += 1;
  setActiveView("coverageBtn");
  clearActiveRows();
  const root = document.getElementById("person");
  root.innerHTML = "";
  const heading = document.createElement("h1");
  heading.style.cssText = "margin:0 0 4px;font-size:20px";
  heading.textContent = "Ką klausė kiekvienų rinkimų anketa";
  root.appendChild(heading);
  const coverage = INDEX.coverage;
  if (!coverage) {
    const missing = document.createElement("div");
    missing.className = "loading";
    missing.textContent = "Duomenų aprėpties suvestinė šiuo metu nepasiekiama. Kandidatų paieška ir kiti peržiūros būdai veikia toliau.";
    root.appendChild(missing);
    return;
  }
  const note = document.createElement("div");
  note.className = "aggnote";
  note.textContent = "Langelyje — kiek procentų tų rinkimų įrašų atsakė į klausimą; brūkšnys — tų rinkimų anketa šio klausimo neturėjo, o balsų eilutėse — tokių balsų duomenyse nėra. Neklausta nėra neatsakyta.";
  root.append(note, facetsIgnoredLine());
  const elections = (INDEX.elections || []).filter(e => coverage.filled[e.id]).reverse();
  const t = document.createElement("table");
  t.className = "covgrid";
  const head = t.createTHead().insertRow();
  const corner = document.createElement("th");
  corner.className = "concept";
  corner.textContent = "Laukas";
  head.appendChild(corner);
  for (const e of elections) {
    const th = document.createElement("th");
    th.className = "vert";
    // Turned inside its cell: a cell turned whole turns its borders too.
    const turned = document.createElement("span");
    turned.textContent = electionShortName(e.id);
    th.appendChild(turned);
    th.title = electionName(e.id);
    head.appendChild(th);
  }
  const body = t.createTBody();
  coverage.concepts.forEach((concept, index) => {
    const tr = body.insertRow();
    const th = document.createElement("th");
    th.className = "concept";
    th.textContent = CONCEPT_LABELS[concept] || deslug(concept);
    th.title = concept;
    tr.appendChild(th);
    for (const e of elections) {
      const td = tr.insertCell();
      const filled = coverage.filled[e.id][index];
      const records = coverage.records[e.id] || 0;
      if (filled == null) {
        td.className = "never";
        td.textContent = "—";
        td.title = `${th.textContent} — ${electionName(e.id)}: `
          + (VOTE_CONCEPTS.has(concept) ? "tokių balsų duomenyse nėra" : "anketa šio klausimo neturėjo");
        continue;
      }
      const share = records ? (100 * filled) / records : 0;
      td.textContent = String(Math.round(share));
      // From 97 % lightness (nobody answered) to 40 % (everybody did).
      td.style.background = `hsl(215, 55%, ${(97 - 0.57 * share).toFixed(1)}%)`;
      // Whichever of the two reads better there: never under 4.5:1.
      td.style.color = share > 81.4 ? "#fff" : "#000";
      td.title = `${th.textContent} — ${electionName(e.id)}: ${fmtInt(filled)} iš ${fmtInt(records)} (${share.toFixed(1).replace(".", ",")} %)`;
    }
  });
  const wrap = makeScrollWrap(t);
  root.appendChild(wrap);
}

function showMovers() {
  renderToken += 1;
  setActiveView("moversBtn");
  clearActiveRows();
  const root = document.getElementById("person");
  root.innerHTML = "";

  const bar = document.createElement("div");
  bar.style.cssText = "display:flex;gap:12px;align-items:center;margin-bottom:14px;flex-wrap:wrap";
  bar.innerHTML = `<h1 style="margin:0;font-size:20px">Didžiausi pokyčiai</h1>
    <select id="mvSeries" aria-label="Deklaracijos rodiklis" style="padding:6px 8px;border:1px solid var(--line);border-radius:6px">
      ${MONEY_SERIES.map(([label], i) => `<option value="${i}">${label}</option>`).join("")}
    </select>
    <select id="mvDir" aria-label="Pokyčių kryptis" style="padding:6px 8px;border:1px solid var(--line);border-radius:6px">
      <option value="desc">didžiausias padidėjimas</option>
      <option value="asc">didžiausias sumažėjimas</option>
    </select>
    <span class="stats" style="color:var(--muted);font-size:13px">pirma ir paskutinė deklaruota reikšmė; asmenys, ją deklaravę 2+ rinkimuose</span>`;
  root.appendChild(bar);
  const facetLine = document.createElement("div");
  root.appendChild(facetLine);
  const holder = document.createElement("div");
  root.appendChild(holder);

  function clearFacets() {
    for (const id of ["fElection", ...FACET_LABELS.map(([, s]) => s)]) {
      document.getElementById(id).value = "";
    }
    renderList();
    render();
  }

  function render() {
    const s = +document.getElementById("mvSeries").value;
    const dir = document.getElementById("mvDir").value;
    const income = MONEY_SERIES[s][1] === INCOME_PATH;
    const f = activeFilters();
    facetLine.replaceChildren();
    appendFacetNote(facetLine, facetNote(f, { withElection: true }), clearFacets);
    const rows = [];
    for (const p of INDEX.people) {
      // The ranking is over a person's whole money series, so the facets
      // scope which *people* are ranked rather than which of their
      // candidacies count — a filtered person's own first and last figure
      // is still what the row compares (issue #148).
      if (f.any && !p.e.some(e => candidacyMatches(e, f))) continue;
      const vals = p.e.filter(e => e.m && e.m[s] != null && !isContradicted(e, s));
      if (vals.length < 2) continue;
      const first = vals[0], last = vals[vals.length - 1];
      if (first.id === last.id) continue;
      const delta = last.m[s] - first.m[s];
      if (delta === 0) continue;
      rows.push({ p, first, last, delta });
    }
    rows.sort((a, b) => dir === "desc" ? b.delta - a.delta : a.delta - b.delta);
    const t = document.createElement("table"); t.className = "cmp ranking";
    t.innerHTML = `<thead><tr><th>#</th><th>Asmuo</th><th>Nuo</th><th>Iki</th><th>Δ</th></tr></thead><tbody></tbody>`;
    rows.slice(0, 100).forEach((r, i) => {
      const tr = t.tBodies[0].insertRow();
      tr.insertCell().textContent = String(i + 1);
      const nameCell = tr.insertCell();
      const a = document.createElement("a");
      a.href = personPath(r.p);
      a.textContent = `${r.p.n} · ${r.p.b || "?"}`;
      nameCell.appendChild(a);
      // "ds" marks an income figure that is the 1990s form's employment row
      // rather than a declared total (the `deklaruotos-pajamos` concept).
      const tag = (e) => electionShortName(e.id) + (income && e.ds ? ", darbo santykiai" : "") + (!income && e.vg ? ", be sutuoktinio" : "");
      tr.insertCell().textContent = `${fmtEUR(r.first.m[s])} (${tag(r.first)})`;
      tr.insertCell().textContent = `${fmtEUR(r.last.m[s])} (${tag(r.last)})`;
      const d = tr.insertCell();
      d.textContent = (r.delta > 0 ? "+" : "−") + fmtEUR(Math.abs(r.delta));
      d.style.color = r.delta > 0 ? "var(--win)" : "var(--danger)";
      d.style.fontVariantNumeric = "tabular-nums";
    });
    const wrap = makeScrollWrap(t);
    holder.replaceChildren(wrap);
    const notes = [
      income && NET_INCOME_NOTE,
      !income && rows.slice(0, 100).some(r => r.first.vg || r.last.vg) && SCOPE_NOTE,
    ].filter(Boolean);
    if (notes.length) {
      const note = document.createElement("div");
      note.className = "aggnote";
      note.textContent = notes.join(" ");
      holder.prepend(note);
    }
  }
  keepChoices(document.getElementById("mvSeries"), document.getElementById("mvDir"));
  document.getElementById("mvSeries").addEventListener("change", render);
  document.getElementById("mvDir").addEventListener("change", render);
  followFacets(render);
  render();
}

// Party switches (issue #199): who moved between organisations the most,
// and who ran the most times without moving. The metric is partySwitches()
// in lib/nominators.js; the rows are the whole index's, computed once on the
// first visit (about 140 ms over the 60,568 people) and kept.
const SWITCH_TOP = 55;
//: Rows a ranking shows before "Rodyti dar 50", so the second table is in reach.
const SWITCH_SHOWN = 5;
let switchRows = null;

function partySwitchRows() {
  if (!switchRows) {
    const roots = organisationRoots(INDEX.parties);
    switchRows = INDEX.people
      .map(p => ({ p, ...partySwitches(p.e, INDEX.elections || [], INDEX.parties, roots) }))
      .filter(r => r.elections);
  }
  return switchRows;
}

function showSwitches() {
  renderToken += 1;
  setActiveView("switchesBtn");
  clearActiveRows();
  const root = document.getElementById("person");
  root.innerHTML = "";
  const heading = document.createElement("h1");
  heading.style.cssText = "margin:0 0 4px;font-size:20px";
  heading.textContent = "Partijų keitimai";
  root.appendChild(heading);

  const rows = partySwitchRows();
  const switched = rows.filter(r => r.switches);
  const total = switched.reduce((n, r) => n + r.switches, 0);
  const lead = document.createElement("div");
  lead.className = "aggnote";
  lead.textContent = `Iš ${fmtInt(rows.length)} ${plural(rows.length, "kandidato", "kandidatų", "kandidatų")} ${fmtInt(switched.length)} bent kartą keitė partiją – iš viso ${fmtInt(total)} ${plural(total, "kartą", "kartus", "kartų")}.`;
  root.append(lead, facetsIgnoredLine());

  const wrap = document.createElement("div");
  wrap.className = "switches";
  root.appendChild(wrap);
  const section = (title, text) => {
    const sec = document.createElement("div"); sec.className = "sec";
    const h = document.createElement("h2"); h.textContent = title;
    sec.appendChild(h);
    if (text) {
      const d = document.createElement("div"); d.className = "aggnote";
      d.textContent = text;
      sec.appendChild(d);
    }
    wrap.appendChild(sec);
    return sec;
  };

  // The distribution as bars, 0 to 6+; a bar's width is its share of the
  // largest group, with a sliver left for a group too small to see.
  const buckets = [0, 0, 0, 0, 0, 0, 0];
  for (const r of rows) buckets[Math.min(6, r.switches)] += 1;
  const most = Math.max(...buckets, 1);
  const dist = section("Kiek kartų keitė", null);
  const bars = document.createElement("div");
  bars.className = "switchbars";
  bars.setAttribute("role", "list");
  buckets.forEach((n, i) => {
    const row = document.createElement("div");
    row.className = "switchbar";
    row.setAttribute("role", "listitem");
    const label = document.createElement("span");
    label.className = "switchbar-label";
    label.textContent = i === 0 ? "nė karto" : i === 6 ? "6 ir daugiau" : `${i} ${plural(i, "kartą", "kartus", "kartų")}`;
    const track = document.createElement("span");
    track.className = "switchbar-track";
    track.setAttribute("aria-hidden", "true");
    const fill = document.createElement("span");
    fill.style.width = n ? `max(2px, ${(100 * n / most).toFixed(2)}%)` : "0";
    track.appendChild(fill);
    const count = document.createElement("span");
    count.className = "switchbar-count";
    // A group too small to show at one decimal is "<0,1 %", not "0,0 %".
    const share = n && 1000 * n < rows.length ? "<0,1 %" : pct(n, rows.length);
    count.textContent = `${fmtInt(n)} (${share})`;
    row.append(label, track, count);
    bars.appendChild(row);
  });
  dist.appendChild(bars);

  // A name links to the person, and under it is their nominator line in
  // time order, folded and with tooltips as in the person's header.
  const personCell = (tr, p) => {
    const td = tr.insertCell();
    const a = document.createElement("a");
    a.href = personPath(p);
    a.textContent = `${p.n} · ${p.b || "?"}`;
    td.appendChild(a);
    const runs = nominatorRuns(p.e, INDEX.elections || []);
    if (runs.length) td.appendChild(nominatorLine(runs));
  };
  const table = (heads, list, cells) => {
    const t = document.createElement("table"); t.className = "cmp ranking";
    t.innerHTML = `<thead><tr>${heads.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody></tbody>`;
    list.forEach((r, i) => {
      const tr = t.tBodies[0].insertRow();
      tr.insertCell().textContent = String(i + 1);
      personCell(tr, r.p);
      for (const value of cells(r)) {
        const td = tr.insertCell(); td.className = "num";
        td.textContent = fmtInt(value);
      }
    });
    return truncateRows(makeScrollWrap(t), SWITCH_SHOWN);
  };

  // Ties go to more distinct organisations, then to more elections.
  const movers = [...switched]
    .sort((a, b) => b.switches - a.switches || b.organisations - a.organisations || b.elections - a.elections)
    .slice(0, SWITCH_TOP);
  section("Dažniausiai keitę partiją", null)
    .appendChild(table(["#", "Asmuo", "Keitė", "Partijų", "Rinkimų"], movers, r => [r.switches, r.organisations, r.elections]));

  // One candidacy without a switch says nothing about loyalty.
  const loyal = rows.filter(r => !r.switches && r.elections > 1)
    .sort((a, b) => b.elections - a.elections)
    .slice(0, SWITCH_TOP);
  section("Ištikimiausi savo partijai", null)
    .appendChild(table(["#", "Asmuo", "Rinkimų"], loyal, r => [r.elections]));

  const method = section("Kaip skaičiuojama", null);
  const intro = document.createElement("p");
  intro.className = "aggnote";
  intro.textContent = "Keitimu laikomas perėjimas į kitą partiją, koaliciją ar rinkimų komitetą, išsikėlimas pačiam ir grįžimas į ankstesnę partiją.";
  // Its own paragraph, so the list reads as what is *not* a switch.
  const exclusions = document.createElement("p");
  exclusions.className = "aggnote";
  exclusions.textContent = "Neskaičiuojama:";
  const list = document.createElement("ul");
  list.className = "aggnote switch-method";
  for (const text of [
    "partijos pervadinimas ar susijungimas (pvz., Tėvynės sąjunga → TS-LKD);",
    "kandidatavimas koalicijoje, kurioje yra ta pati partija (pvz., LSDP → A. Brazausko socialdemokratinė koalicija → LSDP);",
    "rinkimai be iškėlėjo, pvz., prezidento.",
  ]) {
    const li = document.createElement("li"); li.textContent = text;
    list.appendChild(li);
  }
  const outro = document.createElement("p");
  outro.className = "aggnote";
  outro.textContent = "„Partijų“ – kiek skirtingų partijų, koalicijų ar komitetų kandidatą kėlė (išsikėlimas pačiam neskaičiuojamas).";
  method.append(intro, exclusions, list, outro);
}

// What a chart drawn into the person pane has to fit into: the pane's own
// content box less the card's padding and border. Read at build time because
// the pane is not in the document yet, and floored so a hidden or unmeasured
// pane (a detached test fixture, a display:none tab) still draws a chart
// rather than a sliver.
// A pane that asked to open on its right-hand end, now that it has a width.
function scrollRightOnce(pane) {
  if (pane.dataset.scrollRight !== "1") return;
  delete pane.dataset.scrollRight;
  for (const wrap of pane.querySelectorAll(".chartwrap")) wrap.scrollLeft = wrap.scrollWidth;
}

function availableWidth() {
  const pane = document.getElementById("person");
  if (!pane) return 280;
  const pad = getComputedStyle(pane);
  const inner = pane.clientWidth - parseFloat(pad.paddingLeft) - parseFloat(pad.paddingRight)
    - 34   // the .ecard's own 16px padding either side, and its 1px border
    - 17;  // and the pane's own vertical scrollbar, which a record's worth of
           // content brings with it *after* this is read: measured 15px in
           // the browser, so a 6-candidacy chart came out 15px too wide and
           // scrolled by exactly that.
  return Math.max(280, inner);
}

function buildAssetPane(loaded, failedCount, width) {
  const pane = document.createElement("div");
  const cols = loaded.map(([e, r]) => ({
    label: electionShortName(e.id),
    values: MONEY_SERIES.map(([, path]) => moneyEUR(r, path)),
    employmentOnly: incomeIsEmploymentOnly(r),
    net: incomeIsNet(e.id),
    ownOnly: !!e.vg,
    contradicted: e.me || [],
  }));
  const allValues = cols.flatMap(c => c.values.filter(v => v != null));
  if (!allValues.length) {
    // "Nothing was declared" is a claim about the data. With every record
    // failing to load it is a claim about nothing, and the pane made it
    // anyway (issue #148); say which of the two this is.
    pane.innerHTML = failedCount
      ? `<div class="loading">Nėra ką rodyti: ${failedCount} ${plural(failedCount, "įrašas", "įrašai", "įrašų")} neįkelti, o iš įkeltų nė vienas neturi turto ar pajamų duomenų.</div>`
      : `<div class="loading">Nė vienuose šio asmens rinkimuose turto ar pajamų nedeklaruota.</div>`;
    return pane;
  }

  const drawn = cols.map(col => col.values.map((v, s) => (col.contradicted.includes(s) ? null : v)));
  const { wrap: chartWrap, marks, x, y, baseline, groupW } = chartFrame({
    labels: cols.map(col => col.label),
    max: Math.max(...drawn.flat().filter(v => v != null), 1),
    width, tickText: fmtEUR, slant: true,
    name: "Turto ir pajamų deklaracijos pagal rinkimus; reikšmės pateiktos lentelėje po diagrama",
  });
  const barW = Math.min(30, Math.max(7, groupW * 0.24));
  drawn.forEach((values, i) => values.forEach((v, s) => {
    if (v == null) return;
    const [label, , color] = MONEY_SERIES[s];
    const h = Math.max(1.5, baseline - y(v));
    const bar = svgNode("rect", {
      x: (x(i) + (s - 1) * (barW + 3) - barW / 2).toFixed(1), y: (baseline - h).toFixed(1),
      width: barW.toFixed(1), height: h.toFixed(1), fill: color, rx: 2,
    });
    bar.append(svgNode("title", {}, `${label}: ${fmtEUR(v)}`));
    marks.append(bar);
  }));

  const card = document.createElement("div"); card.className = "ecard";
  card.style.padding = "16px";
  card.innerHTML =
    `<div style="display:flex;gap:18px;margin-top:8px;font-size:13px;color:var(--muted);flex-wrap:wrap">` +
    MONEY_SERIES.map(([label, , color]) =>
      `<span><span style="display:inline-block;width:11px;height:11px;background:${color};border-radius:2px;margin-right:5px"></span>${label}</span>`
    ).join("") +
    `<span style="margin-left:auto">nėra stulpelio — nedeklaruota arba nepaskelbta · tikslios sumos — lentelėje po diagrama` +
    `</span></div>`;
  card.prepend(watchScrollWrap(chartWrap));
  pane.appendChild(card);
  // A chart too wide for its wrapper opens on the newest election, not the
  // oldest: the fade on the left says the earlier ones are there.
  // It has to run when the tab is shown -- the pane is built `display: none`,
  // where every width is 0.
  pane.dataset.scrollRight = "1";

  // The table follows the other election lists (newest first); the chart
  // keeps time moving from left to right.
  const newestCols = [...cols].reverse();
  const t = document.createElement("table"); t.className = "cmp"; t.style.marginTop = "14px";
  t.innerHTML = "<thead><tr><th>Rodiklis</th></tr></thead><tbody></tbody>";
  for (const col of newestCols) { const th = document.createElement("th"); th.textContent = col.label; t.tHead.rows[0].appendChild(th); }
  let employmentOnly = false;
  MONEY_SERIES.forEach(([label, path], s) => {
    const tr = t.tBodies[0].insertRow();
    const th = document.createElement("th"); th.textContent = label; tr.appendChild(th);
    newestCols.forEach((col) => {
      const td = tr.insertCell();
      td.textContent = col.values[s] == null ? "—" : fmtEUR(col.values[s]);
      if (col.values[s] == null) td.className = "null";
      if (path === INCOME_PATH && col.values[s] != null && col.employmentOnly) {
        employmentOnly = true;
        td.textContent += " *";
        td.title = "Tik su darbo santykiais susijusios pajamos";
      }
      if (col.contradicted.includes(s)) td.textContent += ` (${CONTRADICTED_NOTE}, diagramoje nerodoma)`;
    });
  });
  const tableWrap = makeScrollWrap(t);
  pane.appendChild(tableWrap);
  const income = MONEY_SERIES.findIndex(([, path]) => path === INCOME_PATH);
  const withIncome = cols.filter(col => col.values[income] != null);
  if (withIncome.some(col => col.net) && withIncome.some(col => !col.net)) {
    const note = document.createElement("div");
    note.className = "aggnote";
    note.textContent = NET_INCOME_NOTE;
    pane.appendChild(note);
  }
  const withAssets = newestCols.filter(col => col.values.some((v, s) => v != null && s !== income));
  if (withAssets.some(col => col.ownOnly) && withAssets.some(col => !col.ownOnly)) {
    const note = document.createElement("div");
    note.className = "aggnote";
    note.textContent = `Be sutuoktinio turto: ${withAssets.filter(col => col.ownOnly).map(col => col.label).join(", ")}. `
      + "Kitų rinkimų deklaracijos gali apimti ir šeimos turtą.";
    pane.appendChild(note);
  }
  if (employmentOnly) {
    const note = document.createElement("div");
    note.className = "aggnote";
    note.textContent = "* 1996–2000\u00a0m. deklaracijų išrašuose bendra pajamų suma prieštarauja pačios deklaracijos "
      + "1 eilutei, todėl neskelbiama; rodoma tos eilutės suma — tik su darbo santykiais susijusios pajamos.";
    pane.appendChild(note);
  }
  return pane;
}

boot();
