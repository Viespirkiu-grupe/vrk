"""The election map's two files and the rules that made them (issue #234).

`scripts/build_election_map.py` sums VRK's polling-station files by
municipality. The first half holds the checked-in output to the totals VRK
published and to the registries it is joined with; the second runs the rules
on made-up files. Neither needs VRK's files, `shapely` or `pyshp`.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import re
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from scraper.shared import municipalities, parties

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "build_election_map.py"

_spec = importlib.util.spec_from_file_location("build_election_map", SCRIPT)
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)

VOTES_TEXT = (REPO_ROOT / build.VOTES_OUTPUT).read_text(encoding="utf-8")
MAP_TEXT = (REPO_ROOT / build.MAP_OUTPUT).read_text(encoding="utf-8")
ELECTIONS = json.loads(VOTES_TEXT)["elections"]
MAP = json.loads(MAP_TEXT)
NAMES = [entry["n"] for entry in MAP["municipalities"]]

#: VRK's published valid votes and turnout per round. Written out here too, so
#: that a wrong figure in the script does not vouch for itself.
PUBLISHED = {
    ("2016-seimo", 0): (1220885, 50.64),
    ("2020-seimo", 0): (1133561, 47.81),
    ("2024-seimo", 0): (1220570, 52.20),
    ("2019-ep", 0): (1259954, 53.48),
    ("2024-ep", 0): (678319, 28.97),
    ("2019-kovo-3-savivaldybiu-tarybu", 0): (1133785, 47.90),
    ("2023-kovo-5-savivaldybiu-tarybu-ir-meru", 0): (1125658, 48.93),
    ("2019-prezidento", 0): (1416622, 57.37),
    ("2019-prezidento", 1): (1324889, 53.88),
    ("2024-prezidento", 0): (1428390, 59.95),
    ("2024-prezidento", 1): (1177928, 49.74),
}


def rounds():
    for election_id, election in ELECTIONS.items():
        for position, figures in enumerate(election["rounds"]):
            yield election_id, position, election, figures


def list_of(election_id: str, party_id: str) -> dict:
    return next(item for item in ELECTIONS[election_id]["rounds"][0]["lists"] if item["p"] == party_id)


class VotesFileTests(unittest.TestCase):
    def test_every_round_comes_to_what_vrk_published(self):
        self.assertEqual({(e, i) for e, i, _, _ in rounds()}, set(PUBLISHED))
        for election_id, position, _, figures in rounds():
            with self.subTest(election_id, round=position + 1):
                turnout = round(100 * figures["voters"] / figures["electors"], 2)
                self.assertEqual((figures["valid"], turnout), PUBLISHED[election_id, position])

    def test_the_parts_add_up_to_the_whole(self):
        for election_id, position, _, figures in rounds():
            with self.subTest(election_id, round=position + 1):
                abroad = figures["abroad"] or {"electors": 0, "voters": 0, "valid": 0}
                for column, key in enumerate(("electors", "voters", "valid")):
                    self.assertEqual(sum(row[column] for row in figures["m"]) + abroad[key], figures[key])
                for item in figures["lists"]:
                    self.assertEqual(sum(v or 0 for v in item["m"]) + (item["a"] or 0), item["v"])
                for column in range(60):
                    self.assertEqual(sum(item["m"][column] or 0 for item in figures["lists"]), figures["m"][column][2])
                self.assertEqual(sum(item["a"] or 0 for item in figures["lists"]), abroad["valid"])
                self.assertEqual(sorted((-item["v"] for item in figures["lists"])), [-item["v"] for item in figures["lists"]])

    def test_the_elections_are_registered_and_the_kinds_known(self):
        registry = json.loads((REPO_ROOT / "scraper" / "elections.json").read_text(encoding="utf-8"))
        self.assertLessEqual(set(ELECTIONS), {entry["id"] for entry in registry["elections"]})
        self.assertEqual({e["kind"] for e in ELECTIONS.values()}, {"seimo", "ep", "savivaldybiu", "prezidento"})
        self.assertEqual(
            {election_id: e["previous"] for election_id, e in ELECTIONS.items() if e["previous"]},
            {
                "2020-seimo": "2016-seimo",
                "2024-seimo": "2020-seimo",
                "2024-ep": "2019-ep",
                "2024-prezidento": "2019-prezidento",
            },
        )

    def test_every_list_is_a_registered_party_once(self):
        for election_id, position, election, figures in rounds():
            key = "c" if election["kind"] == "prezidento" else "p"
            ids = [item[key] for item in figures["lists"]]
            with self.subTest(election_id, round=position + 1):
                self.assertEqual(len(ids), len(set(ids)))
                if key == "p":
                    self.assertEqual([i for i in ids if i not in parties.entries()], [])

    def test_votes_abroad_are_their_own_and_not_in_vilnius(self):
        vilnius = NAMES.index("Vilniaus miesto savivaldybė")
        for election_id, position, election, figures in rounds():
            with self.subTest(election_id, round=position + 1):
                if election["kind"] == "savivaldybiu":
                    self.assertIsNone(figures["abroad"])
                    self.assertEqual({item["a"] for item in figures["lists"]}, {None})
                else:
                    self.assertGreater(figures["abroad"]["valid"], 10000)
        # Both elections file the embassies under the constituency "Vilniaus
        # miesto". Vilnius with them would have 45,816 electors more.
        ep = ELECTIONS["2024-ep"]["rounds"][0]
        self.assertEqual(ep["abroad"], {"electors": 45816, "voters": 27483, "valid": 26377})
        self.assertEqual(ep["m"][vilnius], VILNIUS_2024_EP)

    def test_a_marked_row_in_a_presidential_file_did_not_count(self):
        first = ELECTIONS["2024-prezidento"]["rounds"][0]["lists"][0]
        self.assertEqual((first["c"], first["v"]), ("GITANAS NAUSĖDA", 632811))

    def test_only_council_lists_are_missing_somewhere(self):
        for election_id, position, election, figures in rounds():
            gaps = sum(None in item["m"] for item in figures["lists"])
            with self.subTest(election_id, round=position + 1):
                self.assertEqual(bool(gaps), election["kind"] == "savivaldybiu")

        def widespread(election_id):
            lists = ELECTIONS[election_id]["rounds"][0]["lists"]
            return sum(sum(v is not None for v in item["m"]) >= 10 for item in lists)

        self.assertEqual(widespread("2019-kovo-3-savivaldybiu-tarybu"), 9)
        self.assertEqual(widespread("2023-kovo-5-savivaldybiu-tarybu-ir-meru"), 12)

    def test_the_change_is_what_the_registry_says_today(self):
        # A lineage edited in scraper/parties.json changes these; the file is
        # then re-derived with the script.
        comparable = {}
        for election_id, position, election, figures in rounds():
            if not election["previous"]:
                self.assertFalse(any("was" in item for item in figures["lists"]), election_id)
                continue
            before = ELECTIONS[election["previous"]]["rounds"][position]["lists"]
            stood = {item.get("p") or item["c"] for item in before}
            for item in figures["lists"]:
                with self.subTest(election_id, list=item.get("p") or item["c"]):
                    if "c" in item:
                        expected = {"c": item["c"]} if item["c"] in stood else {"why": "candidate"}
                    else:
                        expected = build.compared_with(item["p"], stood)
                        self.assertLessEqual(set(item["was"].get("p", [])), stood)
                    self.assertEqual(item["was"], expected)
            count = sum("why" not in item["was"] for item in figures["lists"])
            comparable[election_id, position] = (count, len(figures["lists"]))
        self.assertEqual(comparable, {
            ("2020-seimo", 0): (10, 17),
            ("2024-seimo", 0): (12, 15),
            ("2024-ep", 0): (10, 15),
            ("2024-prezidento", 0): (2, 8),
            ("2024-prezidento", 1): (2, 2),
        })

    def test_each_reason_not_to_compare(self):
        for election_id, party_id, was in (
            ("2020-seimo", "laisves-partija", {"why": "new"}),
            ("2020-seimo", "lietuvos-centro-partija", {"why": "coalition-then"}),
            ("2020-seimo", "kartu-solidarumo-sajunga", {"why": "coalition-then"}),
            ("2020-seimo", "laisve-ir-teisingumas", {"p": ["lietuvos-laisves-sajunga-liberalai", "tvarka-ir-teisingumas"]}),
            ("2024-seimo", "tautos-ir-teisingumo-sajunga", {"p": ["lietuvos-centro-partija"]}),
            ("2024-ep", "llra-kss", {"why": "coalition-then"}),
        ):
            with self.subTest(election_id, list=party_id):
                self.assertEqual(list_of(election_id, party_id)["was"], was)
        coalition = next(i for i in ELECTIONS["2024-seimo"]["rounds"][0]["lists"] if i["p"].startswith("koalicija-taikos"))
        self.assertEqual(coalition["was"], {"why": "coalition-now"})

    def test_the_example_the_issue_gives(self):
        now, then = (ELECTIONS[e]["rounds"][0] for e in ("2024-seimo", "2020-seimo"))
        lsdp, before = list_of("2024-seimo", "lsdp"), list_of("2020-seimo", "lsdp")
        self.assertEqual(round(100 * lsdp["v"] / now["valid"], 1), 19.7)
        self.assertEqual(lsdp["a"], 2545)
        firsts = sum(lsdp["m"][i] == max(item["m"][i] for item in now["lists"]) for i in range(60))
        self.assertEqual(firsts, 37)
        shares = {name: 100 * lsdp["m"][i] / now["m"][i][2] for i, name in enumerate(NAMES)}
        change = {name: shares[name] - 100 * before["m"][i] / then["m"][i][2] for i, name in enumerate(NAMES)}
        for values, low, high in (
            (shares, ("Šalčininkų rajono savivaldybė", 7.3), ("Pakruojo rajono savivaldybė", 43.1)),
            (change, ("Neringos savivaldybė", -8.7), ("Pakruojo rajono savivaldybė", 24.1)),
        ):
            for pick, expected in ((min, low), (max, high)):
                name = pick(values, key=values.get)
                self.assertEqual((name, round(values[name], 1)), expected)
        self.assertEqual(sum(value > 0 for value in change.values()), 59)


#: [electors, voters, valid] in Vilniaus miesto savivaldybė, 2024 EP.
VILNIUS_2024_EP = [440333, 146566, 145048]


def path_rings(data: str) -> list[list[tuple[int, int]]]:
    """The points of a path the script wrote: M, l, h, v and z."""
    rings = []
    for ring in data.split("z")[:-1]:
        points: list[tuple[int, int]] = []
        for command, numbers in re.findall(r"([Mlhv])([-\d ]+)", ring):
            values = [int(n) for n in re.findall(r"-?\d+", numbers)]
            if command == "M":
                points.append((values[0], values[1]))
                continue
            size = 2 if command == "l" else 1
            for at in range(0, len(values), size):
                x, y = points[-1]
                dx, dy = values[at:at + 2] if command == "l" else (values[at], 0) if command == "h" else (0, values[at])
                points.append((x + dx, y + dy))
        rings.append(points)
    return rings


def area(ring: list[tuple[int, int]]) -> float:
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1])) / 2


def inside(point: tuple[int, int], rings: list[list[tuple[int, int]]]) -> bool:
    x, y = point
    crossings = 0
    for ring in rings:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
            if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
                crossings += 1
    return crossings % 2 == 1


class MapFileTests(unittest.TestCase):
    def setUp(self):
        self.shapes = {entry["n"]: path_rings(entry["d"]) for entry in MAP["municipalities"]}

    def test_it_draws_the_sixty_municipalities_of_the_registry(self):
        self.assertEqual(NAMES, sorted(e["name"] for e in municipalities.entries().values() if not e.get("until")))
        self.assertEqual(len(NAMES), 60)
        self.assertEqual({len(figures["m"]) for *_, figures in rounds()}, {60})
        slugs = [entry["s"] for entry in MAP["municipalities"]]
        self.assertEqual(len(set(slugs)), 60)
        for entry in MAP["municipalities"]:
            self.assertRegex(entry["s"], r"^[a-z]+(-[a-z]+)+$")
        self.assertIn("salcininku-rajono-savivaldybe", slugs)

    def test_every_shape_is_visible_within_the_picture(self):
        _, _, width, height = MAP["viewBox"]
        self.assertEqual(width, 1000)
        for entry in MAP["municipalities"]:
            with self.subTest(entry["n"]):
                self.assertRegex(entry["d"], r"^(M\d+ \d+([lhv][-\d ]+)+z)+$")
                rings = self.shapes[entry["n"]]
                for x, y in (point for ring in rings for point in ring):
                    self.assertTrue(0 <= x <= width and 0 <= y <= height, (x, y))
                self.assertGreater(abs(sum(area(ring) for ring in rings)), 200)
                self.assertTrue(inside(tuple(entry["c"]), rings), entry["c"])

    def test_north_is_up_and_the_cities_are_holes_in_their_districts(self):
        centre = {entry["n"].replace(" savivaldybė", ""): entry["c"] for entry in MAP["municipalities"]}
        self.assertLess(centre["Biržų rajono"][1], centre["Kauno miesto"][1])
        self.assertLess(centre["Kauno miesto"][1], centre["Druskininkų"][1])
        self.assertLess(centre["Neringos"][0], centre["Kauno miesto"][0])
        self.assertLess(centre["Kauno miesto"][0], centre["Vilniaus miesto"][0])
        for city, district in (("Šiaulių", "Šiaulių"), ("Panevėžio", "Panevėžio"), ("Alytaus", "Alytaus")):
            with self.subTest(city):
                outer, hole = self.shapes[f"{district} rajono savivaldybė"]
                self.assertEqual({frozenset(hole)}, {frozenset(r) for r in self.shapes[f"{city} miesto savivaldybė"]})
                # Opposite directions, so either fill rule leaves the hole open.
                self.assertLess(area(outer) * area(hole), 0)

    def test_neighbours_share_their_borders_without_a_gap(self):
        edges: Counter = Counter()
        for rings in self.shapes.values():
            for ring in rings:
                edges.update(frozenset(edge) for edge in zip(ring, ring[1:] + ring[:1]))
        self.assertLessEqual(max(edges.values()), 2)
        # What one shape alone draws is the outline of the country: the
        # mainland and the Curonian Spit. A gap would be a third piece.
        links: dict[tuple[int, int], list[tuple[int, int]]] = {}
        for edge in (edge for edge, count in edges.items() if count == 1):
            a, b = edge
            links.setdefault(a, []).append(b)
            links.setdefault(b, []).append(a)
        self.assertEqual({len(ends) for ends in links.values()}, {2})
        pieces = 0
        while links:
            pieces += 1
            todo = [next(iter(links))]
            while todo:
                todo.extend(links.pop(todo.pop(), []))
        self.assertEqual(pieces, 2)


HEADER = (
    "RINKEJU_SKAICIUS", "VISO_DALYVAVO", "SARASO_PAVADINIMAS", "VARDAS", "PAVARDE", "BALSU_VISO",
    "PAPILDOMO_PROTOKOLO_POZYMIS", "RPL_UNIKALUS_NUMERIS", "SAV",
)
LSDP = "Lietuvos socialdemokratų partija"
KAUNAS, VILNIUS = "Kauno miesto savivaldybė", "Vilniaus miesto savivaldybė"


def row(station="1", votes=0, name=LSDP, electors=100, voters=50, mark="", sav=KAUNAS):
    """One made-up row, `name` a list's, or a candidate's as (first, last)."""
    first, last = name if isinstance(name, tuple) else ("", "")
    values = (electors, voters, "" if first else name, first, last, votes, mark, station, sav)
    return dict(zip(HEADER, map(str, values)))


def table(rows, delimiter="\t") -> str:
    return "".join(delimiter.join(line) + "\r\n" for line in [HEADER, *(r.values() for r in rows)])


class RuleTests(unittest.TestCase):
    def test_all_three_encodings_read_the_same(self):
        rows = [row(votes=7), row(votes=3, name="„Drąsos kelias“ politinė partija")]
        for data, meta in (
            (table(rows).encode("utf-8-sig"), {}),
            (table(rows).encode("utf-16"), {"encoding": "utf-16"}),
            (table(rows, ";").encode("cp1257"), {"encoding": "cp1257", "delimiter": ";"}),
        ):
            with self.subTest(meta.get("encoding", "utf-8")):
                self.assertEqual(build.read_rows(data, meta), rows)

    def test_a_marked_row_counts_by_the_kind_of_election(self):
        def abroad(kind, name, **options):
            rows = [
                row("9", 40, name, electors=200, voters=60, sav=""),
                row("9", 5, name, electors=200, voters=6, mark="T", sav=""),
            ]
            counted = build.tally(rows, kind, **options)
            return counted["turnout"][None], next(iter(counted["votes"].values()))[None]

        self.assertEqual(abroad("seimo", LSDP), ([200, 60], 45))
        self.assertEqual(abroad("prezidento", ("ONA", "ONAITĖ")), ([200, 60], 40))
        # 2016: the second protocol's voters are not in the first.
        self.assertEqual(abroad("seimo", LSDP, marked_voters_are_extra=True), ([200, 66], 45))

    def test_a_marked_row_is_only_known_from_abroad(self):
        for bad in (row(mark="T"), row(mark="X", sav="")):
            with self.assertRaises(SystemExit):
                build.tally([bad], "seimo")

    def test_a_station_is_counted_once_and_its_number_can_repeat(self):
        rows = [row("1001", 5), row("1001", 6, "Darbo partija"), row("2001", 7, electors=30, voters=20)]
        for r in rows:
            r["APYLINKES_NR"] = "1"
        counted = build.tally(rows, "seimo")
        self.assertEqual(counted["turnout"], {KAUNAS: [130, 70]})
        self.assertEqual(counted["votes"], {"lsdp": {KAUNAS: 12}, "darbo-partija": {KAUNAS: 6}})

    def test_a_station_that_contradicts_itself_stops_the_build(self):
        for rows in ([row(), row(name="Darbo partija", voters=51)], [row(), row()]):
            with self.assertRaises(SystemExit):
                build.tally(rows, "seimo")

    def test_an_empty_municipality_is_abroad_whatever_the_constituency(self):
        embassy, city = row("1", 5, sav=""), row("2", 7, sav=VILNIUS)
        embassy["APYGARDOS_PAVADINIMAS"] = city["APYGARDOS_PAVADINIMAS"] = "Vilniaus miesto"
        self.assertEqual(build.tally([embassy, city], "ep")["votes"], {"lsdp": {None: 5, VILNIUS: 7}})

    def test_an_unknown_name_stops_the_build(self):
        with self.assertRaisesRegex(SystemExit, "Niekada nebuvusi partija"):
            build.tally([row(name="Niekada nebuvusi partija")], "seimo")
        with self.assertRaisesRegex(SystemExit, "Atlantidos"):
            build.tally([row(sav="Atlantidos savivaldybė")], "seimo")

    def test_vrks_typo_is_still_needed_and_resolves(self):
        for form, name in build.LIST_FORMS.items():
            self.assertIsNone(parties.match(form))
            self.assertIsNotNone(parties.match(name))

    def test_what_a_list_is_compared_with(self):
        for party_id, stood, was in (
            ("lsdp", {"lsdp", "lddp"}, {"p": ["lsdp"]}),
            ("ts-lkd", {"tevynes-sajunga", "lkd", "lsdp"}, {"p": ["lkd", "tevynes-sajunga"]}),
            ("ts-lkd", {"lkd", "lsdp"}, {"p": ["lkd"]}),
            # Naujoji sąjunga is between the two and did not stand.
            ("darbo-partija", {"lietuvos-liaudies-sajunga", "lsdp"}, {"p": ["lietuvos-liaudies-sajunga"]}),
            ("darbo-partija", {"naujoji-sajunga", "lietuvos-liaudies-sajunga"}, {"p": ["naujoji-sajunga"]}),
            ("nemuno-ausra", {"lsdp"}, {"why": "new"}),
            ("llra-kss", {COALITION}, {"why": "coalition-then"}),
            (COALITION, {"llra-kss"}, {"why": "coalition-now"}),
            (COALITION, {COALITION}, {"p": [COALITION]}),
        ):
            with self.subTest(party_id, stood=sorted(stood)):
                self.assertEqual(build.compared_with(party_id, stood), was)

    def test_a_coalition_without_named_members_stops_the_build(self):
        unnamed = {key: value for key, value in parties.entry(COALITION).items() if key != "nariai"}
        with mock.patch.dict(parties.entries(), {COALITION: unnamed}):
            with self.assertRaisesRegex(SystemExit, "nariai"):
                build.compared_with("lsdp", {COALITION})

    def test_a_round_with_a_hole_in_it_stops_the_build(self):
        both = [row("1", 5), row("2", 4, sav=VILNIUS)]
        abroad = row("3", 3, sav="")
        for kind, rows, message in (
            ("seimo", [row("1", 5), abroad], "no polling station in .*Vilniaus miesto"),
            ("savivaldybiu", [*both, abroad], "votes abroad"),
            ("seimo", [*both, row("1", 2, "Darbo partija"), abroad], "darbo-partija has no row in Vilniaus miesto"),
        ):
            with self.subTest(message), self.assertRaisesRegex(SystemExit, message):
                build.build_round(build.tally(rows, kind), kind, [KAUNAS, VILNIUS], None)

    def test_an_absent_list_is_null_and_a_zero_stays_a_zero(self):
        rows = [row("1", 0), row("1", 9, "Darbo partija"), row("2", 4, "Darbo partija", sav=VILNIUS)]
        figures = build.build_round(build.tally(rows, "savivaldybiu"), "savivaldybiu", [KAUNAS, VILNIUS], None)
        self.assertEqual(
            figures["lists"],
            [{"p": "darbo-partija", "v": 13, "a": None, "m": [9, 4]}, {"p": "lsdp", "v": 0, "a": None, "m": [0, None]}],
        )
        self.assertEqual((figures["abroad"], figures["m"]), (None, [[100, 50, 9], [100, 50, 4]]))

    def test_wrong_totals_stop_the_build(self):
        figures = {"valid": 40, "voters": 50, "electors": 100}
        build.check_totals("x", figures, {"valid": 40, "turnout": 50.0})
        for expected in ({"valid": 41, "turnout": 50.0}, {"valid": 40, "turnout": 50.01}):
            with self.assertRaises(SystemExit):
                build.check_totals("x", figures, expected)

    def test_a_ring_loses_what_rounding_leaves(self):
        square = [(0, 0), (4, 0), (4, 4), (0, 4)]
        self.assertEqual(build.ring_points([(0, 0), (0, 0), (4, 0), (6, 0), (4, 0), (4, 4), (0, 4), (0, 0)]), square)
        self.assertEqual(build.ring_points([(1, 1), (2, 1), (1, 1)]), [])
        self.assertEqual(path_rings(build.path_data([square, [(1, 1), (3, 2), (2, 3)]])), [square, [(1, 1), (3, 2), (2, 3)]])


COALITION = "koalicija-lenku-rinkimu-akcijos-ir-rusu-aljanso-koalicija-valdemaro-tomasevskio-blokas"


ONA, JONAS, RASA = ("ONA", "ONAITĖ"), ("JONAS", "JONAITIS"), ("RASA", "RASAITĖ")


class DeriveVotesTests(unittest.TestCase):
    """The whole way from files to figures, on a country of one municipality."""

    def derive(self, kind, before, now, comparable, wrong=None):
        """Two made-up elections. `before` and `now` hold each round's
        {list or candidate: votes in Kaunas}; `wrong` changes what VRK is said
        to have published for a round."""
        sources, elections = {}, {}
        with tempfile.TemporaryDirectory() as folder:
            for election_id, votes_by_round in (("then", before), ("now", now)):
                keys = [f"{election_id}/{position}" for position in range(1, len(votes_by_round) + 1)]
                for key, votes in zip(keys, votes_by_round):
                    rows = [row("1", count, name) for name, count in votes.items()]
                    rows += [row("2", 1, name, sav="") for name in votes]
                    data, name = table(rows).encode("utf-8-sig"), key.replace("/", "_") + ".csv"
                    (Path(folder) / name).write_bytes(data)
                    sources[key] = {
                        "url": f"https://www.vrk.lt/{name}", "sha256": hashlib.sha256(data).hexdigest(),
                        "valid": sum(votes.values()) + len(votes), "turnout": 50.0,
                        **(wrong or {}).get(key, {}),
                    }
                elections[election_id] = {"kind": kind, "previous": None, "rounds": keys}
            elections["now"].update(previous="then", comparable=comparable)
            with (
                mock.patch.object(build, "SOURCES", sources),
                mock.patch.object(build, "ELECTIONS", elections),
                mock.patch.object(build, "municipality_names", lambda: [KAUNAS]),
            ):
                return build.derive_votes(Path(folder))["elections"]

    def test_the_build_stops_at_a_total_vrk_did_not_publish(self):
        votes = [{LSDP: 30}], [{LSDP: 20}], 1
        self.assertEqual(self.derive("seimo", *votes)["now"]["rounds"][0]["valid"], 21)
        for key, wrong in (("then/1", {"valid": 32}), ("now/1", {"valid": 20}), ("now/1", {"turnout": 50.01})):
            with self.subTest(key, **wrong), self.assertRaisesRegex(SystemExit, f"{key}: .*VRK published"):
                self.derive("seimo", *votes, wrong={key: wrong})

    def test_the_build_stops_when_another_number_of_lists_compares(self):
        votes = [{LSDP: 30}], [{LSDP: 20, "Darbo partija": 9}]
        lists = self.derive("seimo", *votes, 1)["now"]["rounds"][0]["lists"]
        self.assertEqual([item["was"] for item in lists], [{"p": ["lsdp"]}, {"why": "new"}])
        for comparable in (0, 2):
            with self.subTest(comparable), self.assertRaisesRegex(SystemExit, "^now: 1 lists .* expected"):
                self.derive("seimo", *votes, comparable)

    def test_a_candidate_is_compared_with_the_same_round(self):
        # Jonas was in the first round only, so his second has no comparison.
        before = [{ONA: 30, RASA: 20, JONAS: 9}, {ONA: 30, RASA: 20}]
        now = [{ONA: 25, JONAS: 15, ("NAUJAS", "NAUJOKAS"): 3}, {ONA: 25, JONAS: 15}]
        rounds_now = self.derive("prezidento", before, now, 2)["now"]["rounds"]
        self.assertEqual([[item["was"] for item in figures["lists"]] for figures in rounds_now], [
            [{"c": "ONA ONAITĖ"}, {"c": "JONAS JONAITIS"}, {"why": "candidate"}],
            [{"c": "ONA ONAITĖ"}, {"why": "candidate"}],
        ])


class ScriptTests(unittest.TestCase):
    def test_the_files_are_as_the_script_writes_them(self):
        for text in (VOTES_TEXT, MAP_TEXT):
            self.assertEqual(text, build.render(json.loads(text)))

    def test_every_source_has_an_address_a_checksum_and_a_round(self):
        for meta in (*build.SOURCES.values(), build.BORDERS):
            self.assertRegex(meta["url"], r"^https://(www\.)?vrk\.lt/")
            self.assertRegex(meta["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual([key for e in build.ELECTIONS.values() for key in e["rounds"]], list(build.SOURCES))

    def test_a_shortened_download_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(SystemExit, "missing"):
                build.read_source(Path(folder), build.BORDERS)
            (Path(folder) / build.file_name(build.BORDERS["url"])).write_bytes(b"PK")
            with self.assertRaisesRegex(SystemExit, "cut short"):
                build.read_source(Path(folder), build.BORDERS)

    def test_the_border_packages_are_imported_only_where_the_borders_are_read(self):
        # CI does not install them.
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        users = {
            function.name
            for function in ast.walk(tree) if isinstance(function, ast.FunctionDef)
            for node in ast.walk(function) if isinstance(node, (ast.Import, ast.ImportFrom))
            for name in ([node.module] if isinstance(node, ast.ImportFrom) else [alias.name for alias in node.names])
            if name.split(".")[0] in ("shapely", "shapefile")
        }
        self.assertEqual(users, {"derive_map"})
        top = {alias.name for node in tree.body if isinstance(node, ast.Import) for alias in node.names}
        self.assertFalse(top & {"shapely", "shapefile"})

    def test_the_terms_name_both_sources(self):
        terms = (REPO_ROOT / "DATA_TERMS.md").read_text(encoding="utf-8")
        self.assertIn("rinkimu-teritoriju-gis-duomenys", terms)
        self.assertIn("scripts/build_election_map.py", terms)


if __name__ == "__main__":
    unittest.main()
