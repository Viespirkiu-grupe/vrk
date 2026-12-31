// The result of one election in every municipality (issue #234): a map per
// party list, or per candidate for president, and the change since the last
// election of the same kind. scripts/build_election_map.py makes the two files
// this reads and decides which lists can be compared; here it only divides
// and subtracts.
import { element } from "./dom.js";
import { svgNode } from "./chart.js";
import { fmtInt, plural } from "./format.js";
import { CONTINENTS, DISC } from "./globe.js";
import { nameSlug, personPath } from "./routes.js";

//: Has this election a map? The general ones from 2016 do. It is asked before
//: municipality-votes.json loads, so that the section keeps its place;
//: tests/test_election_map_page.py holds the two to the same elections.
const KINDS = new Set(["seimo", "ep", "savivaldybiu", "prezidento"]);
const hasMap = ({ kind, date, parent } = {}) => date >= "2016" && KINDS.has(kind) && !parent;

//: How many small maps the picker opens with, and in how many municipalities
//: a council list must have stood to get one.
const SHOWN = 8, ENOUGH = 10;

//: Percent, and percentage points, where the next colour begins.
const RESULT_LIMITS = [5, 10, 20, 30, 45], RUNOFF_LIMITS = [20, 35, 50, 65, 80];
const CHANGE_LIMITS = [1, 5, 10], PRESIDENT_CHANGE_LIMITS = [5, 10, 15];

const percent = (part, whole) => (100 * part) / whole;
const decimal = (n) => Math.abs(n).toFixed(1).replace(".", ",");
const share = (n) => `${decimal(n)}\u00a0%`;
//: What rounds to nothing has no sign.
const signed = (n, text) => (parseFloat(text.replace(",", ".")) === 0 ? text : `${n > 0 ? "+" : "−"}${text}`);
const points = (n) => signed(n, decimal(n));
const POINTS = "proc.\u00a0p.";
const ballots = (n) => `${fmtInt(n)} ${plural(n, "balsas", "balsai", "balsų")}`;

const keyOf = (list) => list.p || nameSlug(list.c);

//: One round of an election with its earlier round, if there is one.
function roundOf(votes, id, turn) {
  const election = votes.elections[id];
  const previous = election.previous ? votes.elections[election.previous].rounds[turn] : null;
  return { ...election.rounds[turn], kind: election.kind, runoff: turn > 0, previous };
}

//: The lists a list is compared with, or null: `was` says why not.
function earlier(round, list) {
  if (!round.previous || !list.was || list.was.why) return null;
  const { p, c } = list.was;
  return round.previous.lists.filter(before => (p ? p.includes(before.p) : before.c === c));
}

const total = (lists, at) => lists.reduce((n, list) => n + votesAt(list, at), 0);

//: Votes abroad belong to no municipality. They are the place after the last
//: one: `at` is then `round.m.length`.
const votesAt = (list, at) => (at == null ? list.v : at === list.m.length ? list.a : list.m[at]);
//: [electors, voters, valid votes] there.
function countsAt(round, at) {
  if (at != null && at < round.m.length) return round.m[at];
  const { electors, voters, valid } = at == null ? round : round.abroad;
  return [electors, voters, valid];
}

//: A list's result in municipality `at`, abroad, or everywhere, votes abroad
//: included, without one: { votes, share, before, change, votesChange }, the
//: last three null where nothing can be compared, and null where the list did
//: not stand.
function resultOf(round, list, at) {
  const votes = votesAt(list, at);
  if (votes == null) return null;
  const now = percent(votes, countsAt(round, at)[2]);
  const lists = earlier(round, list);
  if (!lists) return { votes, share: now, before: null, change: null, votesChange: null };
  const then = total(lists, at);
  const before = percent(then, countsAt(round.previous, at)[2]);
  return { votes, share: now, before, change: now - before, votesChange: votes - then };
}

//: Every municipality of the list: { at, first, ...resultOf } or null.
function resultsOf(round, list) {
  return round.m.map((_, at) => {
    const result = resultOf(round, list, at);
    if (!result) return null;
    return { at, first: round.lists.every(other => (other.m[at] ?? 0) <= result.votes), ...result };
  });
}

const most = (results, key) => results.reduce((a, b) => (b[key] > a[key] ? b : a));
const least = (results, key) => results.reduce((a, b) => (b[key] < a[key] ? b : a));

const inside = (name) => name.replace(/savivaldybė$/, "savivaldybėje");
const outOf = (n) => `${fmtInt(n)} ${plural(n, "savivaldybės", "savivaldybių", "savivaldybių")}`;

//: The sentence after the list's name.
function resultText(round, list, names) {
  const stood = resultsOf(round, list).filter(Boolean);
  const first = stood.filter(result => result.first).length;
  const top = most(stood, "share"), bottom = least(stood, "share");
  return `: ${share(resultOf(round, list).share)} balsų. ` +
    (first ? `Pirmoji vieta – ${fmtInt(first)} iš ${outOf(stood.length)}. ` : "") +
    `Daugiausia – ${inside(names[top.at])} (${share(top.share)}), mažiausiai – ${inside(names[bottom.at])} (${share(bottom.share)}).`;
}

function changeText(round, list, names) {
  const results = resultsOf(round, list).filter(Boolean);
  const up = results.filter(result => result.change > 0).length, down = results.filter(result => result.change < 0).length;
  const fell = down > results.length / 2;
  const top = most(results, "change"), bottom = least(results, "change");
  return `: dalis ${fell ? "sumažėjo" : "padidėjo"} ${fmtInt(fell ? down : up)} iš ${outOf(results.length)}, ` +
    `iš viso ${points(resultOf(round, list).change)} ${POINTS} ` +
    `Nuo ${points(bottom.change)} (${names[bottom.at]}) iki ${points(top.change)} (${names[top.at]}).`;
}

//: Why a list has no change map; `year` is the earlier election's.
const NOT_COMPARED = {
  new: () => "Naujas sąrašas, palyginti nėra su kuo.",
  "coalition-then": (year) => `${year}\u00a0m. dalyvavo koalicijoje.`,
  "coalition-now": (year) => `Tokios koalicijos ${year}\u00a0m. nebuvo.`,
  candidate: (year) => `${year}\u00a0m. nekandidatavo.`,
};

//: The same in the municipality's table, where a line is short.
const NOT_COMPARED_SHORT = {
  new: "naujas sąrašas", "coalition-then": "buvo koalicijoje", "coalition-now": "nauja koalicija", candidate: "nekandidatavo",
};

const stepOf = (value, limits) => limits.filter(limit => value >= limit).length;

//: The colour class of a municipality: `r0`-`r5`, `g1`-`g3`, `l1`-`l3`,
//: `same`, or `none` where the list did not stand.
function colourOf(result, mode, round) {
  if (!result) return "none";
  if (mode === "result") return `r${stepOf(result.share, round.runoff ? RUNOFF_LIMITS : RESULT_LIMITS)}`;
  const step = stepOf(Math.abs(result.change), round.kind === "prezidento" ? PRESIDENT_CHANGE_LIMITS : CHANGE_LIMITS);
  return step ? `${result.change > 0 ? "g" : "l"}${step}` : "same";
}

//: The limits between the legend's colours, as they stand under it.
function limitsOf(mode, round) {
  if (mode === "result") return (round.runoff ? RUNOFF_LIMITS : RESULT_LIMITS).map(String);
  const limits = round.kind === "prezidento" ? PRESIDENT_CHANGE_LIMITS : CHANGE_LIMITS;
  return [...[...limits].reverse().map(limit => `−${limit}`), ...limits.map(limit => `+${limit}`)];
}

//: The legend's [class, text] in the order of the values: always the whole
//: scale, also the steps this map does not reach, so that it stays put while
//: the reader goes from list to list.
function legendOf(mode, round) {
  if (mode === "result") {
    const limits = round.runoff ? RUNOFF_LIMITS : RESULT_LIMITS;
    return [...limits, null].map((limit, i) => [`r${i}`,
      i === 0 ? `iki ${limit} %` : limit == null ? `nuo ${limits[i - 1]} %` : `${limits[i - 1]}–${limit} %`]);
  }
  const [a, b, c] = round.kind === "prezidento" ? PRESIDENT_CHANGE_LIMITS : CHANGE_LIMITS;
  return [
    ["l3", `−${c} ir mažiau`], ["l2", `nuo −${b} iki −${c}`], ["l1", `nuo −${a} iki −${b}`], ["same", `mažiau nei ${a}`],
    ["g1", `nuo +${a} iki +${b}`], ["g2", `nuo +${b} iki +${c}`], ["g3", `+${c} ir daugiau`],
  ];
}

//: The lists with a small map, and the one shown when nobody has chosen: the
//: largest, or the president elected.
const pickable = (round) => (round.kind === "savivaldybiu"
  ? round.lists.filter(list => list.m.filter(votes => votes != null).length >= ENOUGH)
  : round.lists);

//: The first of `keys` that has a map, or else the default.
function chosenList(votes, id, turn, ...keys) {
  const { rounds } = votes.elections[id];
  const lists = pickable(roundOf(votes, id, turn));
  const winner = keyOf(rounds.at(-1).lists[0]);
  return keys.map(key => lists.find(list => keyOf(list) === key)).find(Boolean)
    || (rounds.length > 1 && lists.find(list => keyOf(list) === winner)) || lists[0];
}

const COUNTED = {
  seimo: "Balsai už sąrašus daugiamandatėje apygardoje. Procentai – nuo galiojančių balsų.",
  savivaldybiu: "Balsai už tarybų sąrašus, ne už merus. Procentai – nuo galiojančių balsų.",
};

function toggleButton(text, act) {
  const button = element("button", "", text);
  button.type = "button";
  button.addEventListener("click", act);
  return button;
}

const press = (button, on) => {
  button.setAttribute("aria-pressed", String(on));
  button.classList.toggle("on", on);
};

//: Too thin for a gap around it, and it touches only the tip of Klaipėda.
const ALONE = "neringos-savivaldybe";

//: One path per colour is enough for a map nobody points at.
function smallMap(map, results, round) {
  const svg = svgNode("svg", { viewBox: map.viewBox.join(" "), "aria-hidden": "true" });
  const shapes = new Map();
  results.forEach((result, at) => {
    const { s } = map.municipalities[at];
    const colour = colourOf(result, "result", round) + (s === ALONE ? " map-alone" : "");
    shapes.set(colour, `${shapes.get(colour) || ""}${map.municipalities[at].d}`);
  });
  for (const [colour, d] of shapes) svg.append(svgNode("path", { class: colour, d }));
  return svg;
}

//: The section „Rezultatai žemėlapyje“, made once for the view: a filter
//: redraws everything around it and puts the same node back.
//:
//: `page` is what the caller has: `election(id)`, `data` (`get()`, giving { map,
//: votes }), `partyLabel(id)`, `person(name, id)`, `pick(choices)`, which
//: writes the address and shows the parts again, `makeScrollWrap`, and
//: `failed(err, again)`, which makes the message of a failed load.
function electionMapSection(page) {
  const node = element("section", "sec election-map");
  node.id = "electionMap";
  const counted = element("p", "aggnote"), ignored = element("p", "aggnote");
  const content = element("div", "map-content");
  node.append(element("h2", "", "Rezultatai žemėlapyje"), counted, ignored, content);

  let asked = null, data = null, view = null;
  // On a page that opens at a council's list of #231 the municipality is that
  // part's.
  let panelOpen = null;
  // This section's own wait: the files may be on their way for one the reader
  // has left since.
  let waiting = false;

  function show(id, choices, filtered) {
    // Another election starts with the whole country.
    if (asked && asked.id !== id) panelOpen = false;
    asked = { id, choices };
    node.hidden = !hasMap(page.election(id)) || !!(data && !data.votes.elections[id]);
    if (node.hidden) return;
    ignored.hidden = !filtered;
    if (panelOpen === null) panelOpen = !!choices.savivaldybe && !(choices.sarasas && page.election(id).kind === "savivaldybiu");
    // On a council election the sidebar's municipality is the open panel's too.
    ignored.textContent = panelOpen && page.election(id).kind === "savivaldybiu"
      ? "Iš šoninių filtrų šiai daliai taikoma tik savivaldybė."
      : "Šoniniai filtrai šiai daliai netaikomi.";
    if (data) draw();
    else if (!waiting) load();
  }

  function load() {
    waiting = true;
    content.classList.add("waiting");
    content.replaceChildren(element("div", "loading", "kraunama…"));
    page.data.get().then(
      (loaded) => { waiting = false; data = loaded; if (node.isConnected && !node.hidden) show(asked.id, asked.choices, !ignored.hidden); page.arrived(); },
      (err) => {
        waiting = false;
        if (!node.isConnected) return;
        content.classList.remove("waiting");
        content.replaceChildren(page.failed(err, load));
      });
  }

  const label = (list) => (list.p ? page.partyLabel(list.p) : (page.person(list.c, asked.id) || { n: list.c }).n);
  const named = (list) => {
    const person = list.c && page.person(list.c, asked.id);
    if (!person) return document.createTextNode(label(list));
    const link = element("a", "", person.n);
    link.href = personPath(person);
    return link;
  };

  function draw() {
    const { id, choices } = asked;
    const election = data.votes.elections[id];
    counted.textContent = COUNTED[election.kind] || "Procentai – nuo galiojančių balsų.";
    const turn = choices.turas === "2" && election.rounds.length > 1 ? 1 : 0;
    if (!view || view.id !== id || view.turn !== turn) {
      const focused = view && content.contains(document.activeElement) && document.activeElement.dataset.turn;
      view = build(id, turn);
      content.classList.remove("waiting");
      content.replaceChildren(...view.parts);
      if (focused) content.querySelector(`[data-turn="${focused}"]`)?.focus();
    }
    view.update(choices);
  }

  function build(id, turn) {
    const { map } = data;
    const election = data.votes.elections[id];
    const round = roundOf(data.votes, id, turn);
    // The municipalities, and the votes abroad where there are any.
    const places = round.abroad ? [...map.municipalities, { n: "Užsienyje", s: "uzsienyje", d: DISC }] : map.municipalities;
    const ABROAD = map.municipalities.length;
    const names = places.map(place => place.n);
    const slugs = new Map(places.map(({ s }, at) => [s, at]));
    const byName = map.municipalities.map((_, at) => at).sort((a, b) => names[a].localeCompare(names[b], "lt"));
    const council = election.kind === "savivaldybiu";
    const thisYear = id.slice(0, 4), lastYear = (election.previous || "").slice(0, 4);
    const lists = pickable(round);
    let list = null, mode = "result", results = [], selected = null, pointed = null;

    // The rounds of a presidential election.
    const rounds = element("div", "votes-choice map-rounds");
    rounds.setAttribute("role", "group");
    rounds.setAttribute("aria-label", "Turas");
    if (election.rounds.length > 1) ["I turas", "II turas"].forEach((text, i) => {
      const button = toggleButton(text, () => page.pick({ turas: i ? "2" : undefined }));
      button.dataset.turn = String(i + 1);
      press(button, i === turn);
      rounds.append(button);
    });
    rounds.hidden = !rounds.childElementCount;

    // The small maps, which pick the list.
    const row = element("div", "map-picks");
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", election.kind === "prezidento" ? "Kandidatas" : "Sąrašas");
    const buttons = lists.map((option) => {
      const button = toggleButton("", () => page.pick({ zemelapis: keyOf(option), sarasas: undefined }));
      const text = label(option);
      button.title = text;
      button.append(smallMap(map, resultsOf(round, option), round), element("span", "map-pick-name", text), element("span", "map-pick-share", share(resultOf(round, option).share)));
      return button;
    });
    const more = toggleButton("", () => { reveal(); buttons[SHOWN].focus(); });
    more.className = "map-more";
    more.append(element("strong", "", `+${buttons.length - SHOWN}`), element("span", "", "Rodyti visus"));
    row.append(...buttons, more);
    const reveal = () => { for (const button of buttons) button.hidden = false; more.hidden = true; };
    buttons.forEach((button, i) => { button.hidden = i >= SHOWN; });
    more.hidden = buttons.length <= SHOWN;
    // Where the reader left the row: a redrawn page puts it back at the start.
    let left = 0, inView = null;
    row.addEventListener("scroll", () => { left = row.scrollLeft; });
    //: Where the row ends for the eye: the last card may stand over its end.
    function rowEnd() {
      const { right } = row.getBoundingClientRect();
      return more.hidden ? right : Math.min(right, more.getBoundingClientRect().left);
    }
    //: Show the chosen one, without moving the page as scrollIntoView would.
    function showPicked() {
      if (!row.clientWidth) return;
      row.scrollLeft = left;
      if (inView === list) return;
      inView = list;
      const button = buttons[lists.indexOf(list)].getBoundingClientRect(), box = row.getBoundingClientRect();
      if (button.left < box.left || button.right > rowEnd()) row.scrollLeft += button.left - box.left - (box.width - button.width) / 2;
      left = row.scrollLeft;
    }
    // A card reached with Tab may lie under the last one or half out of the
    // row, and the browser takes that for in view. Not for the pointer: the
    // card would move from under it.
    row.addEventListener("focusin", ({ target }) => {
      if (target === more || !target.matches(":focus-visible")) return;
      const button = target.getBoundingClientRect(), { left: start } = row.getBoundingClientRect(), end = rowEnd();
      if (button.right + 8 > end) row.scrollLeft += button.right + 8 - end;
      else if (button.left - 3 < start) row.scrollLeft += button.left - 3 - start;
    });
    const fewer = council && element("p", "aggnote", `Čia tik sąrašai, dalyvavę bent ${ENOUGH} savivaldybių. Kiti – pasirinkus savivaldybę.`);

    const modes = element("div", "votes-choice map-modes");
    modes.setAttribute("role", "group");
    modes.setAttribute("aria-label", "Ką rodo žemėlapis");
    const resultButton = toggleButton("Rezultatas", () => page.pick({ rodyti: undefined }));
    const changeButton = toggleButton("Pokytis", () => page.pick({ rodyti: "pokytis" }));
    const reason = element("span", "map-reason");
    reason.id = "mapReason";
    modes.append(resultButton, changeButton, reason);
    modes.hidden = !round.previous;

    const sentence = element("p", "map-text");

    // The map, for the eye and the pointer; the select and the table say the
    // same to everybody else.
    const drawing = svgNode("svg", { class: "map-drawing", viewBox: map.viewBox.join(" "), role: "img" });
    const hatch = svgNode("pattern", { id: "mapHatch", width: 14, height: 14, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" });
    hatch.append(svgNode("rect", { width: 14, height: 14 }), svgNode("line", { x1: 0, y1: 0, x2: 0, y2: 14 }));
    const defs = svgNode("defs", {});
    defs.append(hatch);
    const shapes = places.map(({ d }, at) => svgNode("path", { d, "data-at": at }));
    // Over all the shapes: a neighbour drawn later would cover half of a line.
    const outline = svgNode("path", { class: "map-chosen" }), hint = svgNode("path", { class: "map-pointed" });
    const trace = (path, at) => (at == null ? path.removeAttribute("d") : path.setAttribute("d", places[at].d));
    const continents = svgNode("path", { d: round.abroad ? CONTINENTS : "" });
    drawing.append(defs, ...shapes, continents, hint, outline);
    const stage = element("div", "map-stage");
    stage.append(drawing);
    if (round.abroad) {
      const caption = element("span", "map-caption", names[ABROAD]);
      caption.dataset.at = ABROAD;
      caption.setAttribute("aria-hidden", "true");
      stage.append(caption);
    }
    const atEvent = (event) => { const at = event.target.dataset && event.target.dataset.at; return at == null ? null : Number(at); };
    const point = (event) => { const at = atEvent(event); if (at !== pointed) { pointed = at; say(); } };
    stage.addEventListener("pointermove", point);
    stage.addEventListener("pointerleave", () => { pointed = null; say(); });
    stage.addEventListener("click", (event) => { const at = atEvent(event); if (at != null) choose(places[at].s); });

    const line = element("p", "map-line");
    const legend = element("div", "map-legend");
    const source = element("p", "aggnote", "Šaltinis: VRK. Ribos – 2023\u00a0m.");

    const pick = element("label", "list-order-pick map-municipality");
    const select = element("select");
    select.append(new Option("Visa Lietuva", ""), ...byName.map(at => new Option(names[at], places[at].s)));
    // Since 2020 they have a constituency of their own at a Seimas election.
    if (round.abroad) select.append(new Option(election.kind === "seimo" && thisYear >= "2020" ? `${names[ABROAD]} (Pasaulio lietuvių)` : names[ABROAD], places[ABROAD].s));
    select.addEventListener("change", () => choose(select.value));
    pick.append(element("span", "", "Savivaldybė"), select);
    const panel = element("div", "map-panel");

    function choose(slug) {
      panelOpen = !!slug;
      page.pick({ savivaldybe: slug || undefined });
    }

    function valueText(result) {
      if (!result) return "sąrašo nebuvo";
      return mode === "result"
        ? `${share(result.share)} (${ballots(result.votes)})`
        : `${points(result.change)} ${POINTS} (${lastYear}\u00a0m. ${share(result.before)}, ${thisYear}\u00a0m. ${share(result.share)})`;
    }

    function say() {
      trace(hint, pointed);
      const at = pointed ?? selected;
      line.textContent = at == null ? "Pasirinkite savivaldybę žemėlapyje arba sąraše." : `${names[at]}: ${valueText(results[at])}`;
    }

    function drawLegend() {
      const entries = legendOf(mode, round), limits = limitsOf(mode, round);
      const swatch = (colour, width) => {
        const svg = svgNode("svg", { width, height: 14, "aria-hidden": "true" });
        svg.append(svgNode("rect", { class: colour, width: "100%", height: "100%" }));
        return svg;
      };
      const scale = element("div", "map-scale");
      for (const [colour, text] of entries) {
        const step = element("span");
        step.title = mode === "change" ? `${text} ${POINTS}` : text;
        step.append(swatch(colour, "100%"), element("span", "sr", `${step.title}; `));
        scale.append(step);
      }
      const under = element("div", "map-limits");
      under.setAttribute("aria-hidden", "true");
      limits.forEach((limit, i) => {
        const mark = element("span", "", mode === "result" ? `${limit} %` : limit);
        mark.style.left = `${percent(i + 1, entries.length)}%`;
        under.append(mark);
      });
      legend.replaceChildren(scale, under);
      if (mode === "change") {
        const ends = element("div", "map-ends");
        ends.append(element("span", "", "← sumažėjo"), element("span", "", POINTS), element("span", "", "padidėjo →"));
        legend.append(ends);
      }
      // On a council election always: most lists stood in some places only.
      if (council) {
        const absent = element("div", "map-absent");
        absent.append(swatch("none", 30), "sąrašo nebuvo");
        legend.append(absent);
      }
    }

    //: The lists in the chosen municipality, or in the whole country without
    //: one: the select and the map then stay where they are when one is picked.
    function drawPanel() {
      const country = selected == null;
      panel.classList.toggle("map-country", country);
      const [electors, voters] = countsAt(round, selected);
      const table = element("table", "cmp map-panel-table");
      const heads = table.createTHead().insertRow(), body = table.createTBody();
      const compared = !!round.previous;
      const columns = [election.kind === "prezidento" ? "Kandidatas" : "Sąrašas", country ? "Lietuvoje" : selected === ABROAD ? names[ABROAD] : "Savival\u00addybėje"];
      // The figure has the votes abroad in it, so beside them it is the total.
      if (!council && !country) columns.push(selected === ABROAD ? "Iš viso" : "Lietuvoje");
      if (compared) columns.push(`Pokytis nuo ${lastYear}\u00a0m.`);
      for (const text of columns) heads.append(element("th", "", text));
      // A council election has a hundred lists, most of them in one place.
      const here = (country ? lists : round.lists).map(option => [option, resultOf(round, option, selected)]).filter(([, result]) => result);
      here.sort((a, b) => b[1].votes - a[1].votes);
      for (const [option, result] of here) {
        const cells = body.insertRow();
        if (option === list) cells.className = "current";
        const name = element("th");
        name.scope = "row";
        name.append(named(option));
        cells.append(name);
        cells.insertCell().textContent = share(result.share);
        if (!council && !country) cells.insertCell().textContent = share(resultOf(round, option).share);
        if (!compared) continue;
        const change = cells.insertCell();
        if (result.change == null) {
          change.append(element("small", "", NOT_COMPARED_SHORT[option.was.why]));
        } else {
          change.append(`${points(result.change)} ${POINTS}`, element("br"), element("small", "", signed(result.votesChange, ballots(Math.abs(result.votesChange)))));
        }
      }
      panel.replaceChildren(
        element("h3", "sr", select.selectedOptions[0].text),
        element("p", "aggnote", `Aktyvumas: ${share(percent(voters, electors))} (balsavo ${fmtInt(voters)} iš ${fmtInt(electors)}).${country && round.abroad ? " Įskaitant balsus iš užsienio." : ""}`),
        page.makeScrollWrap(table));
    }

    const whole = element("details", "campaign-list map-whole whole-table");
    const wholeBody = element("div");
    whole.append(element("summary", "", "Visos savivaldybės lentelėje"), wholeBody);

    function drawTable() {
      const table = element("table", "cmp map-table");
      const heads = table.createTHead().insertRow(), body = table.createTBody();
      const change = mode === "change";
      const columns = change ? ["Savivaldybė", `Pokytis, ${POINTS}`, `${lastYear}\u00a0m.`, `${thisYear}\u00a0m.`] : ["Savivaldybė", "Dalis", "Balsai"];
      for (const text of columns) heads.append(element("th", "", text));
      const key = change ? "change" : "share";
      const sorted = [...byName].sort((a, b) => (results[b]?.[key] ?? -Infinity) - (results[a]?.[key] ?? -Infinity) || 0);
      for (const at of round.abroad ? [...sorted, ABROAD] : sorted) {
        const result = results[at], cells = body.insertRow();
        const name = element("th", "", names[at]);
        name.scope = "row";
        cells.append(name);
        const values = !result ? ["sąrašo nebuvo", "–"]
          : change ? [points(result.change), share(result.before), share(result.share)] : [share(result.share), fmtInt(result.votes)];
        for (const text of values) cells.insertCell().textContent = text;
      }
      wholeBody.replaceChildren(page.makeScrollWrap(table));
    }

    function update(choices) {
      list = chosenList(data.votes, id, turn, choices.sarasas, choices.zemelapis);
      const why = list.was && list.was.why;
      mode = choices.rodyti === "pokytis" && round.previous && !why ? "change" : "result";
      results = resultsOf(round, list);
      if (round.abroad) results.push(resultOf(round, list, ABROAD));
      if (choices.savivaldybe && !slugs.has(choices.savivaldybe)) panelOpen = false;
      selected = panelOpen && slugs.has(choices.savivaldybe) ? slugs.get(choices.savivaldybe) : null;

      buttons.forEach((button, i) => press(button, lists[i] === list));
      if (lists.indexOf(list) >= SHOWN) reveal();
      showPicked();
      press(resultButton, mode === "result");
      press(changeButton, mode === "change");
      changeButton.disabled = !!why;
      reason.textContent = why ? NOT_COMPARED[why](lastYear) : "";
      if (why) changeButton.setAttribute("aria-describedby", reason.id);
      else changeButton.removeAttribute("aria-describedby");

      sentence.replaceChildren(named(list), (mode === "result" ? resultText : changeText)(round, list, names));
      const { p: before } = list.was || {};
      if (mode === "change" && before && (before.length > 1 || before[0] !== list.p)) {
        sentence.append(` Palyginta su ${lastYear}\u00a0m. ${before.length > 1 ? "sąrašais, kartu sudėjus" : "sąrašu"}: ${before.map(page.partyLabel).join(", ")}.`);
      }

      const classes = results.map(result => colourOf(result, mode, round));
      shapes.forEach((shape, at) => { shape.setAttribute("class", classes[at]); shape.classList.toggle("map-alone", places[at].s === ALONE); shape.classList.toggle("map-sea", at === ABROAD); });
      continents.setAttribute("class", `map-land ${classes[ABROAD] || ""}`);
      trace(outline, selected);
      drawing.setAttribute("aria-label", `${label(list)}: ${mode === "result" ? "dalis" : "dalies pokytis"} savivaldybėse. Visi skaičiai – lentelėje po žemėlapiu.`);
      drawLegend();
      say();

      select.value = selected == null ? "" : places[selected].s;
      drawPanel();
      drawTable();
    }

    const figure = element("div", "map-figure");
    figure.append(stage, line, legend, source);
    const side = element("div", "map-side");
    side.append(pick, panel);
    const grid = element("div", "map-grid");
    grid.append(figure, side);
    return { id, turn, parts: [rounds, row, fewer, modes, sentence, grid, whole].filter(Boolean), update };
  }

  const mapped = (id) => hasMap(page.election(id)) && !(data && !data.votes.elections[id]);
  //: Does the list have a map in that election? Undefined while not known.
  const stood = (id, key) => {
    if (!mapped(id)) return false;
    return data ? pickable(roundOf(data.votes, id, 0)).some(list => keyOf(list) === key) : undefined;
  };
  //: The party whose map these choices show, or null while that is not known.
  const listShown = (id, { sarasas, zemelapis }) => (data && mapped(id) ? chosenList(data.votes, id, 0, sarasas, zemelapis).p || null : null);
  return { node, show, stood, listShown };
}

export { hasMap, roundOf, resultOf, resultsOf, resultText, changeText, colourOf, legendOf, limitsOf, chosenList, electionMapSection };
