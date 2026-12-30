// Votes over the years as a closed row that opens into a line chart, a
// sentence and a table (issue #233). The rules are in lib/votes.js. The chart
// and the table are drawn when the row is first opened.
import { chartFrame, svgNode } from "./chart.js";
import { NO_VOTES, shareName, shareText, voteChange, votePoints } from "./votes.js";
import { fmtInt } from "./format.js";

//: One line has the site's accent; several have a colour each, and a name.
const seriesColor = (i, count) => (count > 1 ? `var(--series-${i + 1})` : "var(--accent)");

const axisNumber = (n) => n.toLocaleString("lt-LT", { maximumFractionDigits: 3 });

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function resultText(slot) {
  if (slot.votes == null) return NO_VOTES[slot.missing];
  return fmtInt(slot.votes) + (slot.share == null ? "" : ` (${shareText(slot.share)})`);
}

//: The closed row's bars: one per election, a missing one an empty place.
function voteStrip(slots) {
  const height = 18, most = Math.max(...slots.map(slot => slot.votes || 0), 1);
  const svg = svgNode("svg", { class: "votes-strip", width: slots.length * 8 - 2, height, "aria-hidden": "true" });
  slots.forEach((slot, i) => {
    if (slot.votes == null) return;
    const h = Math.max(1.5, height * slot.votes / most);
    svg.append(svgNode("rect", { x: i * 8, y: (height - h).toFixed(1), width: 6, height: h.toFixed(1) }));
  });
  return svg;
}

const NAME_SIZE = 11.5, NAME_LEFT = 24, NAME_WIDTH = 120, NAME_LINE = 13;

//: A name in lines: the surname under the given names, and a part too wide for
//: NAME_WIDTH broken after a hyphen or at a space. On a phone long names would
//: otherwise leave no room for the lines they name.
function nameLines(name, widthOf) {
  const space = name.lastIndexOf(" ");
  return [name.slice(0, Math.max(space, 0)), name.slice(space + 1)].filter(Boolean).flatMap((part) => {
    const lines = [];
    for (const piece of part.match(/[^\s-]+-*\s*|\S+/g) || []) {
      const joined = lines.length ? lines.at(-1) + piece : piece;
      if (lines.length && widthOf(joined.trimEnd()) <= NAME_WIDTH) lines[lines.length - 1] = joined;
      else lines.push(piece);
    }
    return lines.map(line => line.trimEnd());
  });
}

//: How wide a text is at the line ends, in the page's own font.
function nameMeasure() {
  const context = document.createElement("canvas").getContext("2d");
  context.font = `${NAME_SIZE}px ${getComputedStyle(document.body).fontFamily}`;
  return (text) => context.measureText(text).width;
}

//: Where the names at the line ends go: beside their ends, moved apart where
//: they would overlap, inside the plot.
function spreadLabels(wanted, gap, from, to) {
  const order = wanted.map((at, i) => i).sort((a, b) => wanted[a] - wanted[b]);
  const placed = [];
  order.forEach((i, n) => { placed[i] = Math.max(wanted[i], n ? placed[order[n - 1]] + gap : from); });
  let limit = to;
  for (const i of [...order].reverse()) { placed[i] = Math.min(placed[i], limit); limit = placed[i] - gap; }
  return placed;
}

// A line per series over the same elections. It is dashed across an election
// without a result, and a point is hollow where the party is not the one of
// the point before it.
function voteChart({ label, kind, series }, measure, width) {
  const slots = series[0].slots;
  const named = series.length > 1;
  const share = measure === "share";
  const widthOf = named ? nameMeasure() : null;
  const names = named ? series.map(({ name }) => nameLines(name, widthOf)) : [];
  const frame = chartFrame({
    labels: slots.map(slot => String(slot.year)),
    max: Math.max(...series.flatMap(({ slots: own }) => own.map(slot => slot[measure] || 0))) || 1,
    width,
    tickText: (n) => (share ? `${axisNumber(n)} %` : axisNumber(n)),
    whole: !share,
    name: `${label}: ${share ? `${shareName(kind)} dalis` : "balsai"} pagal rinkimus; reikšmės pateiktos lentelėje po diagrama`,
    left: 66, bottom: 34, right: named ? NAME_LEFT + Math.ceil(Math.max(...names.flat().map(widthOf))) + 6 : 12,
  });
  const { marks, x, y } = frame;
  const ends = [];
  series.forEach(({ slots: own }, s) => {
    const color = seriesColor(s, series.length);
    const points = own.flatMap((slot, i) => (slot[measure] == null ? [] : [{ slot, i, x: x(i), y: y(slot[measure]) }]));
    if (!points.length) return;
    points.slice(1).forEach((to, n) => {
      const from = points[n];
      marks.append(svgNode("line", {
        x1: from.x, y1: from.y.toFixed(1), x2: to.x, y2: to.y.toFixed(1), stroke: color, "stroke-width": 2, "stroke-linecap": "round",
        ...(to.i - from.i > 1 ? { "stroke-dasharray": "5 6", class: "skipped" } : {}),
      }));
    });
    for (const point of points) {
      marks.append(svgNode("circle", {
        cx: point.x, cy: point.y.toFixed(1), r: 5, "stroke-width": 2,
        ...(point.slot.moved ? { class: "moved", fill: "var(--panel)", stroke: color } : { fill: color, stroke: "var(--panel)" }),
      }));
    }
    ends.push({ lines: names[s], color, ...points.at(-1) });
  });
  if (named) {
    const tallest = Math.max(...names.map(lines => lines.length));
    const at = spreadLabels(ends.map(end => end.y), NAME_LINE * tallest + 6, frame.top + 6, frame.baseline - 5 - NAME_LINE * (tallest - 1));
    ends.forEach((end, i) => {
      const left = frame.right + 12;
      marks.append(svgNode("line", { x1: end.x + 7, y1: end.y.toFixed(1), x2: left - 2, y2: at[i].toFixed(1), stroke: "var(--muted)", "stroke-width": .75 }));
      marks.append(svgNode("circle", { cx: left + 3, cy: at[i].toFixed(1), r: 4, fill: end.color }));
      const text = svgNode("text", { "font-size": NAME_SIZE, fill: "var(--ink)", class: "votes-name" });
      end.lines.forEach((part, n) =>
        text.append(svgNode("tspan", { x: frame.right + NAME_LEFT, y: (at[i] + 4 + NAME_LINE * n).toFixed(1) }, part)));
      marks.append(text);
    });
  }
  // Over everything, a column per election: nobody has to hit a point.
  slots.forEach((slot, i) => {
    const column = svgNode("rect", { x: x(i) - frame.groupW / 2, y: 0, width: frame.groupW, height: frame.baseline, fill: "transparent" });
    column.append(svgNode("title", {}, [String(slot.year), ...series.map(({ name, slots: own }) =>
      (named ? `${name}: ` : "") + resultText(own[i]) + (own[i].moved ? ", kita partija" : ""))].join("\n")));
    marks.append(column);
  });
  return frame.wrap;
}

function chartLegend(series) {
  const legend = element("div", "votes-legend");
  const add = (mark, text) => { const item = element("span"); item.append(mark, text); legend.append(item); };
  const sample = (...marks) => {
    const svg = svgNode("svg", { width: 24, height: 12, "aria-hidden": "true" });
    svg.append(...marks);
    return svg;
  };
  if (series.some(({ slots }) => slots.some(slot => slot.moved))) {
    add(sample(svgNode("circle", { cx: 12, cy: 6, r: 4.5, fill: "none", stroke: "currentColor", "stroke-width": 2 })),
      "kita partija nei ankstesniame taške");
  }
  const skipped = series.some(({ slots }) => {
    const filled = slots.flatMap((slot, i) => (slot.votes == null ? [] : [i]));
    return filled.some((at, i) => i && at - filled[i - 1] > 1);
  });
  if (skipped) {
    add(sample(svgNode("line", { x1: 0, y1: 6, x2: 24, y2: 6, stroke: "currentColor", "stroke-width": 2, "stroke-dasharray": "5 4" })),
      "tarp taškų – rinkimai be rezultato");
  }
  return legend.childElementCount ? legend : null;
}

// Newest first, as the other election tables are.
function voteTable({ kind, series }, { electionLabel, partyLabel }) {
  const table = element("table", "cmp votes-table");
  const heads = table.createTHead().insertRow(), body = table.createTBody();
  const head = (text) => heads.append(element("th", "", text));
  const slots = series[0].slots;
  const parties = series.length === 1 && slots.some(slot => slot.party);
  head("Rinkimai");
  if (series.length > 1) series.forEach(({ name }) => head(name));
  else {
    head("Balsai");
    const share = `${shareName(kind)} dalis`;
    head(share.charAt(0).toUpperCase() + share.slice(1));
    if (parties) head("Iškėlė");
  }
  for (let i = slots.length - 1; i >= 0; i--) {
    const row = body.insertRow();
    row.append(element("th", "", electionLabel(slots[i].id)));
    const cell = (text, empty = false) => {
      const td = row.insertCell();
      td.textContent = text;
      if (empty) td.className = "null";
      return td;
    };
    if (series.length > 1) {
      for (const { slots: own } of series) cell(resultText(own[i]), own[i].votes == null);
      continue;
    }
    const slot = slots[i];
    if (slot.votes == null) cell(NO_VOTES[slot.missing], true).colSpan = 2;
    else {
      cell(fmtInt(slot.votes));
      cell(slot.share == null ? "—" : shareText(slot.share), slot.share == null);
    }
    if (parties) cell(slot.party ? partyLabel(slot.party) : "—", !slot.party);
  }
  return table;
}

function choice(options, chosen, act) {
  const group = element("div", "votes-choice");
  group.setAttribute("role", "group");
  for (const [value, text] of options) {
    const button = element("button", value === chosen ? "on" : "", text);
    button.type = "button";
    button.setAttribute("aria-pressed", String(value === chosen));
    button.addEventListener("click", () => {
      for (const other of group.children) {
        other.className = other === button ? "on" : "";
        other.setAttribute("aria-pressed", String(other === button));
      }
      act(value);
    });
    group.append(button);
  }
  return group;
}

// `lines` are { label, kind, series: [{ name, slots }], note }, the first one
// shown first. `page` is what the caller has: electionLabel, partyLabel,
// makeScrollWrap and watchScrollWrap.
function drawVotes(body, lines, page) {
  let line = lines[0], measure = "votes";
  const chosen = element("div");
  const draw = () => {
    const chart = voteChart(line, measure, chosen.clientWidth);
    const single = line.series.length === 1;
    const parts = [
      single ? element("p", "votes-change", voteChange(line.series[0].slots)) : null,
      page.watchScrollWrap(chart),
      chartLegend(line.series),
      line.kind === "prezidento" ? null
        : element("p", "aggnote", "Rinkėjas gali pažymėti iki 5 sąrašo kandidatų, todėl visų kandidatų dalys kartu viršija 100\u00a0%."),
      line.note ? element("p", "aggnote votes-note", line.note) : null,
      page.makeScrollWrap(voteTable(line, page)),
    ].filter(part => part && part.textContent);
    chosen.replaceChildren(...parts);
    // Too wide for its place, it opens on the newest election.
    chart.scrollLeft = chart.scrollWidth;
  };
  const measures = element("div");
  const offerMeasures = () => {
    measures.replaceChildren(choice(
      [["votes", "Balsai"], ["share", line.kind === "prezidento" ? "Galiojančių balsų dalis" : "Sąrašo rinkėjų dalis"]],
      measure, (value) => { measure = value; draw(); }));
  };
  body.append(lines.length > 1
    ? choice(lines.map((option, i) => [i, option.label]), 0, (i) => { line = lines[i]; offerMeasures(); draw(); })
    : element("p", "votes-line", line.label));
  offerMeasures();
  body.append(measures, chosen);
  draw();
}

//: The row. Its class is its own: the page's other cards are `ecard`.
function votesRow(title, lines, page, { text = null, strip = null } = {}) {
  const row = element("details", "votes");
  const summary = element("summary");
  summary.append(element("strong", "", title));
  if (strip) summary.append(voteStrip(strip));
  if (text) summary.append(element("span", "votes-text", text));
  const body = element("div", "body");
  row.append(summary, body);
  row.addEventListener("toggle", () => { if (row.open && !body.childElementCount) drawVotes(body, lines, page); });
  return row;
}

export { votesRow };
