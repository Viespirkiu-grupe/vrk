"""The result map of each general election since 2016: borders and votes per municipality.

Issue #234: /suvestine shows one map per party list (per candidate, for
president) and the change since the last election of the same kind. The page
draws and subtracts; everything that needs a decision is decided here. VRK
publishes one results file per election round, one row per polling station and
list. This script sums the eleven of them by municipality and writes

- frontend/src/data/municipality-votes.json: electors, voters, valid votes and
  the votes of every list, in Lithuania's 60 municipalities and abroad;
- frontend/src/data/municipality-map.json: the 60 shapes as SVG paths.

    python scripts/build_election_map.py --source DIR           # compare with the files, exit 1 on drift
    python scripts/build_election_map.py --source DIR --update  # rewrite the files

DIR holds the files as VRK publishes them (SOURCES and BORDERS give each URL
and the SHA-256 it was read at, and `file_name` the name it is expected
under). VRK can answer 200 with half a file, and the checksum is what notices.
The outputs are checked in, so a clone needs DIR only to re-derive them. The
borders need two packages the project does not install, `shapely` 2.2 or newer
and `pyshp` (read with 2.2.0 on GEOS 3.14.1, and 3.2.0; another GEOS may place
a vertex differently, which compare mode reports as drift). Nothing is written
unless every round comes to the totals in SOURCES, which are VRK's own.

How the rows add up:

- A station abroad can file a second protocol for the letters that came late.
  `PAPILDOMO_PROTOKOLO_POZYMIS` marks its rows (`P` in 2016, `T` since). In a
  list election the marked rows carry votes the first protocol lacks, so every
  row counts. In a presidential one the first protocol already has them, so
  marked rows are left out: with them Nausėda gets 637,695 votes in round one
  of 2024 instead of 632,811.
- Electors and voters stand on every row of a station and are counted once per
  `RPL_UNIKALUS_NUMERIS`, from unmarked rows: a station number alone repeats
  between constituencies. In 2016 the marked rows' voters are added, because
  that year the first protocol did not include them.
- Valid votes are the lists' votes added up, which is what VRK publishes. The
  stations' own count agrees everywhere but in 2016, where 14 of them state 73
  more.
- The municipality is `SAV`. An empty one means abroad. The constituency name
  does not say it: outside the Seimas elections of 2020 and 2024 the votes
  abroad are filed under a Vilnius one.

What a list is compared with (`was`): its own id in the previous general
election of the same kind; if that did not stand, the registry's predecessors
that did, added up. A list with nothing to subtract says why instead:
`coalition-then` (it, or an organisation it continues, stood inside a
coalition), `coalition-now` (it is a coalition that did not stand then) or
`new`. A presidential candidate is compared with the same person in the same
round, or is marked `candidate`. This is stricter than the dashboard's party
switches on purpose: there the question is whether a person moved, here
whether two totals can be subtracted.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
import unicodedata
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scraper.shared import municipalities, parties  # noqa: E402

MAP_OUTPUT = Path("frontend/src/data/municipality-map.json")
VOTES_OUTPUT = Path("frontend/src/data/municipality-votes.json")

_RESULTS = "https://www.vrk.lt/statiniai/puslapiai/rinkimai/"


def _results_url(kind: str, path: str) -> str:
    return f"{_RESULTS}{path}/rezultatai/{kind}_{path.replace('/', '_')}.csv"


#: One results file per round: where it is, the SHA-256 it was read at
#: (2026-12-31), its encoding and delimiter where they are not the usual ones,
#: and the totals it has to come to -- valid votes, and the turnout VRK
#: published, in percent.
SOURCES: dict[str, dict[str, Any]] = {
    "2016-seimo": {
        "url": "https://www.vrk.lt/fs/prd/p/2026-03/Copy%20of%202016SEIM_DG_open.csv",
        "sha256": "0e881f3781ddbe9902cb06cab8bdc6d35d8584fc68cde211079a13af8b28861b",
        "encoding": "cp1257", "delimiter": ";", "markedVotersAreExtra": True,
        "valid": 1220885, "turnout": 50.64,
    },
    "2020-seimo": {
        "url": _results_url("DG", "1104/1/1746"),
        "sha256": "13b867a3e9d9ee471d555e5188fc3f69973e40d119e406049139be3bb3dff9c1",
        "valid": 1133561, "turnout": 47.81,
    },
    "2024-seimo": {
        "url": _results_url("DG", "1544/1/2150"),
        "sha256": "f7b984a69c34de9ed1c1d8b8c44e0a1d89189b68fa259d3fe9ac4823d1bf50e0",
        "valid": 1220570, "turnout": 52.20,
    },
    "2019-ep": {
        "url": _results_url("DG", "904/2/1548"),
        "sha256": "c2dc7cbb00c0298a9570b91b56c201796cbfbad0550b1385ce80d68f6a96f0bd",
        "valid": 1259954, "turnout": 53.48,
    },
    "2024-ep": {
        "url": _results_url("DG", "1546/1/2146"),
        "sha256": "f51dfa54920943c76a744a9ebeccfddf0d546327b87cbf1552c9d2f231e35be5",
        "valid": 678319, "turnout": 28.97,
    },
    "2019-kovo-3-savivaldybiu-tarybu": {
        "url": _results_url("DG", "864/1/1506"),
        "sha256": "f270d1250fefe1c116fbd95f7c3548ccf948e635995f4d0129d98cbe0fa36394",
        "valid": 1133785, "turnout": 47.90,
    },
    "2023-kovo-5-savivaldybiu-tarybu-ir-meru": {
        "url": _results_url("DG", "1304/1/1922"),
        "sha256": "cadbf141db4a8073f7a7b390c33f1cf64dde1cd7d19ca50ca47188036cbcec43",
        "valid": 1125658, "turnout": 48.93,
    },
    "2019-prezidento/1": {
        "url": _results_url("VN", "904/1/1546"),
        "sha256": "20cc50c6724f4e8d5e6075843d30e851f779b89f741f2f339c360a1af9d46f33",
        "encoding": "utf-16",
        "valid": 1416622, "turnout": 57.37,
    },
    "2019-prezidento/2": {
        "url": _results_url("VN", "904/2/1544"),
        "sha256": "158a3d9ef023d8e237ffe8188b182939841d8cbf40b356b91f09a0c44ce06869",
        "valid": 1324889, "turnout": 53.88,
    },
    "2024-prezidento/1": {
        "url": _results_url("VN", "1504/1/2070"),
        "sha256": "7bea3b0291907c03a0a7e679844eb4c49440161ee3afb9bb401ae52ad590cda4",
        "valid": 1428390, "turnout": 59.95,
    },
    "2024-prezidento/2": {
        "url": _results_url("VN", "1504/2/2068"),
        "sha256": "09a57390ba7b731b60dba30db815c199cf5212b5ebf4bee050848cde94cd5c46",
        "valid": 1177928, "turnout": 49.74,
    },
}

#: The elections, oldest first within a kind: the rounds' SOURCES keys, the
#: general election the change is counted from (None: no change map), and how
#: many lists of the first round have something to be compared with. Councils
#: have no `previous`: parties skip many municipalities, so the totals of two
#: elections do not compare.
ELECTIONS: dict[str, dict[str, Any]] = {
    "2016-seimo": {"kind": "seimo", "previous": None, "rounds": ["2016-seimo"]},
    "2020-seimo": {"kind": "seimo", "previous": "2016-seimo", "rounds": ["2020-seimo"], "comparable": 10},
    "2024-seimo": {"kind": "seimo", "previous": "2020-seimo", "rounds": ["2024-seimo"], "comparable": 12},
    "2019-ep": {"kind": "ep", "previous": None, "rounds": ["2019-ep"]},
    "2024-ep": {"kind": "ep", "previous": "2019-ep", "rounds": ["2024-ep"], "comparable": 10},
    "2019-kovo-3-savivaldybiu-tarybu": {
        "kind": "savivaldybiu", "previous": None, "rounds": ["2019-kovo-3-savivaldybiu-tarybu"],
    },
    "2023-kovo-5-savivaldybiu-tarybu-ir-meru": {
        "kind": "savivaldybiu", "previous": None, "rounds": ["2023-kovo-5-savivaldybiu-tarybu-ir-meru"],
    },
    "2019-prezidento": {
        "kind": "prezidento", "previous": None, "rounds": ["2019-prezidento/1", "2019-prezidento/2"],
    },
    "2024-prezidento": {
        "kind": "prezidento", "previous": "2019-prezidento",
        "rounds": ["2024-prezidento/1", "2024-prezidento/2"], "comparable": 2,
    },
}

#: The 2023 municipal election's constituencies, which are the municipalities.
#: One year's borders serve every election: VRK drew the other years' layers
#: differently, so two of them would not lie on each other.
BORDERS = {
    "url": "https://vrk.lt/fs/prd/p/2026-02/202303_savivaldybiu_tarybu_ir_meru.zip",
    "sha256": "38ef3cab78e8274fa8718d5d6dc271da617ef3f9e453d1d5a02328e0e7b68e33",
}
BORDERS_LAYER, BORDERS_NAME_FIELD = "apgardos", "pavad"
BORDERS_ABROAD = "Užsienio"  # the layer's 61st record, which has no shape

#: List names no registry entry claims, and the entry's name. VRK's 2016 file
#: puts the coalition's second member in the accusative.
LIST_FORMS = {
    "Antikorupcinė N. Puteikio ir K. Krivicko koalicija (Lietuvos centro partija, Lietuvos pensininkų partiją)":
        "Antikorupcinė N. Puteikio ir K. Krivicko koalicija (Lietuvos centro partija, Lietuvos pensininkų partija)",
}

#: What `PAPILDOMO_PROTOKOLO_POZYMIS` may say of a second protocol.
MARKS = {"P", "T"}

#: The map: its width in units, the room left for an outline at the edge, the
#: simplification in metres, and the widest gap between two neighbours that is
#: the layer's drawing error rather than a place. The simplification is strong
#: on purpose: a border that follows every field reads as a blur between two
#: colours. From about 3000 the small cities lose their shape.
WIDTH, MARGIN, TOLERANCE, GAP = 1000, 4, 1600, 20


def file_name(url: str) -> str:
    return unquote(url.rsplit("/", 1)[1])


def slug(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


def municipality_names() -> list[str]:
    """The 60 of today, in the order both files use. That is code-point order,
    the same on every machine, and not the Lithuanian alphabet (Š comes after
    Z): a reader of the files sorts for display and keeps the index."""
    return sorted(entry["name"] for entry in municipalities.entries().values() if not entry.get("until"))


def read_source(source: Path, meta: dict[str, Any]) -> bytes:
    path = source / file_name(meta["url"])
    if not path.exists():
        raise SystemExit(f"{path}: missing -- download it from {meta['url']}")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != meta["sha256"]:
        raise SystemExit(
            f"{path}: SHA-256 {digest}, expected {meta['sha256']} -- the download is cut short, "
            "or VRK republished it; review the change"
        )
    return data


# --- votes -----------------------------------------------------------------


def read_rows(data: bytes, meta: dict[str, Any]) -> list[dict[str, str]]:
    text = data.decode(meta.get("encoding", "utf-8-sig"))
    return list(csv.DictReader(io.StringIO(text, newline=""), delimiter=meta.get("delimiter", "\t")))


def list_id(name: str) -> str:
    party_id = parties.match(LIST_FORMS.get(name, name))
    if not party_id:
        raise SystemExit(f"no entry of scraper/parties.json claims the list {name!r}")
    return party_id


def place(name: str) -> str | None:
    """The official name of the municipality in `SAV`, None for abroad."""
    if not name.strip():
        return None
    municipality_id = municipalities.match(name)
    if not municipality_id:
        raise SystemExit(f"no entry of scraper/municipalities.json claims {name!r}")
    return municipalities.entry(municipality_id)["name"]


def tally(rows: Iterable[dict[str, str]], kind: str, marked_voters_are_extra: bool = False) -> dict[str, Any]:
    """One round summed by the rules in the docstring:

        {"turnout": {place: [electors, voters]}, "votes": {list id or name: {place: votes}}}

    where a place is a municipality's name or None for abroad. A list has no
    entry for a place where it did not stand."""
    turnout: dict[str | None, list[int]] = defaultdict(lambda: [0, 0])
    votes: dict[str, dict[str | None, int]] = defaultdict(lambda: defaultdict(int))
    stations: dict[tuple[str, bool], tuple[Any, ...]] = {}
    seen: set[tuple[str, bool, str]] = set()
    for row in rows:
        mark, where, station = row["PAPILDOMO_PROTOKOLO_POZYMIS"], place(row["SAV"]), row["RPL_UNIKALUS_NUMERIS"]
        if mark and (mark not in MARKS or where is not None):
            raise SystemExit(f"a second protocol marked {mark!r} in {where or 'a station abroad'}: station {station}")
        electors, voters = int(row["RINKEJU_SKAICIUS"]), int(row["VISO_DALYVAVO"])

        protocol = (station, bool(mark))
        if protocol not in stations:
            stations[protocol] = (where, electors, voters)
            if not mark:
                turnout[where][0] += electors
            if not mark or marked_voters_are_extra:
                turnout[where][1] += voters
        elif stations[protocol] != (where, electors, voters):
            raise SystemExit(f"station {station} has two different turnouts")

        if kind == "prezidento":
            key = f"{row['VARDAS']} {row['PAVARDE']}"
        else:
            key = list_id(row["SARASO_PAVADINIMAS"])
        if (*protocol, key) in seen:
            raise SystemExit(f"station {station} counts {key} twice")
        seen.add((*protocol, key))
        if not (mark and kind == "prezidento"):
            votes[key][where] += int(row["BALSU_VISO"])
    return {"turnout": turnout, "votes": votes}


def check_totals(name: str, figures: dict[str, Any], expected: dict[str, Any]) -> None:
    turnout = round(100 * figures["voters"] / figures["electors"], 2)
    if figures["valid"] != expected["valid"] or turnout != expected["turnout"]:
        raise SystemExit(
            f"{name}: {figures['valid']} valid votes and a turnout of {turnout}, "
            f"VRK published {expected['valid']} and {expected['turnout']}"
        )


def standing_ancestors(party_id: str, stood: set[str]) -> list[str]:
    """The nearest organisations behind `party_id` that stood: a predecessor,
    or if it did not stand, its own predecessors."""
    found = []
    for predecessor in parties.entry(party_id).get("predecessors", []):
        found += [predecessor] if predecessor in stood else standing_ancestors(predecessor, stood)
    return found


def compared_with(party_id: str, stood: set[str]) -> dict[str, Any]:
    """What a list's votes are subtracted from, or why nothing is. `stood` is
    the lists of the previous election."""
    if party_id in stood:
        return {"p": [party_id]}
    if parties.entry(party_id)["type"] == "koalicija":
        return {"why": "coalition-now"}
    members: set[str] = set()
    for other in stood:
        entry = parties.entry(other)
        if entry["type"] == "koalicija":
            if not entry.get("nariai"):
                raise SystemExit(f"{other}: the registry does not name the coalition's members (`nariai`)")
            members.update(entry["nariai"])
    # Before the predecessors: with one of them inside a coalition, the votes
    # of the others are only a part.
    if members & {party_id, *parties.ancestors(party_id)}:
        return {"why": "coalition-then"}
    predecessors = standing_ancestors(party_id, stood)
    return {"p": sorted(predecessors)} if predecessors else {"why": "new"}


def build_round(counted: dict[str, Any], kind: str, names: list[str], before: set[str] | None) -> dict[str, Any]:
    """One round in the shape the page reads. `before` is who stood in the
    same round of the previous election, None when nothing is compared."""
    turnout, votes = counted["turnout"], counted["votes"]
    missing = set(names) - set(turnout)
    if missing:
        raise SystemExit(f"no polling station in {sorted(missing)}")

    def figures(where: str | None) -> list[int]:
        return [*turnout[where], sum(by_place.get(where, 0) for by_place in votes.values())]

    councils = kind == "savivaldybiu"
    if councils and None in turnout:
        raise SystemExit("a council election has votes abroad")
    abroad = None if councils else dict(zip(("electors", "voters", "valid"), figures(None)))
    by_municipality = [figures(name) for name in names]
    lists = []
    for key, by_place in votes.items():
        item: dict[str, Any] = {
            "c" if kind == "prezidento" else "p": key,
            "v": sum(by_place.values()),
            "a": None if councils else by_place.get(None, 0),
            "m": [by_place.get(name) for name in names],
        }
        if not councils and None in item["m"]:
            raise SystemExit(f"{key} has no row in {names[item['m'].index(None)]}")
        if before is not None:
            if kind == "prezidento":
                item["was"] = {"c": key} if key in before else {"why": "candidate"}
            else:
                item["was"] = compared_with(key, before)
        lists.append(item)
    lists.sort(key=lambda item: (-item["v"], item.get("p") or item["c"]))
    total = [sum(column) for column in zip(*by_municipality, *([abroad.values()] if abroad else []))]
    return {
        "electors": total[0], "voters": total[1], "valid": total[2],
        "abroad": abroad, "m": by_municipality, "lists": lists,
    }


def derive_votes(source: Path) -> dict[str, Any]:
    names = municipality_names()
    counted: dict[str, dict[str, Any]] = {}
    for key, meta in SOURCES.items():
        kind = ELECTIONS[key.split("/")[0]]["kind"]
        counted[key] = tally(read_rows(read_source(source, meta), meta), kind, meta.get("markedVotersAreExtra", False))

    elections = {}
    for election_id, election in ELECTIONS.items():
        previous = election["previous"]
        rounds = []
        for position, key in enumerate(election["rounds"]):
            before = set(counted[ELECTIONS[previous]["rounds"][position]]["votes"]) if previous else None
            figures = build_round(counted[key], election["kind"], names, before)
            check_totals(key, figures, SOURCES[key])
            rounds.append(figures)
        if previous:
            comparable = sum("why" not in item["was"] for item in rounds[0]["lists"])
            if comparable != election["comparable"]:
                raise SystemExit(
                    f"{election_id}: {comparable} lists have something to be compared with, expected "
                    f"{election['comparable']} -- the registry's lineage changed; review it"
                )
        elections[election_id] = {"kind": election["kind"], "previous": previous, "rounds": rounds}
    return {"elections": elections}


# --- borders ---------------------------------------------------------------


def ring_points(points: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    """A closed ring on whole units without what rounding leaves behind:
    repeated points and spikes that go out and come straight back. Both sides
    of a border lose the same ones, so neighbours still share every edge."""
    ring: list[tuple[int, int]] = []
    for point in points:
        if ring and ring[-1] == point:
            continue
        if len(ring) > 1 and ring[-2] == point:
            ring.pop()
            continue
        ring.append(point)
    while len(ring) > 1 and ring[0] == ring[-1]:
        ring.pop()
    while len(ring) > 2 and ring[1] == ring[-1]:
        ring = ring[1:-1]
    while len(ring) > 2 and ring[0] == ring[-2]:
        ring = ring[:-2]
    return ring if len(ring) > 2 else []


def path_data(rings: list[list[tuple[int, int]]]) -> str:
    """SVG path data: an absolute start per ring, relative steps after it."""
    out = []
    for ring in rings:
        x, y = ring[0]
        out.append(f"M{x} {y}")
        command = ""
        for next_x, next_y in ring[1:]:
            dx, dy = next_x - x, next_y - y
            step, numbers = ("h", [dx]) if not dy else ("v", [dy]) if not dx else ("l", [dx, dy])
            for position, number in enumerate(numbers):
                fresh = position == 0 and step != command
                out.append(f"{step if fresh else '' if number < 0 else ' '}{number}")
            command, x, y = step, next_x, next_y
        out.append("z")
    return "".join(out)


def derive_map(source: Path) -> dict[str, Any]:
    """The 60 shapes, north up. The layer is in LKS94 metres already. Its
    neighbours do not quite meet (some 300 gaps, the largest 0.003 km²), so
    the coverage is cleaned first; simplified as one coverage and rounded to
    whole units, each border then stays one line for both sides."""
    import shapefile
    import shapely
    from shapely.geometry import shape

    names = municipality_names()
    shapes = {}
    with zipfile.ZipFile(io.BytesIO(read_source(source, BORDERS))) as archive:
        parts = {ext: io.BytesIO(archive.read(f"{BORDERS_LAYER}.{ext}")) for ext in ("shp", "shx", "dbf")}
    with shapefile.Reader(**parts, encoding="utf-8") as reader:
        for item in reader.shapeRecords():
            label = item.record[BORDERS_NAME_FIELD]
            if label != BORDERS_ABROAD:
                shapes[place(label)] = shape(item.shape.__geo_interface__)
    if sorted(shapes) != names:
        raise SystemExit(f"{file_name(BORDERS['url'])}: {len(shapes)} shapes that are not the {len(names)} municipalities")

    coverage = shapely.coverage_clean([shapes[name] for name in names], gap_width=GAP)
    if not shapely.coverage_is_valid(coverage):
        raise SystemExit("the cleaned borders still overlap or leave gaps")
    coverage = shapely.orient_polygons(shapely.coverage_simplify(coverage, TOLERANCE))
    west, south, east, north = shapely.total_bounds(coverage)
    metres = (east - west) / (WIDTH - 2 * MARGIN)
    height = round((north - south) / metres) + 2 * MARGIN

    def on_map(x: float, y: float) -> tuple[int, int]:
        return round((x - west) / metres) + MARGIN, round((north - y) / metres) + MARGIN

    entries = []
    for name, geometry in zip(names, coverage):
        polygons = sorted(shapely.get_parts(geometry), key=lambda polygon: -polygon.area)
        rings = []
        for polygon in polygons:
            for ring in (polygon.exterior, *polygon.interiors):
                points = ring_points(on_map(x, y) for x, y in ring.coords)
                if points:
                    rings.append(points)
                elif ring is polygon.exterior:
                    raise SystemExit(f"{name}: a part of {polygon.area / 1e6:.2f} km² vanished in the rounding")
        centre = on_map(*shapely.get_coordinates(shapely.maximum_inscribed_circle(polygons[0], tolerance=100))[0])
        entries.append({"n": name, "s": slug(name), "d": path_data(rings), "c": list(centre)})
    return {
        "source": f"VRK, {BORDERS['url']}, simplified by scripts/build_election_map.py",
        "viewBox": [0, 0, WIDTH, height],
        "municipalities": entries,
    }


def render(document: dict[str, Any]) -> str:
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--source", type=Path, required=True, help="directory holding VRK's results files and border layer")
    parser.add_argument("--update", action="store_true", help=f"rewrite {MAP_OUTPUT} and {VOTES_OUTPUT}")
    args = parser.parse_args()
    repo_root = Path(__file__).resolve().parents[1]
    # Both are derived before either is written.
    texts = {VOTES_OUTPUT: render(derive_votes(args.source)), MAP_OUTPUT: render(derive_map(args.source))}
    drift = 0
    for output, text in texts.items():
        target = repo_root / output
        if args.update:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            print(f"wrote {output}")
        elif target.exists() and target.read_text(encoding="utf-8") == text:
            print(f"{output} matches VRK's files")
        else:
            print(f"{output} differs from what VRK's files give; re-run with --update and review the diff")
            drift = 1
    return drift


if __name__ == "__main__":
    raise SystemExit(main())
