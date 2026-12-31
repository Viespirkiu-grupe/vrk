"""Who got a list's seats because of the voters (issue #231).

The rule is scraper/shared/saraso_vietos.py's; the builder puts its answer on
every candidacy, and frontend/src/lib/list-order.js only shows it. The made-up
lists here are one per reason to leave somebody out; the table at the end is
what the whole corpus gives, and runs where the index is built.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from collections import Counter, defaultdict
from pathlib import Path

from scraper.shared.saraso_vietos import (
    LEFT_OUT,
    NO_SEAT,
    SEAT_BY_VOTERS,
    SEAT_EITHER_WAY,
    SEAT_LOST_BY_VOTERS,
    is_replacement,
    list_seat,
    mark_lists,
    seat_changes,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
LIB = REPO_ROOT / "frontend" / "src" / "lib"
BUILT = REPO_ROOT / "dashboard"
NODE = shutil.which("node")


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


files = _load("person_index_files")


def person(party, final, seat=False, *, elected=None, replacement=False) -> dict:
    return {
        "party": party, "final": final, "seat": seat,
        "elected": seat if elected is None else elected, "replacement": replacement,
    }


class SeatRuleTests(unittest.TestCase):
    def test_the_voters_lift_one_over_another(self):
        # Two seats. The party's third was lifted to the first place.
        people = [person(3, 1, True), person(1, 2, True), person(2, 3), person(4, 4)]
        self.assertEqual(seat_changes(people), [SEAT_BY_VOTERS, SEAT_EITHER_WAY, SEAT_LOST_BY_VOTERS, NO_SEAT])

    def test_a_new_order_above_the_last_seat_changes_nobody(self):
        people = [person(2, 1, True), person(1, 2, True), person(3, 3)]
        self.assertEqual(seat_changes(people), [SEAT_EITHER_WAY, SEAT_EITHER_WAY, NO_SEAT])

    def test_who_won_a_constituency_or_the_mayors_office_needs_no_list_seat(self):
        # The party's first won elsewhere, so its second and third would have
        # had the two list seats, and did.
        people = [person(1, 1, elected=True), person(2, 2, True), person(3, 3, True), person(4, 4)]
        self.assertEqual(seat_changes(people), [NO_SEAT, SEAT_EITHER_WAY, SEAT_EITHER_WAY, NO_SEAT])

    def test_who_was_passed_over_is_not_said_to_have_lost_a_seat(self):
        people = [person(1, 1), person(2, 2, True), person(3, 3)]
        self.assertEqual(seat_changes(people), [LEFT_OUT, SEAT_EITHER_WAY, NO_SEAT])

    def test_who_took_a_seat_later_is_not_counted(self):
        people = [person(2, 1, True), person(1, 2), person(3, 3, True, replacement=True)]
        self.assertEqual(seat_changes(people), [SEAT_BY_VOTERS, SEAT_LOST_BY_VOTERS, LEFT_OUT])

    def test_a_list_without_a_seat_and_a_person_without_a_final_place_have_no_answer(self):
        self.assertEqual(seat_changes([person(1, 2), person(2, 1)]), [None, None])
        self.assertEqual(seat_changes([person(1, 1, True), person(2, None)]), [SEAT_EITHER_WAY, None])

    def test_each_list_is_counted_alone(self):
        a, b = [person(1, 2), person(2, 1, True)], [person(1, 1, True), person(2, 2)]
        mark_lists([("a", a[0]), ("b", b[0]), ("a", a[1]), ("b", b[1])])
        self.assertEqual([p["change"] for p in a + b], [SEAT_LOST_BY_VOTERS, SEAT_BY_VOTERS, SEAT_EITHER_WAY, NO_SEAT])


class ListSeatTests(unittest.TestCase):
    def test_the_seat_is_the_lists(self):
        for block, expected in (
            ({"isrinktas": True, "isrinktasKaip": "daugiamandate"}, True),
            ({"isrinktas": True, "isrinktasKaip": "tarybos-narys"}, True),
            ({"isrinktas": True, "isrinktasKaip": "vienmandate"}, False),
            ({"isrinktas": True, "isrinktasKaip": "meras"}, False),
            # 2019 and 2023 mark each office apart.
            ({"isrinktas": True, "tarybosNarys": {"elected": True}}, True),
            ({"isrinktas": True, "tarybosNarys": {"elected": False}, "meras": {"elected": True}}, False),
            # The voided wins of March 2015 keep the seat's name.
            ({"isrinktas": False, "isrinktasKaip": "tarybos-narys"}, False),
            (None, False),
        ):
            with self.subTest(block=block):
                self.assertIs(list_seat({"kandidatavimas": block}), expected)

    def test_a_seat_in_another_members_place(self):
        self.assertTrue(is_replacement({"kandidatavimas": {"pakeiteNari": "Vardenė PAVARDENĖ"}}))
        self.assertFalse(is_replacement({"kandidatavimas": {}}))


class BuildTests(unittest.TestCase):
    """The rule's answers as build_person_index writes them."""

    LSDP = "Lietuvos socialdemokratų partija"

    def record(self, number: int, party: int, final: int | None, **root) -> dict:
        return {
            "candidateId": f"narys-{number}",
            "candidateName": f"Narys{'abcdef'[number]} PAVARDENIS",
            "normalized": {"anketa": {"gimimo-data": f"197{number}-01-01"}},
            "kandidatavimas": {
                "daugiamandate": {"sarasas": self.LSDP, "numerisSarase": party},
                "porinkiminisNumerisSarase": final,
                "isrinktas": False,
                **root,
            },
        }

    def build(self, election: str, records: list[dict]) -> tuple[dict, dict]:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / election
            folder.mkdir()
            for record in records:
                path = folder / f"{record['candidateId']}-{election}.json"
                path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
            index = build_person_index.build_index(Path(tmp), overrides={"decisions": []})
        return index, {p["e"][0]["c"]: p["e"][0] for p in index["people"]}

    def test_the_places_and_the_answer_are_on_the_candidacy(self):
        seat = {"isrinktas": True, "isrinktasKaip": "daugiamandate"}
        index, people = self.build("2024-seimo", [
            self.record(0, 2, 1, **seat), self.record(1, 1, 2), self.record(2, 3, None),
        ])
        self.assertEqual(
            {name: {key: e.get(key) for key in ("lp", "pp", "ls")} for name, e in people.items()},
            {
                "narys-0": {"lp": 2, "pp": 1, "ls": SEAT_BY_VOTERS},
                "narys-1": {"lp": 1, "pp": 2, "ls": SEAT_LOST_BY_VOTERS},
                "narys-2": {"lp": 3, "pp": None, "ls": None},
            },
        )
        self.assertEqual(index["unreviewedLeftOut"], [])

    def test_a_person_passed_over_is_reported_until_somebody_looks(self):
        seat = {"isrinktas": True, "isrinktasKaip": "daugiamandate"}
        index, people = self.build("2024-seimo", [self.record(0, 1, 1), self.record(1, 2, 2, **seat)])
        self.assertEqual(people["narys-0"]["ls"], LEFT_OUT)
        self.assertEqual(index["unreviewedLeftOut"], ["2024-seimo: Narysa PAVARDENIS"])
        report = "\n".join(build_person_index.index_problems(index))
        self.assertIn("REVIEWED_LEFT_OUT", report)
        self.assertIn("2024-seimo: Narysa PAVARDENIS", report)

    def test_there_is_no_final_order_before_2000(self):
        _, people = self.build("1996-spalio-20-seimo", [self.record(0, 1, 1, isrinktas=True, isrinktasKaip="daugiamandate")])
        self.assertEqual({"lp", "pp", "lk", "ls"} & set(people["narys-0"]), set())


build_person_index = _load("build_person_index")


#: Seats the voters changed, and seats of the lists, per election with lists.
SEATS = {
    "2000-seimo": (15, 70), "2004-seimo": (15, 70), "2008-seimo": (23, 70), "2012-seimo": (19, 70),
    "2016-seimo": (16, 70), "2020-seimo": (13, 70), "2024-seimo": (16, 70),
    "2004-ep": (3, 13), "2009-ep": (1, 12), "2014-ep": (3, 11), "2019-ep": (2, 11), "2024-ep": (2, 11),
    "2000-kovo-19-savivaldybiu-tarybu": (225, 1433), "2002-gruodzio-22-savivaldybiu-tarybu": (321, 1560),
    "2007-vasario-25-savivaldybiu": (357, 1550), "2011-vasario-27-savivaldybiu": (325, 1508),
    # One term: the councils voted in again in June are counted there.
    "2015-kovo-1-savivaldybiu": (309, 1416), "2015-birzelio-7-pakartotiniai-sirvintos-trakai": (6, 24),
    "2015-birzelio-21-pakartotiniai-silutes": (3, 24),
    "2019-kovo-3-savivaldybiu-tarybu": (273, 1442), "2023-kovo-5-savivaldybiu-tarybu-ir-meru": (309, 1498),
}


@unittest.skipUnless((BUILT / files.PARTS["order"]).is_file(), "the person index is not built here")
class BuiltIndexTests(unittest.TestCase):
    def test_every_election_with_lists(self):
        lists = defaultdict(Counter)
        for p in files.load_index(BUILT)["people"]:
            for e in p["e"]:
                if e.get("ls") is not None:
                    lists[e["id"], e.get("sv"), e.get("lk") or e.get("p")][e["ls"]] += 1
        totals = defaultdict(lambda: (0, 0))
        for key, answers in lists.items():
            # Whoever got a seat took it from somebody.
            self.assertEqual(answers[SEAT_BY_VOTERS], answers[SEAT_LOST_BY_VOTERS], key)
            changed, seats = totals[key[0]]
            totals[key[0]] = (changed + answers[SEAT_BY_VOTERS], seats + answers[SEAT_BY_VOTERS] + answers[SEAT_EITHER_WAY])
        self.assertEqual(dict(totals), SEATS)
        self.assertEqual(sum(answers[LEFT_OUT] for answers in lists.values()), 3)


def run(expression: str, **values) -> object:
    """An expression over the page's modules, as node gives it."""
    script = (
        f"import * as order from {json.dumps((LIB / 'list-order.js').as_uri())};\n"
        f"import * as address from {json.dumps((LIB / 'summary-address.js').as_uri())};\n"
        + "".join(f"const {name} = {json.dumps(value)};\n" for name, value in values.items())
        + f"console.log(JSON.stringify({expression}));"
    )
    out = subprocess.run([NODE, "--input-type=module", "-"], input=script, capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise AssertionError(out.stderr.strip())
    return json.loads(out.stdout)


def on_page(*candidacies, **common) -> list[dict]:
    return [{"n": f"Narys {i + 1}", "e": [{"id": "x", "p": "a", **common, **e}]} for i, e in enumerate(candidacies)]


@unittest.skipIf(NODE is None, "node not installed")
class PageTests(unittest.TestCase):
    def test_the_sentences(self):
        people = on_page(
            {"lp": 14, "pp": 1, "ls": 2, "w": True}, {"lp": 3, "pp": 2, "ls": 2, "w": True},
            {"lp": 1, "pp": 3, "ls": 3}, {"lp": 2, "pp": 4, "ls": 3},
        )
        lists = "order.electionLists(people, () => true)"
        self.assertEqual(run(f"order.totalText({lists})", people=people), "Rinkėjai pakeitė 2 iš 2 sąrašų mandatų.")
        self.assertEqual(
            run(f"order.listText({lists}[0], 'A', 'seimo')", people=people),
            "A: rinkėjai pakeitė 2 iš 2 sąrašo mandatų. Didžiausias šuolis į Seimą: Narys 1, iš 14 vietos į 1.",
        )
        same = on_page({"lp": 1, "pp": 1, "ls": 1, "w": True}, {"lp": 2, "pp": 2, "ls": 0})
        self.assertEqual(run(f"order.totalText({lists})", people=same), "Rinkėjai nepakeitė nė vieno iš 1 sąrašų mandato.")
        self.assertEqual(run(f"order.listText({lists}[0], 'A', 'ep')", people=same), "A: rinkėjai sąrašo mandatų nepakeitė.")

    def test_a_coalition_is_one_list_and_a_list_without_seats_is_none(self):
        people = on_page({"lp": 1, "pp": 1, "ls": 1, "lk": "ab"}, {"lp": 2, "pp": 2, "ls": 0, "p": "b", "lk": "ab"}, {"lp": 1, "pp": 1})
        lists = run("order.electionLists(people, () => true)", people=people)
        self.assertEqual([(one["party"], one["seats"], len(one["members"])) for one in lists], [("ab", 1, 2)])

    def test_the_most_changed_list_opens_and_then_the_biggest(self):
        lists = [{"n": i, "changed": c, "seats": s} for i, (c, s) in enumerate([(1, 9), (3, 5), (3, 8), (0, 20)])]
        self.assertEqual(run("order.mostChanged(lists).n", lists=lists), 2)

    def test_the_rows_of_the_chart(self):
        # Two seats and 40 names: twelve places, and under the gap the
        # person who missed a seat and the far places the lines start from.
        members = [{"lp": 40, "pp": 1, "ls": 2}, {"lp": 1, "pp": 2, "ls": 1}]
        members += [{"lp": i, "pp": i, "ls": 0} for i in range(3, 20)] + [{"lp": 2, "pp": 20, "ls": 3}]
        rows = run("order.chartRows(order.electionLists(people, () => true)[0])", people=on_page(*members))
        self.assertEqual((rows["rows"], rows["total"], rows["under"]), (12, 14, [40]))
        ends = {line["p"]["n"]: (line["left"], line["right"]) for line in rows["lines"]}
        self.assertEqual(ends["Narys 1"], (13, 0))
        self.assertEqual(ends["Narys 20"], (1, 13))
        self.assertEqual(len(ends), 13)

    def test_which_elections_have_the_section(self):
        for election, expected in (
            ({"kind": "seimo", "date": "2024-10-13"}, True),
            ({"kind": "seimo", "date": "1996-10-20"}, False),
            ({"kind": "seimo", "date": "2023-09-03", "parent": "2020-seimo"}, False),
            ({"kind": "savivaldybiu", "date": "2015-06-07", "parent": "2015-kovo-1-savivaldybiu"}, True),
            ({"kind": "prezidento", "date": "2024-05-12"}, False),
            ({"kind": "mero", "date": "2025-03-16"}, False),
        ):
            with self.subTest(election):
                self.assertIs(run("order.hasLists(election)", election=election), expected)

    def test_a_card_drops_only_the_places_its_line_says(self):
        council = {"tarybosNarys": {"listPosition": 4, "postElectionPosition": 5, "sarasoBalsai": 630}, "isrinktas": True}
        self.assertEqual(
            run("order.withoutPlaces(block, 'kandidatavimas')", block=council),
            {"tarybosNarys": {"sarasoBalsai": 630}, "isrinktas": True},
        )
        # The place on the party's own list inside a coalition stays.
        other = {"numeris-sarase": 14, "buves-numeris-sarase": 6, "porinkiminis-numeris-sarase": 21, "sarasas": "A"}
        self.assertEqual(run("order.withoutPlaces(block, 'kita')", block=other), {"buves-numeris-sarase": 6, "sarasas": "A"})

    def test_the_address_and_back(self):
        choices = {"sarasas": "ts-lkd", "rinkimai": "2023-kovo-5-savivaldybiu-tarybu-ir-meru", "savivaldybe": "kauno-miesto-savivaldybe"}
        path = "/suvestine?rinkimai=2023-kovo-5-savivaldybiu-tarybu-ir-meru&savivaldybe=kauno-miesto-savivaldybe&sarasas=ts-lkd"
        self.assertEqual(run("address.summaryPath(choices)", choices=choices), path)
        self.assertEqual(run("address.readSummary(search)", search=path.split("?")[1]), choices)
        self.assertEqual(run("[address.summaryPath({}), address.readSummary('?q=1&sarasas=')]"), ["/suvestine", {}])


if __name__ == "__main__":
    unittest.main()
