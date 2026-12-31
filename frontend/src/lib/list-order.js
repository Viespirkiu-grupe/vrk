// How voters changed the parties' lists (issue #231). A list is handed in in
// one order, the votes put it into another, and the seats follow that one.
// Who would have got them in the party's order is worked out when the index is
// built (scraper/shared/saraso_vietos.py); this only shows it.
import { element } from "./dom.js";
import { svgNode } from "./chart.js";
import { hasMap } from "./election-map.js";
import { fmtInt, plural } from "./format.js";
import { nameSlug, personPath } from "./routes.js";
import { summaryPath } from "./summary-address.js";

//: A candidacy's `ls`; saraso_vietos.py says what each means.
const SEAT_EITHER_WAY = 1, SEAT_BY_VOTERS = 2, SEAT_LOST_BY_VOTERS = 3, LEFT_OUT = 4;

const KINDS = new Set(["seimo", "ep", "savivaldybiu"]);
const DEFAULT_MUNICIPALITY = "vilniaus-miesto-savivaldybe";

const listParty = (e) => e.lk || e.p;

//: May this election have such lists? By-elections to the Seimas have none.
function hasLists({ kind, date, parent } = {}) {
  return date >= "2000" && KINDS.has(kind) && !(kind === "seimo" && parent);
}

//: The lists that won a seat: { party, sv, seats, changed, members }, the
//: members in the final order, whoever has no final place last.
function electionLists(people, inTerm) {
  const lists = new Map();
  for (const p of people) {
    for (const e of p.e) {
      if (e.lp == null || !inTerm(e)) continue;
      // March and June 2015 are one term and two votes.
      const key = [e.id, e.sv, listParty(e)].join("|");
      if (!lists.has(key)) lists.set(key, { party: listParty(e), sv: e.sv, seats: 0, changed: 0, members: [] });
      const list = lists.get(key);
      list.members.push({ p, e });
      if (e.ls === SEAT_EITHER_WAY || e.ls === SEAT_BY_VOTERS) list.seats += 1;
      if (e.ls === SEAT_BY_VOTERS) list.changed += 1;
    }
  }
  const won = [...lists.values()].filter(list => list.seats);
  for (const { members } of won) members.sort((a, b) => (a.e.pp ?? Infinity) - (b.e.pp ?? Infinity) || a.e.lp - b.e.lp);
  return won;
}

function listText(list, name) {
  if (!list.changed) return `${name}: pirmumo balsai išrinktųjų nepakeitė.`;
  const first = `${name}: dėl pirmumo balsų pateko ${fmtInt(list.changed)} iš ${fmtInt(list.seats)} ${plural(list.seats, "išrinktojo", "išrinktųjų", "išrinktųjų")}.`;
  const jump = ({ e }) => e.lp - e.pp;
  const best = list.members.filter(({ e }) => e.ls === SEAT_BY_VOTERS).reduce((a, b) => (jump(b) > jump(a) ? b : a));
  return jump(best) > 0
    ? `${first} Didžiausias šuolis: ${best.p.n}, iš ${best.e.lp} vietos į ${best.e.pp}.`
    : first;
}

//: How many final places the chart always shows.
const SHOWN = 12;

//: Which rows the chart has. `rows` places stand on both sides; under them,
//: after a gap, the people who missed a seat and ended lower, and the party's
//: places beyond the last row. A line runs from row `left` to row `right`.
function chartRows({ members }) {
  const ranked = members.filter(({ e }) => e.pp != null);
  const seated = ranked.filter(({ e }) => e.ls === SEAT_EITHER_WAY || e.ls === SEAT_BY_VOTERS);
  const last = Math.max(SHOWN, seated.at(-1).e.pp + 1);
  const above = ranked.filter(({ e }) => e.pp <= last);
  const shown = [...above, ...ranked.filter(({ e }) => e.pp > last && e.ls === SEAT_LOST_BY_VOTERS)];
  const rows = above.length;
  const under = shown.filter(({ e }) => e.lp > rows).sort((a, b) => a.e.lp - b.e.lp);
  return {
    rows,
    total: under.length || shown.length > rows ? rows + 1 + Math.max(under.length, shown.length - rows) : rows,
    under: under.map(({ e }) => e.lp),
    lines: shown.map((member, i) => ({
      ...member,
      left: member.e.lp > rows ? rows + 1 + under.indexOf(member) : member.e.lp - 1,
      right: i < rows ? i : i + 1,
    })),
  };
}

//: Won in a constituency or as mayor, so needed no seat of the list.
const wonElsewhere = (e) => e.w === true && !(e.ls >= SEAT_EITHER_WAY);
const elsewhere = (kind) => (kind === "seimo"
  ? { one: "išrinktas (-a) vienmandatėje apygardoje", all: "išrinkti vienmandatėje apygardoje", cell: "taip, vienmandatėje apygardoje" }
  : { one: "išrinktas (-a) meru (-e)", all: "išrinkti merais", cell: "taip, meru (-e)" });

const LINES = {
  [SEAT_BY_VOTERS]: { class: "gained", one: "išrinktas (-a) dėl pirmumo balsų", all: "išrinkti dėl pirmumo balsų" },
  [SEAT_LOST_BY_VOTERS]: { class: "missed", one: "pagal partijos eilę būtų išrinktas (-a)", all: "būtų išrinkti pagal partijos eilę" },
};

function seatText(e, kind) {
  if (e.ls === SEAT_EITHER_WAY) return "taip";
  if (e.ls === SEAT_BY_VOTERS) return "taip, dėl pirmumo balsų";
  if (e.ls === SEAT_LOST_BY_VOTERS) return "ne, nors pagal partijos eilę būtų";
  if (e.ls === LEFT_OUT && e.w === true) return "taip, vėliau, kito nario vietoje";
  return wonElsewhere(e) ? elsewhere(kind).cell : "ne";
}

const ROW = 30;
const rowAt = (row) => row * ROW + ROW / 2;

const legendMark = (className, hollow = false) => {
  const svg = svgNode("svg", { width: 30, height: 12, "aria-hidden": "true" });
  const line = svgNode("g", { class: className });
  line.append(svgNode("line", { x1: 0, y1: 6, x2: 30, y2: 6 }));
  if (hollow) line.append(svgNode("circle", { cx: 24, cy: 6, r: 4 }));
  svg.append(line);
  return svg;
};

function personLink(p) {
  const link = element("a", "", p.n);
  link.href = personPath(p);
  return link;
}

function slopeChart(list, kind) {
  const { rows, total, under, lines } = chartRows(list);
  const chart = element("div", "slope");
  const heads = element("div", "slope-heads");
  heads.append(element("span", "", "Partijos eilė"), element("span", "", "Galutinė eilė"));
  const body = element("div", "slope-body");
  body.style.height = `${total * ROW}px`;
  // The names on the right say both places, so the left side is for the eye.
  const left = element("div", "slope-left");
  left.setAttribute("aria-hidden", "true");
  const at = (node, row) => { node.style.top = `${row * ROW}px`; return node; };
  const from = new Set(lines.map(line => line.left));
  for (let row = 0; row < rows; row++) left.append(at(element("span", from.has(row) ? "" : "unused", String(row + 1)), row));
  under.forEach((place, i) => left.append(at(element("span", "", String(place)), rows + 1 + i)));
  if (total > rows) left.append(at(element("span", "unused", "⋮"), rows));

  // Lines end at a share of the width, so the drawing needs no measuring.
  const svg = svgNode("svg", { "aria-hidden": "true", width: "100%", height: total * ROW });
  // The two that matter are drawn over the rest.
  for (const { e, left: a, right: b } of [...lines].sort((x, y) => (x.e.ls in LINES) - (y.e.ls in LINES))) {
    const group = svgNode("g", { class: `${(LINES[e.ls] || {}).class || "other"}${wonElsewhere(e) ? " elsewhere" : ""}` });
    group.append(
      svgNode("line", { x1: "0%", y1: rowAt(a), x2: "100%", y2: rowAt(b) }),
      svgNode("circle", { cx: "0%", cy: rowAt(a), r: 4 }),
      svgNode("circle", { cx: "100%", cy: rowAt(b), r: 4 }));
    svg.append(group);
  }

  const names = element("ul", "slope-names");
  for (const { p, e, right } of lines) {
    const line = LINES[e.ls];
    const row = at(element("li", line ? line.class : ""), right);
    const link = personLink(p);
    link.title = p.n;
    row.append(element("span", "slope-place", String(e.pp)), link);
    row.append(element("span", "sr", `, partijos eilėje ${e.lp}${line ? `, ${line.one}` : wonElsewhere(e) ? `, ${elsewhere(kind).one}` : ""}`));
    names.append(row);
  }
  if (total > rows) {
    const gap = at(element("li", "unused", "⋮"), rows);
    gap.setAttribute("aria-hidden", "true");
    names.append(gap);
  }
  const drawing = element("div", "slope-lines");
  drawing.append(svg);
  body.append(left, drawing, names);
  chart.append(heads, body);

  const legend = element("div", "votes-legend slope-legend");
  const explain = (mark, text) => {
    const item = element("span");
    item.append(mark, text.charAt(0).toUpperCase() + text.slice(1));
    legend.append(item);
  };
  for (const [ls, line] of Object.entries(LINES)) {
    if (lines.some(({ e }) => e.ls === Number(ls))) explain(legendMark(line.class), line.all);
  }
  if (lines.some(({ e }) => wonElsewhere(e))) explain(legendMark("other elsewhere", true), elsewhere(kind).all);
  if (legend.childElementCount) chart.append(legend);
  return chart;
}

function listTable({ members }, kind) {
  const table = element("table", "cmp ranking list-order-table");
  const heads = table.createTHead().insertRow(), body = table.createTBody();
  for (const text of ["Galutinė vieta", "Asmuo", "Vieta partijos eilėje", "Ar išrinktas (-a)"]) heads.append(element("th", "", text));
  for (const { p, e } of members) {
    const row = body.insertRow(), seat = seatText(e, kind);
    row.className = (LINES[e.ls] || {}).class || (seat === "ne" ? "not-seated" : "");
    row.insertCell().textContent = e.pp ?? "—";
    row.insertCell().append(personLink(p));
    row.insertCell().textContent = e.lp;
    row.insertCell().textContent = seat;
  }
  return table;
}

function drawList(list, name, kind, makeScrollWrap) {
  const whole = element("details", "campaign-list whole-table");
  whole.append(element("summary", "", "Visas sąrašas lentelėje"), makeScrollWrap(listTable(list, kind)));
  return [
    element("p", "list-order-text", listText(list, name)),
    slopeChart(list, kind),
    whole,
  ];
}

function picker(label, act) {
  const wrap = element("label", "list-order-pick");
  const select = element("select");
  wrap.append(element("span", "", label), select);
  select.addEventListener("change", () => act(select.value));
  return { wrap, select };
}

function offer(select, options, chosen) {
  select.replaceChildren(...options.map(([value, text]) => new Option(text, value, false, value === chosen)));
}

//: The section „Kaip rinkėjai pakeitė sąrašus“, made once for the view: a
//: filter redraws everything around it and puts the same node back.
//:
//: `page` is what the caller has: `order` (the index file, `ready` and
//: `get()`), `people()`, `election(id)`, `inElection`, `partyLabel`,
//: `municipalities`, `sidebarMunicipality()`, `mapList(id, choices)`, the list
//: the election map shows, or null while that is not known, `mapAfter(id, party,
//: choices)`, the map's own choice once `party` is picked here, `pick(choices)`,
//: which writes the address and shows the view again, `makeScrollWrap`, `failed(err, again)`,
//: which makes the message of a failed load, and `drawn()`, called once.
function listOrderSection(page) {
  const node = element("section", "sec list-order");
  node.id = "listOrder";
  node.tabIndex = -1;
  const ignored = element("p", "aggnote");
  const picks = element("div", "list-order-picks");
  const municipality = picker("Savivaldybė", value => page.pick({ savivaldybe: value }));
  // With the municipality on screen, which may be the sidebar's: a link to a
  // council's list has to name the council. Elsewhere it is the map's choice.
  const party = picker("Sąrašas", value => page.pick({
    sarasas: value, zemelapis: page.mapAfter(asked.id, value, asked.choices), ...(municipality.wrap.hidden ? {} : { savivaldybe: municipality.select.value }),
  }));
  picks.append(municipality.wrap, party.wrap);
  const content = element("div");
  node.append(element("h2", "", "Kaip rinkėjai pakeitė sąrašus"), ignored, picks, content);

  let asked = null, known = null, lists = [], onScreen = null, told = false;

  const wait = (parts) => {
    onScreen = null;
    picks.hidden = true;
    content.replaceChildren(...parts);
  };

  // This section's own wait: the file may be on its way for one the reader
  // has left since.
  let waiting = false;
  function load() {
    waiting = true;
    wait([element("div", "loading", "kraunama…")]);
    page.order.get().then(
      () => { waiting = false; if (node.isConnected) draw(); },
      (err) => { waiting = false; if (node.isConnected) wait([page.failed(err, load)]); });
  }

  //: The lists of the election on screen, once the file is in.
  function listsHere() {
    const { id } = asked;
    if (known !== id) {
      lists = electionLists(page.people(), e => page.inElection(e, id));
      known = id;
    }
    return lists;
  }

  function draw() {
    const { id, choices } = asked;
    const election = page.election(id);
    listsHere();
    node.hidden = !lists.length;
    if (!lists.length) return;
    picks.hidden = false;

    let here = lists;
    municipality.wrap.hidden = election.kind !== "savivaldybiu";
    if (!municipality.wrap.hidden) {
      const names = new Map([...new Set(lists.map(list => list.sv))].map(sv => [nameSlug(page.municipalities[sv]), sv]));
      const sidebar = nameSlug(page.municipalities[page.sidebarMunicipality()]);
      const options = [...names].map(([slug, sv]) => [slug, page.municipalities[sv]]).sort((a, b) => a[1].localeCompare(b[1], "lt"));
      const chosen = [choices.savivaldybe, sidebar, DEFAULT_MUNICIPALITY].find(slug => names.has(slug)) || options[0][0];
      offer(municipality.select, options, chosen);
      here = lists.filter(list => list.sv === names.get(chosen));
    }
    // One choice with the map. A list picked there that won no seat here is
    // said to have won none; one nobody picked gives way to the largest.
    const bySeats = [...here].sort((a, b) => b.seats - a.seats || a.party.localeCompare(b.party));
    const onMap = page.mapList(id, choices);
    const find = (key) => here.find(({ party }) => party === key);
    const picked = onMap && (choices.sarasas || choices.zemelapis) === onMap;
    const list = find(choices.sarasas) || find(onMap || (hasMap(election) && choices.zemelapis)) || (picked ? null : bySeats[0]);
    const shown = list ? list.party : onMap;
    offer(party.select, [...bySeats.map(option => option.party), ...(list ? [] : [onMap])].map(key => [key, page.partyLabel(key)]), shown);
    if (list) {
      if (list !== onScreen) content.replaceChildren(...drawList(list, page.partyLabel(shown), election.kind, page.makeScrollWrap));
    } else {
      content.replaceChildren(element("p", "list-order-text", `${page.partyLabel(shown)}: ${municipality.wrap.hidden ? "" : "šioje savivaldybėje "}pagal šį sąrašą niekas neišrinktas.`));
    }
    onScreen = list;
    if (!told) { told = true; page.drawn(); }
  }

  //: `filtered` says whether the sidebar narrows the rest of the view.
  function show(id, choices, filtered) {
    asked = { id, choices };
    ignored.hidden = !filtered;
    node.hidden = !hasLists(page.election(id));
    if (node.hidden) return;
    ignored.textContent = page.election(id).kind === "savivaldybiu"
      ? "Iš šoninių filtrų šiai daliai taikoma tik savivaldybė."
      : "Šoniniai filtrai šiai daliai netaikomi.";
    if (page.order.ready) draw();
    else if (!waiting) load();
  }

  //: Did the list win a seat in the election on screen? Undefined while not known.
  const stood = (id) => {
    if (!hasLists(page.election(asked.id))) return false;
    return page.order.ready ? listsHere().some(list => list.party === id) : undefined;
  };
  return { node, show, stood };
}

//: The record's keys that hold a place on the list, and the block of each.
const PLACE_KEYS = {
  kandidatavimas: ["porinkiminisNumerisSarase"],
  daugiamandate: ["numerisSarase"],
  tarybosNarys: ["listPosition", "postElectionPosition"],
  // Those ending in `-2` and `buves-numeris-sarase` are the place on the
  // party's own list inside a coalition, and stay.
  kita: ["numeris-sarase", "priesrinkiminis-numeris-sarase", "porinkiminis-numeris-sarase", "porinkiminis-eiles-numeris"],
};

const hasPlaces = (e) => e.lp != null && e.pp != null;

//: A section of a record without the places `placesLine` says.
function withoutPlaces(value, key) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return value;
  const said = PLACE_KEYS[key] || [];
  return Object.fromEntries(Object.entries(value)
    .filter(([name]) => !said.includes(name))
    .map(([name, inner]) => [name, name in PLACE_KEYS ? withoutPlaces(inner, name) : inner]));
}

//: Both places in one line of an opened election card. `municipality` is the
//: name of the council's.
function placesLine(e, municipality) {
  const line = element("p", "list-places", `Sąraše: partijos skirta vieta ${e.lp}, galutinė ${e.pp}.`);
  if (e.ls === SEAT_BY_VOTERS) line.append(" Išrinktas (-a) dėl pirmumo balsų.");
  if (e.ls === SEAT_LOST_BY_VOTERS) line.append(" Pagal partijos eilę būtų išrinktas (-a).");
  if (e.ls != null) {
    const link = element("a", "", "Visas sąrašas");
    link.href = summaryPath({ rinkimai: e.id, sarasas: listParty(e), savivaldybe: municipality && nameSlug(municipality) });
    line.append(" ", link);
  }
  return line;
}

export { hasLists, electionLists, listText, chartRows, seatText, listOrderSection, hasPlaces, withoutPlaces, placesLine };
