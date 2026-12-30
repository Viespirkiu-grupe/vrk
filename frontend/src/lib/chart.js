// The frame a chart is drawn into: gridlines on round numbers, the amounts
// beside them, a label under each election. The money chart and the votes
// chart (issue #233) put their own marks on it.

const SVG = "http://www.w3.org/2000/svg";

//: An SVG element. `text` is a node's own text; names and labels go through
//: here, so none of them is read as markup.
function svgNode(name, attributes = {}, text = null) {
  const node = document.createElementNS(SVG, name);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text != null) node.textContent = text;
  return node;
}

const CHART_HEIGHT = 340;

// `labels` are the columns, `max` the largest value, `tickText` prints an
// amount of the axis and `name` is what a screen reader hears. `whole` keeps
// the gridlines on whole numbers, `slant` turns labels too long to stand side
// by side. Returns the wrapper to put on the page, `marks`, the layer under the
// baseline to draw into, and where things go: `x(i)`, `y(value)`, `baseline`.
function chartFrame({ labels, max, width, tickText, name, whole = false, slant = false,
  left = 84, right = 12, bottom = 64 }) {
  const H = CHART_HEIGHT, top = 16;
  // The chart used to be `cols.length * 132 + 100` px wide whatever it had to
  // fit in: a 20-candidacy person got 2,740 px in an 830 px wrapper, 4.9
  // screenfuls opening on 1996 (issue #149). Columns now narrow to fit the
  // pane, down to 52 px -- which holds all three bars and a rotated year --
  // and only past that does the wrapper scroll. Measured over the index:
  // 99.03 % of the 60,568 people have 8 candidacies or fewer and fit whole on
  // a 1280 px window; the 590 who do not scroll 306 px instead of 1,910.
  const colW = Math.max(52, Math.min(132, (width - left - right) / labels.length));
  const W = Math.max(Math.min(560, width), Math.round(labels.length * colW) + left + right);
  const plotW = W - left - right, plotH = H - top - bottom;
  const baseline = top + plotH;

  // 4 round-number gridlines, and the axis runs to the last of them.
  // Bars were scaled to `max` while gridlines were drawn while `t <= max`,
  // so the top label was floor(max/tick)*tick and the tallest bar stood
  // above it: 59,177 of the 60,379 charts with a value (98.0 %), median
  // ratio 0.824, worst 0.667 — a 316,000 € bar over an axis labelled to
  // 240,000 € (issue #149). Scaling to `axisMax` puts every bar under the
  // top gridline and costs nothing but a little headroom.
  const step = Math.pow(10, Math.floor(Math.log10(max / 4)));
  const tick = Math.max(whole ? 1 : 0, Math.ceil(max / 4 / step) * step);
  const ticks = Math.ceil(max / tick);
  const y = (value) => top + plotH - (value / (ticks * tick)) * plotH;
  const groupW = plotW / labels.length;
  const x = (i) => left + groupW * (i + 0.5);

  // The svg keeps its natural width and the card scrolls instead: squeezed
  // to the pane, an 8-election chart shrank its 11px labels to 3.3px.
  const svg = svgNode("svg", { "aria-label": name, viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img" });
  // The amounts stand over the chart rather than in it, and stay put when it
  // scrolls: on a phone it opens at its right-hand end, where six elections
  // or more used to leave the bars without a scale.
  const axis = document.createElement("div");
  axis.className = "chart-axis";
  axis.setAttribute("aria-hidden", "true");
  axis.style.cssText = `width:${left}px;height:${baseline + 8}px;margin-bottom:${-(baseline + 8)}px`;
  for (let i = 0; i <= ticks; i++) {
    const at = y(i * tick);
    svg.append(svgNode("line", { x1: left, y1: at, x2: W - right, y2: at, stroke: "var(--line)" }));
    const amount = document.createElement("span");
    amount.style.top = `${at.toFixed(1)}px`;
    amount.textContent = tickText(i * tick);
    axis.append(amount);
  }
  const marks = svgNode("g");
  svg.append(marks, svgNode("line", { x1: left, y1: baseline, x2: W - right, y2: baseline, stroke: "var(--muted)" }));
  labels.forEach((label, i) => {
    const at = { x: x(i), y: baseline + (slant ? 14 : 20), "font-size": "11.5", fill: "var(--ink)" };
    svg.append(svgNode("text", slant
      ? { ...at, "text-anchor": "end", transform: `rotate(-24 ${x(i)} ${baseline + 14})` }
      : { ...at, "text-anchor": "middle" }, label));
  });

  const chart = document.createElement("div");
  chart.className = "chart";
  chart.append(axis, svg);
  const wrap = document.createElement("div");
  wrap.className = "tablewrap chartwrap";
  wrap.append(chart);
  return { wrap, marks, x, y, top, baseline, groupW, right: W - right };
}

export { svgNode, chartFrame };
