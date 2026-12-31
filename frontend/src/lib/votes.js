// A person's votes over the years (issue #233): which results may share a
// line, and what a line says. Nothing here draws; lib/votes-chart.js does.
//
// One line covers one kind of vote: a party's list for the Seimas, the
// European Parliament or one municipality's council, or the country for a
// president. A result is a count with its share: of the list's voters, or of
// the valid ballots. Elections in one constituency and mayors are left out.
import { electionYear, isSwitch, organisationRoots } from "./nominators.js";
import { fmtInt, plural } from "./format.js";

// Every round of a record's single-winner race, off whichever block holds it:
// the root block's vienmandatesBalsai / vienmandatesBalsai2 (2000 on), the
// presidential and 2003 pages' turai[], the 1996-1999 archive's per-candidacy
// turai. Mirrors scraper/shared/kandidatura.py's `apygardos-turai`.
function constituencyRounds(record) {
  const rounds = [];
  const push = (turas, balsai, procentai, vieta) => {
    if (typeof balsai !== "number") return;
    rounds.push({
      turas: typeof turas === "number" ? turas : 1,
      balsai,
      procentai: typeof procentai === "number" ? procentai : null,
      vieta: typeof vieta === "number" ? vieta : null,
    });
  };
  const root = record.kandidatavimas && typeof record.kandidatavimas === "object" && !Array.isArray(record.kandidatavimas)
    ? record.kandidatavimas : null;
  if (root) {
    for (const [n, key] of [[1, "vienmandatesBalsai"], [2, "vienmandatesBalsai2"]]) {
      const block = root[key];
      if (block && typeof block === "object") push(n, block.isViso, block.procentai, block.vieta);
    }
    if (!rounds.length && Array.isArray(root.turai)) {
      for (const t of root.turai) if (t && typeof t === "object") push(t.turas, t.balsai, t["procentai-nuo-galiojanciu"] ?? t.procentai, t.vieta);
    }
  }
  const archive = (record.normalized || {}).kandidatavimas;
  if (!rounds.length && Array.isArray(archive)) {
    for (const entry of archive) {
      if (!entry || !Array.isArray(entry.turai)) continue;
      for (const t of entry.turai) if (t && typeof t === "object") push(t.turas, t.balsai, null, t.vieta);
    }
  }
  return rounds.sort((a, b) => a.turas - b.turas);
}

const COUNCIL = "savivaldybiu", PRESIDENT = "prezidento";
const VOTE_LINES = {
  seimo: "Seimas",
  ep: "Europos Parlamentas",
  [COUNCIL]: "Taryba",
  [PRESIDENT]: "Prezidentas",
};
//: The list votes of 1996 were marks for and against a candidate, another
//: measure; the first president the index has is of 2002.
const FIRST_VOTE_YEAR = 2000;
//: Councils whose vote of March 2015 was declared void and held again. No
//: record says so, also not those of the people who did not stand again.
//: Širvintos repeated only the mayor's election. The day of the repeat finds
//: it in the registry, and its `parent` is the void one.
const REPEATED_COUNCILS = { "Trakų rajono": "2015-06-07", "Šilutės rajono": "2015-06-21" };

//: Why an election on a line has no figure.
const NO_VOTES = {
  absent: "nekandidatavo",
  elsewhere: "kandidatavo kitur",
  offlist: "kandidatavo ne sąraše",
  unpublished: "balsai nepaskelbti",
  failed: "įrašas neįkeltas",
};

//: A record's result on its line: { votes, share }, or { missing: why }. A
//: record of someone who stood on no list -- in a constituency, for mayor, or
//: beside the lists of 2011 -- has no list total, and every other one has it.
function recordVotes(record, kind) {
  if (record._error) return { missing: "failed" };
  if (kind === PRESIDENT) {
    // The first round always: a runoff has two candidates and other shares.
    const first = constituencyRounds(record).find(round => round.turas === 1);
    return first ? { votes: first.balsai, share: first.procentai } : { missing: "unpublished" };
  }
  const run = record.kandidatavimas || {};
  const total = [run, run.daugiamandate, run.tarybosNarys]
    .map(block => (block || {}).sarasoBalsai).find(value => typeof value === "number");
  if (typeof run.pirmumoBalsai === "number") {
    return { votes: run.pirmumoBalsai, share: total ? 100 * run.pirmumoBalsai / total : null };
  }
  return { missing: total == null ? "offlist" : "unpublished" };
}

//: The elections of a line, in time order: the general ones of its kind.
function lineElections(kind, municipality, elections) {
  const day = REPEATED_COUNCILS[municipality];
  const repeat = day && elections.find(election => election.kind === kind && election.parent && election.date === day);
  return elections.filter(election => election.kind === kind && election.id !== repeat?.parent
    && (election === repeat || (!election.parent && electionYear(election, election.id) >= FIRST_VOTE_YEAR)));
}

// Every line of one person, over all its elections: { label, kind, slots }, a
// slot being { id, year, votes, share, missing, party, moved }. `candidacies`
// are [candidacy, record] pairs.
function voteLines(candidacies, { elections, municipalities, parties }) {
  const byId = new Map(elections.map(election => [election.id, election]));
  const roots = organisationRoots(parties);
  const runs = candidacies.map(([e, record]) => {
    const { kind, parent } = byId.get(e.id) || {};
    const council = kind === COUNCIL ? (municipalities[e.sv] || "").replace(/ savivaldybė$/, "") : null;
    return { e, record, kind, term: parent || e.id, council };
  });
  const lines = new Map();
  for (const { e, record, kind, council } of runs) {
    if (!(kind in VOTE_LINES) || council === "") continue;
    const label = council ? `${VOTE_LINES[kind]}: ${council}` : VOTE_LINES[kind];
    if (!lines.has(label)) lines.set(label, { label, kind, council, own: lineElections(kind, council, elections), found: new Map() });
    const { own, found } = lines.get(label);
    if (own.some(election => election.id === e.id)) found.set(e.id, { ...recordVotes(record, kind), party: e.p || null });
  }
  return [...lines.values()].map(({ label, kind, council, own, found }) => {
    let previous = null;
    const slots = own.map((election) => {
      const { id } = election;
      const slot = { id, year: electionYear(election, id), votes: null, share: null, party: null, moved: false, ...found.get(id) };
      if (!found.has(id)) {
        // The councils of one term are one election, held again or not.
        const elsewhere = council && runs.some(run => run.kind === COUNCIL && run.council !== council
          && run.term === (election.parent || id));
        slot.missing = elsewhere ? "elsewhere" : "absent";
      }
      if (slot.votes == null) return slot;
      // A result without a party in the data cannot show that it changed.
      slot.moved = !!(previous && previous.party && slot.party && isSwitch(previous.party, slot.party, parties, roots));
      previous = slot;
      return slot;
    });
    return { label, kind, slots };
  });
}

const votePoints = (slots) => slots.filter(slot => slot.votes != null);
const unreadSlots = (slots) => slots.filter(slot => slot.missing === "failed");

//: The stretch of a line worth drawing, over one person or several: from the
//: first result to the last. A record that failed to load counts as one, and
//: so do votes that were never published, or the page would not say that a
//: result is missing there.
function voteSpan(slotLists) {
  const shown = slotLists.flatMap(slots => slots.flatMap((slot, i) => (slot.votes != null || slot.missing === "failed" || slot.missing === "unpublished" ? [i] : [])));
  return [Math.min(...shown), Math.max(...shown) + 1];
}

// One person's lines with two results or more: the one with the most first,
// then the one with the newest result.
function voteSeries(candidacies, index) {
  const newest = (line) => votePoints(line.slots).at(-1).id;
  const at = new Map(index.elections.map((election, i) => [election.id, i]));
  return voteLines(candidacies, index)
    .filter(line => votePoints(line.slots).length > 1)
    .map(line => ({ ...line, slots: line.slots.slice(...voteSpan([line.slots])) }))
    .sort((a, b) => votePoints(b.slots).length - votePoints(a.slots).length || at.get(newest(b)) - at.get(newest(a)));
}

//: How many people a comparison's chart holds: past three, no set of colours
//: stays apart for every reader.
const COMPARED = 3;

// The lines on which two people or more have a result, one is enough here:
// { label, kind, series: [{ name, slots }], withVotes, without, unread }, the first
// COMPARED people who have one in the order given, over the same elections.
// `withVotes` counts everyone who has one, `unread` names those whose record
// on the line failed to load, and `without` the rest.
// `people` are [name, candidacies].
function voteComparison(people, index) {
  const shared = new Map();
  people.forEach(([name, candidacies], person) => {
    for (const { label, kind, slots } of voteLines(candidacies, index)) {
      const found = votePoints(slots).length > 0;
      if (!found && !unreadSlots(slots).length) continue;
      if (!shared.has(label)) shared.set(label, { label, kind, series: [], failed: [] });
      const line = shared.get(label);
      if (found) line.series.push({ name, slots, person });
      else line.failed.push(person);
    }
  });
  const at = new Map(index.elections.map((election, i) => [election.id, i]));
  return [...shared.values()].filter(line => line.series.length > 1).map(({ series, failed, ...line }) => {
    const drawn = series.slice(0, COMPARED);
    const span = voteSpan(drawn.map(({ slots }) => slots));
    return {
      ...line, withVotes: series.length,
      without: people.flatMap(([name], i) => (failed.includes(i) || series.some(({ person }) => person === i) ? [] : [name])),
      unread: failed.map(i => people[i][0]),
      series: drawn.map(({ name, slots }) => ({ name, slots: slots.slice(...span) })),
    };
  }).sort((a, b) => b.series.length - a.series.length || b.series[0].slots.length - a.series[0].slots.length
    || at.get(b.series[0].slots.at(-1).id) - at.get(a.series[0].slots.at(-1).id));
}

const shareText = (share) => (share > 0 && share < 0.05 ? "<0,1\u00a0%" : `${share.toFixed(1).replace(".", ",")}\u00a0%`);
const shareName = (kind) => (kind === PRESIDENT ? "galiojančių balsų" : "sąrašo rinkėjų");

//: The closed row's words: the last result and the best one, or the last and
//: the one before it where the last is the best. With a record that failed to
//: load no result is known to be the best: the row names what is not in. Where
//: some votes were never published, it is the best of those that were.
function voteSummary({ kind, slots }, electionLabel) {
  const points = votePoints(slots);
  const last = points.at(-1);
  const most = Math.max(...points.map(point => point.votes));
  const result = (point, of = "") => `${electionLabel(point.id)}: ${fmtInt(point.votes)}`
    + (point.share == null ? "" : ` (${shareText(point.share)}${of})`);
  const lead = result(last, ` ${shareName(kind)}`);
  const unread = unreadSlots(slots);
  if (unread.length) return `${lead} · neįkelta: ${unread.map(slot => electionLabel(slot.id)).join(", ")}`;
  const known = slots.some(slot => slot.missing === "unpublished") ? " iš paskelbtų" : "";
  return last.votes === most
    ? `${lead} – geriausias${known || " rezultatas"} · ${result(points.at(-2))}`
    : `${lead} · geriausias${known} ${result(points.findLast(point => point.votes === most))}`;
}

//: The largest step between two neighbouring results, the newer of equals, in
//: one sentence; null when every result is the same or one failed to load. No
//: cause is named.
function voteChange(slots) {
  if (unreadSlots(slots).length) return null;
  const points = votePoints(slots);
  const steps = points.slice(1).map((point, i) => ({ point, by: point.votes - points[i].votes }));
  const largest = Math.max(...steps.map(step => Math.abs(step.by)));
  if (!largest) return null;
  const { point, by } = steps.findLast(step => Math.abs(step.by) === largest);
  return `${steps.length > 1 ? "Didžiausias pokytis" : "Pokytis"} – ${point.year}\u00a0m.: ${by > 0 ? "+" : "−"}${fmtInt(largest)} `
    + `${plural(largest, "balsas", "balsai", "balsų")}.`
    + (point.moved ? " Tuomet kandidatavo su kita partija." : "");
}

export { constituencyRounds, NO_VOTES, votePoints, voteSeries, voteComparison, shareText, shareName, voteSummary, voteChange };
