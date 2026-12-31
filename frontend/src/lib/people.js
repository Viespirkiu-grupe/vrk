// The index files as the page's people (issue #186). The list arrives as one
// array per field; scripts/person_index_files.py writes it and explains it.
import { personPid } from "./pid.js";

// Sent as 0/1 because the columns of them compress better.
const FLAG_COLUMNS = new Set(["w", "wt", "wm", "lt", "ds", "vg"]);
// Sent as [gaps, values]: few candidacies have them.
const SPARSE_COLUMNS = new Set(["r", "wt", "wm", "ap", "lt", "ds", "me", "vg", "v", "cv", "ck", "lk"]);

//: A person of the list. The id and the natural key are computed when asked
//: for: a visit needs them for the rows on screen, not for all 60,568.
class ListPerson {
  constructor(n, b, e) {
    this.n = n;
    this.b = b;
    this.e = e;
    this.ak = undefined;
    this.ph = undefined;
    this.key = undefined;
    this.id = undefined;
  }
  get k() { return this.key ?? (this.key = `${(this.n || "").toUpperCase()}|${this.b || ""}`); }
  get pid() { return this.id ?? (this.id = personPid(this.k)); }
}

//: A candidacy with every field present from the start, so that a file that
//: lands later fills them in without reshaping 113,073 objects.
function candidacy(id, p) {
  return {
    id, p, w: undefined, sv: undefined, r: undefined, wt: undefined, wm: undefined, ap: undefined, tb: undefined,
    wp: undefined, m: undefined, lt: undefined, ds: undefined, me: undefined, vg: undefined, ed: undefined,
    v: undefined, cv: undefined, ck: undefined, lp: undefined, pp: undefined, lk: undefined, ls: undefined,
  };
}

function fillColumn(candidacies, name, column) {
  const flag = FLAG_COLUMNS.has(name);
  const set = (e, value) => { if (value != null) e[name] = flag ? value === 1 : value; };
  if (!SPARSE_COLUMNS.has(name)) {
    column.forEach((value, i) => set(candidacies[i], value));
    return;
  }
  const [gaps, values] = column;
  let at = 0;
  values.forEach((value, i) => { at += gaps[i]; set(candidacies[at], value); });
}

//: people-list.json -> { people, candidacies }, the second being every
//: candidacy in file order, which the other files are aligned with.
function decodeList(list, tables) {
  const electionIds = tables.elections.map(e => e.id);
  const partyIds = Object.keys(tables.parties || {}).sort();
  const births = list.b.split("\n");
  const candidacies = list.ei.map((ei, i) => candidacy(electionIds[ei], list.pi[i] == null ? undefined : partyIds[list.pi[i]]));
  for (const name of ["w", "sv", "r", "wt", "wm", "ap", "tb"]) fillColumn(candidacies, name, list[name]);
  let at = 0;
  // An index of nobody still splits into one empty name.
  const names = list.len.length ? list.n.split("\n") : [];
  const people = names.map((n, i) => {
    const person = new ListPerson(n || null, births[i] || null, candidacies.slice(at, at += list.len[i]));
    if (list.ph[i]) person.ph = 1;
    return person;
  });
  for (const [i, keys] of Object.entries(list.ak)) people[i].ak = keys;
  for (const [i, key] of Object.entries(list.kn)) people[i].key = key;
  for (const [i, pid] of Object.entries(list.pid)) people[i].id = pid;
  return { people, candidacies };
}

//: The people the unfiltered list opens with, from the tables: enough to draw
//: their rows before the list is in.
function decodeFirst(first, tables) {
  const partyIds = Object.keys(tables.parties || {}).sort();
  return first.map(([pid, n, b, party, count]) => {
    const e = Array.from({ length: count }, () => candidacy(undefined, party == null ? undefined : partyIds[party]));
    const person = new ListPerson(n, b, e);
    person.id = pid;
    return person;
  });
}

function addWorkplaces(candidacies, doc) {
  fillColumn(candidacies, "wp", doc.wp);
}

function addFigures(candidacies, doc) {
  for (const name of ["lt", "ds", "me", "vg", "ed", "v", "cv", "ck"]) fillColumn(candidacies, name, doc[name]);
  candidacies.forEach((e, i) => {
    const amounts = doc.m.map(column => column[i]);
    if (amounts.some(amount => amount != null)) e.m = amounts;
  });
}

function addListOrder(candidacies, doc) {
  for (const name of ["lp", "pp", "lk", "ls"]) fillColumn(candidacies, name, doc[name]);
}

export { ListPerson, decodeList, decodeFirst, addWorkplaces, addFigures, addListOrder, fillColumn };
