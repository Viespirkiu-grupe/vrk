"""The person index on disk: what the page needs first, and the rest apart.

The page used to fetch one `people.json`, 30.8 MB of JSON and 7.35 MB of gzip
before it could show a single name, then a list and a details file, 1.30 and
2.75 MB of brotli (issue #186). A visit now loads what its view reads, from
`dashboard/`:

- `people-version.json`: the content hash of every other file, which the page
  puts on their URLs (`?v=`) so the server may mark them immutable (see
  scripts/serve_dashboard.py), and the build id they carry, so a page that
  caught files from two builds can tell.
- `people-tables.json`: every top-level table but `campaigns` -- elections,
  parties, facet names, coverage, stats -- and `first`, the opening rows of
  the list.
- `people-list.json`: what the rows, the facets and a name or party search
  read. One array per field rather than one object per candidacy, which is
  half the bytes to send and well under half to parse.
- `people-workplaces.json` and `people-figures.json`: the other candidacy
  fields, aligned with the list -- workplaces for the search box, and declared
  money, votes, education and `campaigns` for the statistics views and the CSV.
- `people-list-order.json`: the places on the parties' lists, for the part of
  the election summary that shows how voters changed them (issue #231).
- `people/<xx>.json`: every person whole, in 256 shards by the first two hex
  digits of the pid, each with the `campaigns` rows its people point at. A
  person page and a comparison load only these, so a shared link does not wait
  for the list.

The shards and the tables are the index: `join_index` puts it back together,
key order included, and the other files are projections of it, which
tests/test_person_index_files.py holds on the real index. Python consumers
read it through `load_index()`.

Two things the list leaves out are computed by the page. The natural key `k` is
`NAME|birth` from `n` and `b`; `kn` carries it whole on the people where that
would be wrong (a merged person keyed by an older spelling, or by a `~year` /
`?` birth the shown date has since replaced). The pid is a hash of `k`
(`person_pid`, frontend/src/lib/pid.js): random digits do not compress, and
the 60,568 of them were 0.4 MB of a 1.3 MB list.

Beside each file the writer drops `.br` (Python's `brotli` module, else the
`brotli` command, quality 11) and `.gz` (gzip -9) copies with the original's
mtime, which the server sends as they are to a client that accepts them.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

INDEX_DIR = Path("dashboard")
VERSION_NAME = "people-version.json"
TABLES_NAME = "people-tables.json"
LIST_NAME = "people-list.json"
#: The hashed files the page asks for by name: version key -> file name.
PARTS = {
    "tables": TABLES_NAME,
    "list": LIST_NAME,
    "workplaces": "people-workplaces.json",
    "figures": "people-figures.json",
    "order": "people-list-order.json",
}
SHARD_DIR = "people"
SHARD_NAME = re.compile(r"[0-9a-f]{2}\.json")

#: The candidacy keys in the order build_person_index.py writes them, and the
#: file that carries each. `id` and `p` travel as `ei` and `pi`, indexes into
#: `elections` and the sorted keys of `parties`; `c`, the record's file name, is in the shards
#: only, because only a person page and a comparison open records.
CANDIDACY_KEYS = (
    "id", "c", "w", "m", "lt", "ds", "me", "vg", "p", "sv", "r", "wt", "wm", "wp", "ed", "v", "cv", "ap", "ck", "tb",
    "lp", "pp", "lk", "ls",
)
LIST_COLUMNS = ("w", "sv", "r", "wt", "wm", "ap", "tb")
WORKPLACE_COLUMNS = ("wp",)
FIGURE_COLUMNS = ("m", "lt", "ds", "me", "vg", "ed", "v", "cv", "ck")
ORDER_COLUMNS = ("lp", "pp", "lk", "ls")
#: Columns few candidacies fill, written as `[gaps, values]`: how far each
#: filled candidacy is from the one before it, and its value.
SPARSE_COLUMNS = frozenset({"r", "wt", "wm", "ap", "lt", "ds", "me", "vg", "v", "cv", "ck", "lk"})
#: The person keys in build order; `ph` is appended by the portrait pass.
PERSON_KEYS = ("k", "pid", "ak", "n", "b", "e", "ph")
#: A candidacy's declared amounts, `m`: always this many.
MONEY_FIELDS = 4
#: How many rows the page draws at once (RENDER_LIMIT in dashboard.js). The
#: tables carry what those rows show for the first people of the list, so it
#: opens before the list itself is in.
FIRST_ROWS = 300
#: When the index was built. Left out of the build id, so rebuilding an
#: unchanged corpus leaves every file but the tables as it was. `parserCommit`
#: is no longer written, but stays here for an index from before 2026-12-28:
#: its build id leaves the commit out, and `load_index` checks that id.
VOLATILE_STATS = ("generatedAt", "parserCommit")

assert {"id", "c", "p", *LIST_COLUMNS, *WORKPLACE_COLUMNS, *FIGURE_COLUMNS, *ORDER_COLUMNS} == set(CANDIDACY_KEYS)
assert len(LIST_COLUMNS + WORKPLACE_COLUMNS + FIGURE_COLUMNS + ORDER_COLUMNS) + 3 == len(CANDIDACY_KEYS)


def compact(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def person_pid(key: str) -> str:
    """The persistent person id: `p` + 12 hex digits over the natural key.

    Deterministic — a rebuild, a new election, or a fresh checkout all yield
    the same id for the same person — and short enough for a URL. 48 bits over
    ~61k persons puts an accidental collision around 1e-6; the builder still
    checks rather than trusts. frontend/src/lib/pid.js computes the same.
    """
    return "p" + hashlib.blake2s(key.encode("utf-8"), digest_size=6).hexdigest()


def person_order(person: dict) -> tuple:
    """The index's order: the most candidacies first, then by name.

    The natural key settles namesakes, so the order is a property of the
    people alone and `join_index` can restore it from the shards.
    """
    return (-len(person["e"]), person["n"] or "", person["k"])


def shard_of(pid: str) -> str:
    return pid[1:3]


def default_key(person: dict) -> str:
    """The natural key the page derives from the list (`NAME|birth`)."""
    return f"{(person.get('n') or '').upper()}|{person.get('b') or ''}"


def build_id(index: dict) -> str:
    """What the hashed files carry: a hash of the whole index but its vintage.

    Blind to key order and to a missing `campaigns`, which `join_index`
    supplies, so the joined index has the id of the one that was split.
    """
    stats = {k: v for k, v in (index.get("stats") or {}).items() if k not in VOLATILE_STATS}
    content = {"campaigns": [], **index, "stats": stats}
    body = json.dumps(content, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.blake2s(body.encode("utf-8"), digest_size=6).hexdigest()


def content_hash(body: bytes) -> str:
    """The `?v=` of a file: the server computes the same over what it serves."""
    return hashlib.blake2s(body, digest_size=8).hexdigest()


def _lines(values: list[str | None]) -> str:
    """Strings as one newline-joined string: one to parse instead of 60,568."""
    if any("\n" in v for v in values if v):
        raise ValueError("a name or birth date holds a newline")
    return "\n".join(v or "" for v in values)


def _column(name: str, candidacies: list[dict]) -> list:
    values = [e.get(name) for e in candidacies]
    if all(v is None or isinstance(v, bool) for v in values):
        values = [None if v is None else int(v) for v in values]
    if name not in SPARSE_COLUMNS:
        return values
    gaps, filled, last = [], [], 0
    for i, value in enumerate(values):
        if value is not None:
            gaps.append(i - last)
            filled.append(value)
            last = i
    return [gaps, filled]


def _check_keys(people: list[dict]) -> None:
    # A key no file carries would vanish from the page without a word.
    unknown = set()
    for person in people:
        unknown |= set(person) - set(PERSON_KEYS)
        for e in person["e"]:
            unknown |= set(e) - set(CANDIDACY_KEYS)
    if unknown:
        raise ValueError(f"split_index: unknown index keys {sorted(unknown)}")


def split_index(index: dict) -> tuple[dict[str, dict], dict[str, dict]]:
    """The index as (documents by PARTS key, shards by name)."""
    people = index["people"]
    _check_keys(people)
    build = build_id(index)
    party_ids = sorted(index["parties"])
    election_index = {e["id"]: i for i, e in enumerate(index["elections"])}
    party_index = {pid: i for i, pid in enumerate(party_ids)}
    candidacies = [e for person in people for e in person["e"]]

    tables = {"build": build}
    tables.update((key, value) for key, value in index.items() if key not in ("people", "campaigns"))
    # [pid, name, birth, latest nominator, candidacies] of each opening row.
    tables["first"] = [
        [p["pid"], p["n"], p["b"], next((party_index[e["p"]] for e in reversed(p["e"]) if "p" in e), None), len(p["e"])]
        for p in people[:FIRST_ROWS]
    ]

    def exceptions(value_of) -> dict[str, Any]:  # noqa: ANN001 - person -> value or None
        found = ((str(i), value_of(person)) for i, person in enumerate(people))
        return {i: value for i, value in found if value is not None}

    listing = {
        "build": build,
        "n": _lines([p["n"] for p in people]),
        "b": _lines([p["b"] for p in people]),
        "ph": [p.get("ph", 0) for p in people],
        "ak": exceptions(lambda p: p.get("ak")),
        "kn": exceptions(lambda p: p["k"] if p["k"] != default_key(p) else None),
        # Nobody in the built index: a pid is always the hash of its key.
        "pid": exceptions(lambda p: p["pid"] if p["pid"] != person_pid(p["k"]) else None),
        # Candidacies per person; the columns below run over all of them.
        "len": [len(p["e"]) for p in people],
        "ei": [election_index[e["id"]] for e in candidacies],
        "pi": [party_index[e["p"]] if "p" in e else None for e in candidacies],
        **{name: _column(name, candidacies) for name in LIST_COLUMNS},
    }
    workplaces = {"build": build, **{name: _column(name, candidacies) for name in WORKPLACE_COLUMNS}}
    money = [e.get("m") or [None] * MONEY_FIELDS for e in candidacies]
    if any(len(m) != MONEY_FIELDS for m in money):
        raise ValueError(f"split_index: `m` is not {MONEY_FIELDS} amounts everywhere")
    figures = {
        "build": build,
        "campaigns": index.get("campaigns", []),
        "m": [[m[i] for m in money] for i in range(MONEY_FIELDS)],
        **{name: _column(name, candidacies) for name in FIGURE_COLUMNS if name != "m"},
    }

    order = {"build": build, **{name: _column(name, candidacies) for name in ORDER_COLUMNS}}

    by_shard: dict[str, list[dict]] = defaultdict(list)
    for person in people:
        by_shard[shard_of(person["pid"])].append(person)
    shards = {}
    for name, members in sorted(by_shard.items()):
        used = sorted({e["ck"] for person in members for e in person["e"] if "ck" in e})
        shards[name] = {
            "campaigns": {str(ck): index["campaigns"][ck] for ck in used},
            "people": {person["pid"]: person for person in members},
        }
    return {"tables": tables, "list": listing, "workplaces": workplaces, "figures": figures, "order": order}, shards


def join_index(tables: dict, campaigns: list[dict], shards: dict[str, dict]) -> dict:
    """The one index again, in the key order build_person_index.py wrote."""
    people = sorted((person for shard in shards.values() for person in shard["people"].values()), key=person_order)
    index: dict[str, Any] = {}
    for key, value in tables.items():
        if key in ("build", "first"):
            continue
        if key == "nationalities":  # campaigns sits just before them
            index["campaigns"] = campaigns
        index[key] = value
        if key == "stats":  # and the people just after these
            index["people"] = people
    index.setdefault("campaigns", campaigns)
    index.setdefault("people", people)
    return index


def _brotli(body: bytes) -> bytes | None:
    try:
        import brotli  # type: ignore[import-not-found]
    except ImportError:
        command = shutil.which("brotli")
        if not command:
            return None
        return subprocess.run([command, "-c", "-q", "11"], input=body, capture_output=True, check=True).stdout
    return brotli.compress(body, quality=11)


#: The copies written beside each file. `_brotli` is looked up at call time.
COPIES = ((".gz", lambda body: gzip.compress(body, compresslevel=9, mtime=0)), (".br", lambda body: _brotli(body)))


def _sibling(path: Path, suffix: str) -> Path:
    return path.with_name(path.name + suffix)


def _is_current(path: Path, body: bytes) -> bool:
    """Does `path` already hold these bytes, with copies no older than it?

    An unchanged file keeps its mtime, which is what the server's
    Last-Modified answers with, so a rebuild with nothing new costs a visitor
    nothing.
    """
    if not path.is_file() or path.read_bytes() != body:
        return False
    mtime = path.stat().st_mtime_ns
    return all(_sibling(path, s).is_file() and _sibling(path, s).stat().st_mtime_ns >= mtime for s, _ in COPIES)


def _stage(path: Path, body: bytes, copies: dict[str, bytes | None]) -> list[tuple[Path, Path | None]]:
    """Write the file and its copies under temporary names, all one mtime.

    The file is renamed before its copies. The server answers with a copy but
    checks the address against the file, so a new copy beside the old file went
    out as the old version, to be kept for a year. The other way round it skips
    the old copies: they are older than the file.
    """
    moves: list[tuple[Path, Path | None]] = []
    unchanged = path.is_file() and path.read_bytes() == body
    times = None
    if unchanged:
        stat = path.stat()
        times = (stat.st_atime_ns, stat.st_mtime_ns)
    for suffix, content in [("", body), *copies.items()]:
        target = _sibling(path, suffix) if suffix else path
        if content is None:
            # A copy that could not be made is removed: the server would skip
            # an older one, and there is no reason to keep it.
            moves.append((target, None))
            continue
        if not suffix and unchanged:
            continue
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_bytes(content)
        if times is None:
            stat = tmp.stat()
            times = (stat.st_atime_ns, stat.st_mtime_ns)
        os.utime(tmp, ns=times)
        moves.append((target, tmp))
    return moves


def write_index(index: dict, out_dir: Path = INDEX_DIR) -> dict[str, Any]:
    """Write every file, its compressed copies and, last, the version file.

    Compressing takes most of a minute, so everything is staged under
    temporary names first and then renamed in one go: a page loading
    meanwhile meets two builds for milliseconds, not for that minute. Until
    the version file lands a page keeps asking for the previous hashes, which
    the server answers `no-cache` rather than immutable. Returns the version
    document with the sizes beside it.
    """
    documents, shards = split_index(index)
    bodies = {out_dir / PARTS[part]: compact(doc) for part, doc in documents.items()}
    shard_bodies = {out_dir / SHARD_DIR / f"{name}.json": compact(doc) for name, doc in shards.items()}
    (out_dir / SHARD_DIR).mkdir(parents=True, exist_ok=True)

    version: dict[str, Any] = {"build": documents["list"]["build"]}
    version.update((part, content_hash(bodies[out_dir / name])) for part, name in PARTS.items())
    # Eight digits: 256 of them travel with every visit.
    version["people"] = {path.stem: content_hash(body)[:8] for path, body in shard_bodies.items()}

    everything = {**bodies, **shard_bodies, out_dir / VERSION_NAME: compact(version)}
    stale = {path: body for path, body in everything.items() if not _is_current(path, body)}

    # Both compressors release the GIL, so threads are enough.
    def copies_of(body: bytes) -> dict[str, bytes | None]:
        return {suffix: make(body) for suffix, make in COPIES}

    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        made = dict(zip(stale, pool.map(copies_of, stale.values())))
    moves = [move for path, body in stale.items() for move in _stage(path, body, made[path])]
    for target, tmp in moves:
        if tmp is None:
            target.unlink(missing_ok=True)
        else:
            os.replace(tmp, target)
    # A shard nobody is in any more.
    for path in (out_dir / SHARD_DIR).iterdir():
        name = path.name.removesuffix(".gz").removesuffix(".br")
        if SHARD_NAME.fullmatch(name) and out_dir / SHARD_DIR / name not in shard_bodies:
            path.unlink()

    def sizes(paths) -> dict[str, int]:  # noqa: ANN001 - an iterable of Path
        paths = list(paths)
        out = {"raw": sum(p.stat().st_size for p in paths)}
        for suffix, _ in COPIES:
            siblings = [_sibling(p, suffix) for p in paths]
            if all(s.is_file() for s in siblings):
                out[suffix[1:]] = sum(s.stat().st_size for s in siblings)
        return out

    per_file = {part: sizes([out_dir / name]) for part, name in PARTS.items()}
    return {**version, "sizes": {**per_file, "people": sizes(shard_bodies)}}


def index_exists(index_dir: Path = INDEX_DIR) -> bool:
    return (index_dir / TABLES_NAME).is_file() and (index_dir / SHARD_DIR).is_dir()


def load_index(index_dir: Path = INDEX_DIR) -> dict:
    """The whole index, joined from the tables and the shards."""

    def read(path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))

    shards = {p.stem: read(p) for p in sorted((index_dir / SHARD_DIR).glob("*.json"))}
    index = join_index(read(index_dir / TABLES_NAME), read(index_dir / PARTS["figures"])["campaigns"], shards)
    # The version file lands last, so a build cut short is caught here.
    if build_id(index) != read(index_dir / VERSION_NAME)["build"]:
        raise ValueError(f"{index_dir}/ holds files of two builds; run scripts/build_person_index.py again")
    return index
