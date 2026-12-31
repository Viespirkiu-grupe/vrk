// Fetching the person index (issue #186). `people-version.json` names every
// other file's content hash, and the page puts that on the URL, which the
// server then marks immutable: a repeat visit downloads only that small file.
// Each view asks for the files it reads; scripts/person_index_files.py says
// what is in which.

const VERSION_URL = "/people-version.json";
const PART_FILES = {
  tables: "people-tables.json",
  list: "people-list.json",
  workplaces: "people-workplaces.json",
  figures: "people-figures.json",
  order: "people-list-order.json",
};

//: Something loaded at most once, on first use. A failure is not kept, so
//: asking again tries again.
function once(load) {
  let promise = null;
  const resource = {
    ready: false,
    get loading() { return !!promise && !resource.ready; },
    get() {
      if (!promise) {
        promise = load().then(
          (value) => { resource.ready = true; return value; },
          (err) => { promise = null; throw err; });
      }
      return promise;
    },
  };
  return resource;
}

function versionedUrl(file, hash) {
  return `/${file}?v=${encodeURIComponent(hash || "")}`;
}

async function fetchJson(url, options) {
  const res = await fetch(url, options);
  if (!res.ok) throw new Error(`${url.replace(/^\/|\?.*/g, "")}: HTTP ${res.status}`);
  return res.json();
}

//: The index of one build. `reloadFor(build)` is called when a file on the
//: server belongs to a newer build than the tables on screen, and returns
//: false when reloading the page is not an option.
function openIndex(reloadFor) {
  const version = once(() => fetchJson(VERSION_URL, { cache: "no-cache" }));

  const tables = once(async () => {
    let names = await version.get();
    for (let attempt = 0; attempt < 3; attempt++) {
      if (attempt) names = await fetchJson(VERSION_URL, { cache: "no-cache" });
      const doc = await fetchJson(versionedUrl(PART_FILES.tables, names.tables), attempt ? { cache: "reload" } : {});
      if (doc.build === names.build) return doc;
    }
    throw new Error(`${PART_FILES.tables}: build ${names.build} not found`);
  });

  //: A file aligned with the tables. A deploy between two requests can serve
  //: one of each build, which must never be merged: ask the version file
  //: again, and if it names a newer build the tables are the stale ones.
  async function part(name) {
    let names = await version.get();
    for (let attempt = 0; attempt < 3; attempt++) {
      const [doc, { build }] = await Promise.all([
        fetchJson(versionedUrl(PART_FILES[name], names[name]), attempt ? { cache: "reload" } : {}),
        tables.get(),
      ]);
      if (doc.build === build) return doc;
      names = await fetchJson(VERSION_URL, { cache: "no-cache" });
      if (names.build !== build && reloadFor(names.build)) return new Promise(() => {});
    }
    throw new Error(`${PART_FILES[name]}: does not match ${PART_FILES.tables}`);
  }

  const shards = new Map();

  //: One person whole, or null for an id nobody has. The file holds some 240
  //: people, by the first two digits of the id, and names no build: a person
  //: from a newer one is still that person.
  async function person(pid) {
    const name = pid.slice(1, 3);
    const hash = ((await version.get()).people || {})[name];
    if (!hash) return null;
    if (!shards.has(name)) shards.set(name, once(() => fetchJson(versionedUrl(`people/${name}.json`, hash))));
    const shard = await shards.get(name).get();
    const found = Object.hasOwn(shard.people, pid) ? shard.people[pid] : null;
    if (found) for (const e of found.e) if (e.ck != null) e.campaign = shard.campaigns[e.ck];
    return found;
  }

  return { tables, part, person };
}

export { once, versionedUrl, fetchJson, openIndex };
