"""The MCP server at `/mcp` (issue #223): what the tools answer over a small
index, the two forms of the protocol, and what the HTTP side lets through.
Everybody here is invented.
"""

from __future__ import annotations

import contextlib
import http.client
import importlib.util
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import mcp_server  # noqa: E402
import person_index_files  # noqa: E402

_spec = importlib.util.spec_from_file_location("serve_dashboard", REPO_ROOT / "scripts" / "serve_dashboard.py")
serve = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(serve)

BASE = "https://vrk.example"
COUNCIL, SEIMAS, REPEAT = "2019-savivaldybiu", "2020-seimo", "2021-seimo-nauji"


def _person(name: str, born: str | None, *candidacies: dict, former: tuple[str, ...] = ()) -> dict:
    key = f"{name.upper()}|{born or ''}"
    return {"k": key, "pid": person_index_files.person_pid(key), **({"ak": list(former)} if former else {}), "n": name, "b": born, "e": list(candidacies)}


ONA = _person(
    "Ona NAUJOJI", "1980-01-02",
    {"id": COUNCIL, "c": "ona-senoji", "w": True, "m": [1000.0, None, 20000.5, None], "me": [2], "vg": True, "p": "gera-partija",
     "sv": 0, "r": "tm", "wt": True, "wm": False, "wp": "Bandymų mokykla", "ed": 1, "v": 321, "ck": 0},
    {"id": SEIMAS, "c": "ona-naujoji", "w": False, "p": "gera-partija", "cv": 456, "ap": 0},
    former=("ONA SENOJI|1980-01-02",),
)
ILONA = _person("Ilona BANDOMOJI", None, {"id": SEIMAS, "c": "ilona", "p": "kita-partija", "ap": 1}, {"id": REPEAT, "c": "ilona", "w": True, "p": "koalicija", "ap": 1})
JONAS = _person("Jonas BANDOMASIS", "1975-03-04", {"id": COUNCIL, "c": "jonas", "w": True, "p": "kita-partija", "sv": 1, "m": [None, None, 5.0, None], "lt": True, "ds": True})
INDEX = {
    "stats": {},
    "elections": [
        {"id": COUNCIL, "kind": "savivaldybiu", "date": "2003-03-03", "name": "2019 m. savivaldybių rinkimai", "shortName": "2019 Savivaldybės"},
        {"id": SEIMAS, "kind": "seimo", "date": "2020-10-11", "name": "2020 m. Seimo rinkimai", "shortName": "2020 Seimas"},
        {
            "id": REPEAT, "kind": "seimo", "date": "2021-05-01", "name": "2021 m. nauji Seimo rinkimai", "shortName": "2021 Seimas",
            "parent": SEIMAS, "note": "Sąrašų kandidatų čia nėra.",
        },
    ],
    "parties": {
        "gera-partija": {"n": "GP", "f": "Lietuvos gerųjų partija", "t": "partija", "pr": ["kita-partija"]},
        "kita-partija": {"n": "Kitų partija", "t": "partija"},
        "koalicija": {"n": "Koalicija „Kartu“", "t": "koalicija", "nr": ["gera-partija", "kita-partija"]},
    },
    "municipalities": ["Kauno miesto savivaldybė", "Kauno rajono savivaldybė"],
    "constituencies": ["Žirmūnų", "Trakų–Vievio"],
    "educationLevels": [{"label": "Aukštasis"}],
    "campaigns": [{"k": "k1", "d": 1500.5, "n": 40}],
    "people": sorted((ONA, ILONA, JONAS), key=person_index_files.person_order),
}


def make_root(root: Path) -> None:
    person_index_files.write_index(INDEX, root / "dashboard")
    records = {
        (COUNCIL, "ona-senoji"): {
            "source": {"url": "https://www.vrk.lt/ona"},
            "kandidatavimas": {"isrinktas": True},
            "rawData": {"paslaptis": "tik puslapio kopija"},
            "normalized": {
                "anketa": {"einamos-pareigos": "Mokytoja"},
                "programa": {"tekstas": "ž" * (mcp_server.MAX_TEXT + 5)},
                "politines-kampanijos-dalyvio-duomenys": [{
                    "aukos": [{"amount": None if i == 7 else float(i), "donor": f"A{i}"} for i in range(250)],
                    "sutartys": [{"rowNumber": i} for i in range(101)],
                }],
            },
        },
        (SEIMAS, "ilona"): {"normalized": {"anketa": {"adresas": None}}},
    }
    for (election, candidate), record in records.items():
        path = root / "data" / election / f"{candidate}-{election}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record), encoding="utf-8")


class McpTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.root = Path(cls._tmp.name).resolve()
        make_root(cls.root)


class ToolTests(McpTestCase):
    def call(self, tool: str, **args):
        result = mcp_server.call_tool(tool, args, self.root, BASE)
        text = result["content"][0]["text"]
        self.assertFalse(result["isError"], text)
        return json.loads(text)

    def refusal(self, tool: str, args) -> str:
        result = mcp_server.call_tool(tool, args, self.root, BASE)
        self.assertTrue(result["isError"], result)
        return result["content"][0]["text"]

    def names(self, **args) -> list[str]:
        found = self.call("search_kandidatai", **args)
        self.assertEqual(found["total"], len(found["results"]))
        return [row["vardas"] for row in found["results"]]

    def test_a_name_is_found_however_it_is_typed(self):
        for text in ("Naujoji", "ona naujoji", "NAUJOJI, Ona", "senoji", "SENOJĮ", "nauj"):
            with self.subTest(text):
                self.assertEqual(self.names(vardas=text), ["Ona NAUJOJI"])
        self.assertEqual(self.names(vardas="Petras"), [])
        # A whole name comes before a part of one, whatever the list's order.
        self.assertEqual(self.names(vardas="ona"), ["Ona NAUJOJI", "Ilona BANDOMOJI", "Jonas BANDOMASIS"])
        self.assertEqual(self.names(vardas="BANDOM"), ["Ilona BANDOMOJI", "Jonas BANDOMASIS"])

    def test_a_name_alone_brings_the_latest_candidacy(self):
        row = self.call("search_kandidatai", vardas="naujoji")["results"][0]
        self.assertEqual(row, {
            "id": ONA["pid"], "vardas": "Ona NAUJOJI", "gimimo_data": "1980-01-02", "kandidatavimu": 2,
            "paskutinis_kandidatavimas": {
                "rinkimai": SEIMAS, "rinkimu_pavadinimas": "2020 Seimas", "pareigos": ["Seimo narys"], "iskele": "Lietuvos gerųjų partija",
                "isrinktas": False, "vienmandate_apygarda": "Žirmūnų",
            },
            "url": f"{BASE}/asmuo/{ONA['pid']}",
        })

    def test_conditions_bring_the_candidacies_that_met_them(self):
        def met(**args):
            return {(row["vardas"], c["rinkimai"]) for row in self.call("search_kandidatai", **args)["results"] for c in row["kandidatavimai"]}

        ona, ilona, jonas = "Ona NAUJOJI", "Ilona BANDOMOJI", "Jonas BANDOMASIS"
        for args, expected in (
            # An election stands for its term, as on the page.
            ({"rinkimai": SEIMAS}, {(ona, SEIMAS), (ilona, SEIMAS), (ilona, REPEAT)}),
            ({"rinkimai": REPEAT}, {(ilona, REPEAT)}),
            ({"rinkimai": SEIMAS, "isrinkti": True}, {(ilona, REPEAT)}),
            # Ilona's 2020 result is not published, which is not a loss.
            ({"rinkimai": SEIMAS, "isrinkti": False}, {(ona, SEIMAS)}),
            # Ona won the council seat and lost the mayoralty.
            ({"rinkimai": COUNCIL, "pareigos": "meras", "isrinkti": True}, set()),
            ({"rinkimai": COUNCIL, "pareigos": "meras"}, {(ona, COUNCIL)}),
            ({"rinkimai": COUNCIL, "pareigos": "tarybos narys", "isrinkti": True}, {(ona, COUNCIL), (jonas, COUNCIL)}),
            ({"vardas": "bandom", "isrinkti": True}, {(ilona, REPEAT), (jonas, COUNCIL)}),
            ({"savivaldybe": "Kauno miesto"}, {(ona, COUNCIL)}),
            ({"savivaldybe": "Kaunas"}, {(ona, COUNCIL), (jonas, COUNCIL)}),
            ({"apygarda": "Zirmunai"}, {(ona, SEIMAS)}),
            ({"iskelejas": "GP"}, {(ona, COUNCIL), (ona, SEIMAS)}),
            ({"iskelejas": "gerieji"}, {(ona, COUNCIL), (ona, SEIMAS)}),
            ({"iskelejas": "geruju"}, {(ona, COUNCIL), (ona, SEIMAS)}),
            ({"iskelejas": "kita-partija"}, {(ilona, SEIMAS), (jonas, COUNCIL)}),
            # The dash is VRK's to vary, and a shortened word begins one.
            ({"apygarda": "Trakų-Vievio"}, {(ilona, SEIMAS), (ilona, REPEAT)}),
            ({"apygarda": "Vievis"}, {(ilona, SEIMAS), (ilona, REPEAT)}),
            ({"pareigos": "meras"}, {(ona, COUNCIL)}),
            ({"pareigos": "Seimo narys", "isrinkti": True}, {(ilona, REPEAT)}),
        ):
            with self.subTest(args):
                self.assertEqual(met(**args), expected)

    def test_an_answer_says_what_the_words_were_taken_for(self):
        found = self.call("search_kandidatai", iskelejas="gera-partija", savivaldybe="kaunas")
        self.assertEqual(found["savivaldybe"], ["Kauno miesto savivaldybė", "Kauno rajono savivaldybė"])
        self.assertEqual(found["iskelejai"], [{
            "id": "gera-partija", "pavadinimas": "Lietuvos gerųjų partija",
            "neiskaiciuoti_pirmtakai": ["Kitų partija"], "neiskaiciuotos_koalicijos": ["Koalicija „Kartu“"],
        }])
        # What the words did take in is not said to be left out.
        self.assertEqual(self.call("search_kandidatai", iskelejas="partija")["iskelejai"], [
            {"id": "gera-partija", "pavadinimas": "Lietuvos gerųjų partija", "neiskaiciuotos_koalicijos": ["Koalicija „Kartu“"]},
            {"id": "kita-partija", "pavadinimas": "Kitų partija", "neiskaiciuotos_koalicijos": ["Koalicija „Kartu“"]},
        ])
        with unittest.mock.patch.object(mcp_server, "MAX_NOMINATORS", 1):
            cut = self.call("search_kandidatai", iskelejas="partija")
        self.assertEqual((len(cut["iskelejai"]), cut["iskeleju_is_viso"]), (1, 2))

    def test_a_nominator_is_found_by_every_spelling_of_the_registry(self):
        known = mcp_server.spellings_of_nominators()
        names = [tuple(spellings) for spellings in known.values()]
        for at, (party, spellings) in enumerate(known.items()):
            for spelling in filter(mcp_server.words_of, spellings):
                with self.subTest(party=party, spelling=spelling):
                    self.assertIn(at, mcp_server.matching(names, spelling, "iskelejas"))
        with unittest.mock.patch.object(mcp_server, "spellings_of_nominators", return_value={"gera-partija": ["Senasis vardas-Gerieji"]}):
            self.assertEqual(self.names(iskelejas="Senasis vardas – gerieji"), ["Ona NAUJOJI"])
            found = self.call("search_kandidatai", iskelejas="senojo vardo")["iskelejai"]
        # By a name the answer does not show otherwise, so it says which.
        self.assertEqual([(entry["id"], entry["rasta_pagal"]) for entry in found], [("gera-partija", "Senasis vardas-Gerieji")])

    def test_a_nominator_in_other_words_than_its_name(self):
        names = [
            ("LSDP", "Lietuvos socialdemokratų partija"), ("LRP", "Lietuvos regionų partija", "Lietuvos socialdemokratų darbo partija"),
            ("DP", "Darbo partija"), ("Dešinieji", "Naujosios Vilnios ir Darbo partijos koalicija"), ("LRLS", "Liberalų sąjūdis"), ("LPKTS", ""),
            ("Išsikėlė pats", "", "Išsikėlė pati"), ("NS", "Naujoji sąjunga (socialliberalai)", "Naujoji sąjunga, išsikėlė pats"),
            ("LVŽS", "Valstiečių ir Naujosios demokratijos partijų sąjunga"),
        ]
        for text, expected in (
            ("Darbo partijos", {2}), ("darbo partija", {2}), ("partijos darbo", {1, 2, 3}), ("liberalų sąjūdžio", {4}),
            ("socialdemokratai", {0, 1}), ("socialdem", {0, 1}), ("socdemai", set()),
            ("LP", set()), ("lp", set()), ("LSDDP", set()), ("lsdp", {0}),
            ("išsikėlęs pats", {6}), ("išsikėlusi", {6}), ("Naujosios sąjungos", {7}), ("Naujoji sąjunga, išsikėlė pats", {7}),
        ):
            with self.subTest(text):
                self.assertEqual(set(mcp_server.matching(names, text, "iskelejas")), expected)

    def test_a_town_is_not_taken_for_part_of_another_name(self):
        names = [(f"{name} rajono savivaldybė",) for name in ("Utenos", "Šilutės", "Kazlų Rūdos", "Kelmės")]
        for town, expected in (("Utena", {0}), ("Šilutė", {1}), ("Kazlų Rūda", {2}), ("kelme", {3}), ("lutės", set()), ("Utenos r. sav.", {0}), ("Utenos r", set())):
            with self.subTest(town):
                self.assertEqual(set(mcp_server.matching(names, town, "savivaldybe")), expected)
        names = [("Marių",), ("Marijampolės",), ("Dainavos",), ("Dainų",), ("Naujamiesčio",)]
        for text, expected in (("Marios", {0}), ("Dainai", {3}), ("Naujamiestis", {4})):
            with self.subTest(text):
                self.assertEqual(set(mcp_server.matching(names, text, "apygarda")), expected)

    def test_a_count_says_whose_result_is_not_known(self):
        for elected, total in ((True, 1), (False, 1)):
            found = self.call("search_kandidatai", rinkimai=SEIMAS, isrinkti=elected)
            # Ilona's in 2020, which is in neither.
            self.assertEqual((found["total"], found["be_rezultatu"]), (total, 1))
        self.assertEqual(self.call("search_kandidatai", vardas="ilona", rinkimai=SEIMAS, pareigos="Seimo narys", isrinkti=False)["be_rezultatu"], 1)
        for args in ({"rinkimai": SEIMAS}, {"rinkimai": COUNCIL, "isrinkti": True}, {"vardas": "naujoji", "isrinkti": True}):
            self.assertNotIn("be_rezultatu", self.call("search_kandidatai", **args))

    def test_what_an_election_leaves_out_is_said_beside_its_candidates(self):
        note = [f"{REPEAT}: Sąrašų kandidatų čia nėra."]
        self.assertEqual(self.call("search_kandidatai", rinkimai=REPEAT)["pastabos"], note)
        self.assertEqual(self.call("search_kandidatai", rinkimai=SEIMAS, isrinkti=True)["pastabos"], note)
        self.assertNotIn("pastabos", self.call("search_kandidatai", rinkimai=COUNCIL))

    def test_nothing_found_is_not_passed_for_nobody(self):
        def said(**args) -> str:
            found = self.call("search_kandidatai", **args)
            self.assertEqual(found["total"], 0)
            return " ".join(note for note in found.get("pastabos", []) if not note.startswith(REPEAT))

        for args, words in (
            ({"rinkimai": SEIMAS, "savivaldybe": "Kauno miesto"}, "Šiuose rinkimuose nenurodoma: savivaldybe. Todėl 0 nereiškia"),
            ({"rinkimai": SEIMAS, "savivaldybe": "Kauno miesto", "vardas": "Ona", "iskelejas": "GP"}, "nenurodoma: savivaldybe."),
            ({"rinkimai": COUNCIL, "apygarda": "Žirmūnų", "isrinkti": True}, "nenurodoma: apygarda."),
            ({"pareigos": "Seimo narys", "savivaldybe": "Kauno miesto"}, "Kandidatuojant į šias pareigas nenurodoma: savivaldybe."),
            ({"savivaldybe": "Kauno miesto", "apygarda": "Žirmūnų"}, "kartu nenurodoma: savivaldybe, apygarda."),
            ({"rinkimai": SEIMAS, "pareigos": "meras"}, f"Rinkimuose {SEIMAS} pareigų „meras“ nerinko."),
            # Here 0 is the answer: the records have the field, and nobody fits.
            ({"rinkimai": COUNCIL, "savivaldybe": "Kauno rajono", "iskelejas": "GP"}, ""),
            ({"rinkimai": COUNCIL, "vardas": "Ilona"}, ""),
            ({"vardas": "Jonas", "apygarda": "Žirmūnų"}, ""),
            ({"rinkimai": COUNCIL, "pareigos": "meras", "isrinkti": True}, ""),
        ):
            with self.subTest(args):
                self.assertIn(words, said(**args)) if words else self.assertEqual(said(**args), "")

    def test_pages(self):
        pages = [self.call("search_kandidatai", rinkimai=COUNCIL, limit=1, page=page) for page in (1, 2, 3)]
        self.assertEqual([page["total"] for page in pages], [2, 2, 2])
        self.assertEqual([[row["vardas"] for row in page["results"]] for page in pages], [["Ona NAUJOJI"], ["Jonas BANDOMASIS"], []])
        # As a client sends them whose numbers are all doubles.
        self.assertEqual(self.call("search_kandidatai", rinkimai=COUNCIL, limit=1.0, page=2.0), pages[1])

    def test_a_person_with_all_their_elections(self):
        person = self.call("get_kandidatas", id=ONA["pid"])
        self.assertEqual((person["vardas"], person["kiti_vardai"], person["gimimo_data"]), ("Ona NAUJOJI", ["ONA SENOJI"], "1980-01-02"))
        council, seimas = person["kandidatavimai"]
        self.assertEqual(council["isrinktas_i"], ["tarybos narys"])
        self.assertEqual((council["pirmumo_balsai"], council["issilavinimas"], council["darboviete"]), (321, "Aukštasis", "Bandymų mokykla"))
        self.assertEqual(council["kampanijos_aukos"], {"suma_eur": 1500.5, "kandidatu_bendroje_kampanijoje": 40})
        declared = council["deklaruota"]
        self.assertEqual((declared["registruotinas_turtas_eur"], declared["pajamos_eur"]), (1000.0, 20000.5))
        self.assertNotIn("pinigines_lesos_eur", declared)
        for words in ("atskaičius mokesčius", "be sutuoktinio", "pajamos_eur prieštarauja"):
            self.assertTrue(any(words in note for note in declared["pastabos"]), words)
        self.assertEqual(seimas["balsai_paskutiniame_ture"], 456)
        self.assertNotIn("balsu_pastaba", person)
        self.assertIn("nereiškia nulio", self.call("get_kandidatas", id=ILONA["pid"])["balsu_pastaba"])
        self.assertNotIn("deklaruota", seimas)
        notes = self.call("get_kandidatas", id=JONAS["pid"])["kandidatavimai"][0]["deklaruota"]["pastabos"]
        self.assertTrue(any("litais" in note for note in notes) and any("darbo santykiais" in note for note in notes))
        # No result is null, which „ne“ would not be.
        self.assertIsNone(self.call("get_kandidatas", id=ILONA["pid"])["kandidatavimai"][0]["isrinktas"])

    def test_a_familys_income_is_not_passed_for_one_persons(self):
        index = mcp_server.load_index(self.root)
        election = {"id": "x", "kind": "savivaldybiu", "date": "2002-12-22"}
        with unittest.mock.patch.dict(index.election_by_id, x=election):
            for money, own, said in (([None, None, 9.0, None], False, True), ([None, None, 9.0, None], True, False), ([1.0, None, None, None], False, False)):
                with self.subTest(money=money, own=own):
                    notes = mcp_server.money_notes(index, {"id": "x", "m": money, **({"vg": True} if own else {})})
                    self.assertEqual(any("kartu su sutuoktinio" in note for note in notes), said)

    def test_the_largest_donations_stay_whatever_their_column_is_called(self):
        for names in (("amount",), ("amountEur", "amountLt"), ("amountLt",)):
            with self.subTest(names):
                cut: dict[str, str] = {}
                kept = mcp_server.shorten([dict.fromkeys(names, float(i % 200)) for i in range(250)], "aukos", cut)
                self.assertEqual((kept[0][names[0]], kept[-1][names[0]], len(kept)), (199.0, 100.0, 100))
                self.assertEqual(cut, {"aukos": "100 didžiausių iš 250"})

    def test_a_person_by_their_page_and_by_the_id_a_merge_replaced(self):
        for text in (f"https://vrk.example/asmuo/ona-naujoji-{ONA['pid']}", f"{ONA['pid']}/", person_index_files.person_pid("ONA SENOJI|1980-01-02")):
            with self.subTest(text):
                self.assertEqual(self.call("get_kandidatas", id=text)["id"], ONA["pid"])
        self.assertIn("nėra asmens id", self.refusal("get_kandidatas", {"id": "Ona"}))
        self.assertIn("Asmens p000000000000 nėra", self.refusal("get_kandidatas", {"id": "p000000000000"}))

    def test_a_questionnaire(self):
        whole = self.call("get_kandidato_anketa", id=ONA["pid"], rinkimai=COUNCIL)
        self.assertEqual(whole["saltinis"], {"url": "https://www.vrk.lt/ona"})
        self.assertEqual(whole["dalys"]["anketa"], {"einamos-pareigos": "Mokytoja"})
        self.assertEqual(whole["dalys"]["kandidatavimas"], {"isrinktas": True})
        # The page's own copy of the source stays out.
        self.assertNotIn("paslaptis", json.dumps(whole))
        # What does not fit is named, with its size, and comes when asked for.
        self.assertEqual(list(whole["praleistos_dalys"]), ["programa"])
        campaign = "politines-kampanijos-dalyvio-duomenys"
        self.assertEqual(whole["sutrumpinta"], {f"{campaign}[].aukos": "100 didžiausių iš 250", f"{campaign}[].sutartys": "100 pirmų iš 101"})
        self.assertEqual([row["donor"] for row in whole["dalys"][campaign][0]["aukos"]], [f"A{i}" for i in range(249, 149, -1)])
        self.assertEqual([row["rowNumber"] for row in whole["dalys"][campaign][0]["sutartys"]], list(range(100)))
        part = self.call("get_kandidato_anketa", id=ONA["pid"], rinkimai=COUNCIL, dalis="programa")
        self.assertEqual(list(part["dalys"]), ["programa"])
        self.assertEqual(len(part["dalys"]["programa"]["tekstas"]), mcp_server.MAX_TEXT)
        self.assertEqual(part["sutrumpinta"], {"programa.tekstas": "40000 pirmų ženklų iš 40005"})

    def test_a_questionnaire_that_is_not_there(self):
        for args, words in (
            ({"rinkimai": REPEAT}, f"nedalyvavo. Dalyvavo: {COUNCIL}, {SEIMAS}."),
            ({"rinkimai": "../../etc"}, "nedalyvavo"),
            ({"rinkimai": SEIMAS}, "failo serveryje nėra"),
            ({"rinkimai": COUNCIL, "dalis": "../x"}, "Yra: kandidatavimas, anketa, programa, politines-kampanijos-dalyvio-duomenys."),
        ):
            with self.subTest(args):
                self.assertIn(words, self.refusal("get_kandidato_anketa", {"id": ONA["pid"], **args}))

    def test_the_elections(self):
        council, seimas, repeat = self.call("get_rinkimai")["rinkimai"]
        self.assertEqual(council, {
            "id": COUNCIL, "pavadinimas": "2019 m. savivaldybių rinkimai", "data": "2003-03-03", "tipas": "savivaldybių", "kandidatu": 2, "isrinkta": 2,
        })
        # Ilona's result is not known, so nobody elected is not the last word.
        self.assertEqual((seimas["kandidatu"], seimas["isrinkta"], seimas["be_rezultatu"]), (2, 0, 1))
        self.assertEqual((repeat["kadencija"], repeat["pastaba"]), (SEIMAS, "Sąrašų kandidatų čia nėra."))

    def test_wrong_arguments_are_answered_in_words(self):
        for args, words in (
            ({}, "Nurodyk bent vieną"),
            ({"vardas": "·"}, "Nurodyk bent vieną"),
            ({"vardas": None, "page": 2}, "Nurodyk bent vieną"),
            ({"vardas": 5}, "vardas turi būti tekstas"),
            ({"vardas": "a" * 201}, "per ilgas"),
            ({"vardas": "a", "limit": 51}, "limit turi būti nuo 1 iki 50"),
            ({"vardas": "a", "page": 0}, "page turi būti nuo 1"),
            ({"vardas": "a", "page": True}, "page turi būti sveikasis"),
            ({"vardas": "a", "page": 1.5}, "page turi būti sveikasis"),
            ({"vardas": "a", "page": 1e300}, "page turi būti nuo 1"),
            ({"vardas": "a", "isrinkti": "taip"}, "true arba false"),
            ({"vardas": "a", "pareigos": "karalius"}, "pareigos gali būti: Seimo narys"),
            ({"pavarde": "a"}, "Nežinomas parametras: pavarde. Yra: vardas"),
            ({"rinkimai": "2020"}, "Identifikatorius grąžina get_rinkimai"),
            ({"savivaldybe": "Atlantida"}, "Yra: Kauno miesto savivaldybė, Kauno rajono savivaldybė."),
            ({"iskelejas": "„“"}, "iskelejas: parašyk bent vieną žodį"),
            ({"iskelejas": "blogieji"}, "Iškėlėjo „blogieji“ nerasta"),
            ([], "turi būti objektas"),
        ):
            with self.subTest(args):
                self.assertIn(words, self.refusal("search_kandidatai", args))
        self.assertIn("Trūksta parametro: id", self.refusal("get_kandidatas", {}))

    def test_a_fault_of_ours_is_logged_and_not_shown(self):
        def fail(*_):
            raise RuntimeError("vidinė smulkmena")

        log = io.StringIO()
        with unittest.mock.patch.dict(mcp_server.TOOLS["get_rinkimai"], handler=fail), contextlib.redirect_stderr(log):
            self.assertEqual(self.refusal("get_rinkimai", {}), "Serverio klaida. Bandyk vėliau.")
        self.assertIn("vidinė smulkmena", log.getvalue())


    def test_one_tool_works_at_a_time_and_the_rest_are_told(self):
        with unittest.mock.patch.object(mcp_server, "WAIT", 0.01), mcp_server._WORKING:
            self.assertIn("užimtas", self.refusal("get_rinkimai", {}))
        self.call("get_rinkimai")
        # A mistake lets the next one in as well.
        self.refusal("search_kandidatai", {"rinkimai": "nėra"})
        self.call("get_rinkimai")


class IndexTests(unittest.TestCase):
    def test_a_rebuilt_index_is_read_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(mcp_server.ToolError, "Duomenų šiuo metu nėra"):
                mcp_server.load_index(root)
            make_root(root)
            first = mcp_server.load_index(root)
            self.assertIs(mcp_server.load_index(root), first)
            person_index_files.write_index({**INDEX, "people": [ONA]}, root / "dashboard")
            self.assertEqual(mcp_server.load_index(root).names, ["Ona NAUJOJI"])
            # The files of two builds, as while a new index is being written.
            person_index_files.write_index(INDEX, root / "other")
            os.replace(root / "other" / "people-list.json", root / "dashboard" / "people-list.json")
            with self.assertRaisesRegex(mcp_server.ToolError, "kaip tik atnaujinami"):
                mcp_server.load_index(root)

    @unittest.skipUnless((REPO_ROOT / "dashboard" / "people-list.json").is_file(), "needs the built index")
    def test_the_columns_say_what_the_shards_say(self):
        index = mcp_server.load_index(REPO_ROOT)
        keys = ("id", "p", "w", "sv", "r", "wt", "wm", "ap")
        for i in range(0, len(index.names), 997):
            person = index.person(index.pid(i))
            with self.subTest(person["pid"]):
                self.assertEqual((person["n"], person["b"]), (index.names[i], index.births[i] or None))
                self.assertEqual(
                    [index.candidacy(at) for at in range(index.starts[i], index.starts[i + 1])],
                    [{key: e[key] for key in keys if key in e} for e in person["e"]],
                )


def request(method: str, params: dict | None = None, request_id=1) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "method": method, **({"params": params} if params is not None else {})}


def modern(method: str, params: dict | None = None, version: str = mcp_server.MODERN, **headers) -> tuple[dict, dict]:
    """A request of the revision without a handshake, and its headers."""
    meta = {mcp_server.META + "protocolVersion": version, mcp_server.META + "clientCapabilities": {}}
    said = {"MCP-Protocol-Version": version, "Mcp-Method": method}
    if params and "name" in params:
        said["Mcp-Name"] = params["name"]
    said.update(headers)
    return request(method, {**(params or {}), "_meta": meta}), {k: v for k, v in said.items() if v is not None}


class ProtocolTests(McpTestCase):
    def respond(self, message, headers=None):
        body = message if isinstance(message, bytes) else json.dumps(message).encode()
        lower = {k.lower(): v for k, v in (headers or {}).items()}
        return mcp_server.respond(body, lambda name: lower.get(name.lower()), self.root, BASE)

    def test_the_handshake(self):
        for asked, given in (("2025-06-18", "2025-06-18"), ("2025-11-25", "2025-11-25"), ("2024-11-05", "2025-11-25"), (None, "2025-11-25")):
            with self.subTest(asked):
                status, answer = self.respond(request("initialize", {"protocolVersion": asked}), {"MCP-Protocol-Version": asked} if asked else {})
                self.assertEqual((status, answer["id"], answer["result"]["protocolVersion"]), (200, 1, given))
        self.assertEqual(answer["result"]["capabilities"], {"tools": {}})
        self.assertEqual(answer["result"]["serverInfo"]["name"], "viespirkiai-vrk")
        self.assertEqual(self.respond({"jsonrpc": "2.0", "method": "notifications/initialized"}), (202, None))
        self.assertEqual(self.respond(request("ping")), (200, {"jsonrpc": "2.0", "id": 1, "result": {}}))

    def test_a_call_after_a_handshake(self):
        for headers in ({"MCP-Protocol-Version": "2025-06-18"}, {}):
            status, answer = self.respond(request("tools/call", {"name": "get_kandidatas", "arguments": {"id": ONA["pid"]}}, "a-1"), headers)
            self.assertEqual((status, answer["id"], answer["result"]["isError"]), (200, "a-1", False))
            self.assertNotIn("resultType", answer["result"])
        status, answer = self.respond(request("tools/list"), {"MCP-Protocol-Version": "2024-11-05"})
        self.assertEqual((status, answer["error"]["code"]), (400, mcp_server.UNSUPPORTED_VERSION))
        # Older clients take any status but 200 for a broken connection.
        status, answer = self.respond(request("resources/list"))
        self.assertEqual((status, answer["error"]["code"]), (200, mcp_server.METHOD_NOT_FOUND))

    def test_the_revision_without_a_handshake(self):
        status, answer = self.respond(*modern("server/discover"))
        self.assertEqual((status, answer["result"]["supportedVersions"]), (200, [mcp_server.MODERN]))
        status, answer = self.respond(*modern("tools/list"))
        self.assertEqual((answer["result"]["cacheScope"], len(answer["result"]["tools"])), ("public", len(mcp_server.TOOLS)))
        for name in ("get_rinkimai", "=?base64?Z2V0X3JpbmtpbWFp?="):
            status, answer = self.respond(*modern("tools/call", {"name": "get_rinkimai"}, **{"Mcp-Name": name}))
            self.assertEqual((status, answer["result"]["resultType"], answer["result"]["isError"]), (200, "complete", False))
            self.assertEqual(answer["result"]["_meta"][mcp_server.META + "serverInfo"], mcp_server.SERVER_INFO)
        # The handshake is not a part of it.
        for method in ("initialize", "ping", "resources/list"):
            status, answer = self.respond(*modern(method))
            self.assertEqual((status, answer["error"]["code"]), (404, mcp_server.METHOD_NOT_FOUND))

    def test_headers_that_do_not_match_the_body(self):
        call = {"name": "get_rinkimai"}
        mismatch, invalid = mcp_server.HEADER_MISMATCH, mcp_server.INVALID_PARAMS
        cases = [
            (modern("tools/list", **{"MCP-Protocol-Version": None}), mismatch),
            (modern("tools/list", **{"MCP-Protocol-Version": "2025-11-25"}), mismatch),
            (modern("tools/list", **{"Mcp-Method": "tools/call"}), mismatch),
            (modern("tools/list", **{"Mcp-Method": None}), mismatch),
            (modern("tools/call", call, **{"Mcp-Name": "get_kandidatas"}), mismatch),
            (modern("tools/call", call, **{"Mcp-Name": None}), mismatch),
            (modern("tools/call", call, **{"Mcp-Name": "=?base64?%%?="}), mismatch),
            (modern("tools/list", version="2027-01-01"), mcp_server.UNSUPPORTED_VERSION),
            ((request("tools/list"), {"MCP-Protocol-Version": mcp_server.MODERN}), invalid),
            ((request("tools/list", {"_meta": {mcp_server.META + "protocolVersion": mcp_server.MODERN}}), {"MCP-Protocol-Version": mcp_server.MODERN}), invalid),
        ]
        for (message, headers), code in cases:
            with self.subTest(headers):
                status, answer = self.respond(message, headers)
                self.assertEqual((status, answer["error"]["code"], answer["id"]), (400, code, 1))
        self.assertEqual(self.respond(*cases[7][0])[1]["error"]["data"], {"supported": [mcp_server.MODERN, *mcp_server.LEGACY], "requested": "2027-01-01"})

    def test_what_is_not_a_request(self):
        for body, code in (
            (b"", -32700), (b"{", -32700), (b"\xff\xfe", -32700), (b"[" * 100_000, -32700),
            ([], -32600), ([request("ping")], -32600), ({"id": 1, "method": "ping"}, -32600), (request("ping", request_id=None), -32600),
            (request("ping", request_id=True), -32600), ({"jsonrpc": "2.0", "id": 1}, -32600), ({"jsonrpc": "2.0", "id": 1, "method": 5}, -32600),
            ({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": []}, -32602),
            ({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"_meta": 5}}, -32602),
        ):
            with self.subTest(str(body)[:60]):
                status, answer = self.respond(body)
                self.assertEqual((status, answer["error"]["code"]), (400, code))
        for params in ({}, {"name": 5}, {"name": "rm"}):
            status, answer = self.respond(request("tools/call", params))
            self.assertEqual((status, answer["error"]["code"]), (200, -32602))
        # A client's answer to a question nobody asked.
        self.assertEqual(self.respond({"jsonrpc": "2.0", "id": 1, "result": {}}), (202, None))

    def test_every_tool_is_described(self):
        for tool in mcp_server.tool_list():
            with self.subTest(tool["name"]):
                schema = tool["inputSchema"]
                self.assertTrue(tool["description"] and tool["title"] and tool["annotations"]["readOnlyHint"])
                self.assertLessEqual(set(schema.get("required", [])), set(schema["properties"]))
                self.assertFalse(schema["additionalProperties"])
                for name, rule in schema["properties"].items():
                    self.assertTrue(rule["description"], name)
                    self.assertIn(rule["type"], mcp_server._TYPES)
                    self.assertTrue(rule["type"] != "integer" or {"minimum", "maximum"} <= set(rule), name)


class HttpTests(McpTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        (cls.root / "frontend" / "dist" / "mcp").mkdir(parents=True)
        (cls.root / "frontend" / "dist" / "index.html").write_text("<html>puslapis</html>", encoding="utf-8")
        (cls.root / "frontend" / "dist" / "mcp" / "index.html").write_text("<html>kaip prijungti</html>", encoding="utf-8")
        cls.addClassCleanup(os.chdir, os.getcwd())
        os.chdir(cls.root)
        cls.server = serve.make_server(port=0, allow_hosts=["vrk.example"])
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        quiet = contextlib.redirect_stderr(io.StringIO())
        quiet.__enter__()
        cls.addClassCleanup(quiet.__exit__, None, None, None)

    def ask(self, method="POST", path="/mcp", body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            sent = json.dumps(request("tools/list")).encode() if body is None else body
            headers = {"Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in headers.items()}}
            connection.request(method, path, sent if method == "POST" else None, headers)
            response = connection.getresponse()
            return response.status, response.headers, response.read()
        finally:
            connection.close()

    def raw(self, sent: bytes) -> bytes:
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as connection:
            connection.sendall(sent)
            return b"".join(iter(lambda: connection.recv(65536), b""))

    def test_a_post_is_answered(self):
        status, headers, body = self.ask()
        self.assertEqual((status, headers["Content-Type"], headers["Cache-Control"]), (200, "application/json", "no-store"))
        self.assertEqual(len(json.loads(body)["result"]["tools"]), len(mcp_server.TOOLS))
        self.assertEqual(self.ask(path="/mcp/", Content_Type="application/json; charset=utf-8")[0], 200)
        status, headers, body = self.ask(body=json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode())
        self.assertEqual((status, headers["Content-Length"], body), (202, "0", b""))
        # An id that UTF-8 cannot carry comes back as it was sent.
        status, _, body = self.ask(body=b'{"jsonrpc":"2.0","id":"\\ud800","method":"ping"}')
        self.assertEqual((status, json.loads(body)["id"]), (200, "\ud800"))

    def test_the_links_name_the_site_that_was_asked(self):
        call = json.dumps(request("tools/call", {"name": "get_kandidatas", "arguments": {"id": ONA["pid"]}})).encode()
        for host, base in (("vrk.example", "https://vrk.example"), (f"localhost:{self.port}", f"http://localhost:{self.port}")):
            _, _, body = self.ask(body=call, Host=host)
            self.assertEqual(json.loads(json.loads(body)["result"]["content"][0]["text"])["url"], f"{base}/asmuo/{ONA['pid']}")

    def test_a_browser_gets_the_page_about_it(self):
        for method, page in (("GET", "<html>kaip prijungti</html>"), ("HEAD", "")):
            # The address people copy is /mcp, so it does not redirect to /mcp/.
            for path in ("/mcp", "/mcp/", "/mcp?utm=x"):
                for accept in ("text/html,application/xhtml+xml,*/*;q=0.8", "*/*"):
                    status, headers, body = self.ask(method, path, Accept=accept)
                    self.assertEqual((status, headers["Content-Type"], headers["Cache-Control"], body.decode()), (200, "text/html", "no-cache", page))
            # An older client asks for a stream this way, and takes 405 for
            # „there is none“. A page in its place would be read as the stream.
            status, headers, body = self.ask(method, Accept="application/json, text/event-stream")
            self.assertEqual((status, headers["Allow"], body), (405, "GET, POST", b""))

    def test_who_and_what_is_refused(self):
        for asked, status in (
            ({"path": "/"}, 405), ({"path": "/mcp/x"}, 405), ({"path": "/data/"}, 405),
            ({"Host": "evil.example"}, 403),
            ({"Origin": "https://evil.example"}, 403), ({"Origin": "null"}, 403),
            ({"Origin": "http://localhost:6274"}, 200), ({"Host": "vrk.example", "Origin": "https://claude.example"}, 200),
            ({"Content_Type": "text/plain"}, 415), ({"Content_Type": "application/x-www-form-urlencoded"}, 415),
            ({"body": b" " * (serve.MCP_MAX_BODY + 1)}, 413), ({"body": b"{"}, 400),
        ):
            with self.subTest(asked):
                self.assertEqual(self.ask(**asked)[0], status)

    def test_nothing_after_a_body_is_taken_for_a_request(self):
        # See test_a_request_with_a_body_closes_the_connection in
        # test_serve_dashboard.py: behind a proxy it is another visitor's.
        body = json.dumps(request("ping")).encode()
        following = b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n"
        length = b"Content-Length: %d\r\n" % len(body)
        for path, headers, status in (
            (b"/mcp", length, b"200"),
            (b"/", length, b"405"),
            (b"/mcp", b"", b"411"),
            (b"/mcp", length + length, b"411"),
            (b"/mcp", length + b"Transfer-Encoding: chunked\r\n", b"411"),
            (b"/mcp", b"Transfer-Encoding: gzip, chunked\r\n", b"411"),
            (b"/mcp", b"Transfer-Encoding: chunked\r\n" * 2, b"411"),
            (b"/mcp", b"Transfer-Encoding: chunked\r\n", b"400"),
            (b"/mcp", b"Content-Length: +%d\r\n" % len(body), b"411"),
            (b"/mcp", b"Content-Length: -1\r\n", b"411"),
            (b"/mcp", b"not a header\r\n" + length, b"411"),
            (b"/mcp", length.replace(b":", b" :"), b"411"),
        ):
            with self.subTest(path=path, headers=headers):
                answer = self.raw(b"POST " + path + b" HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n" + headers + b"\r\n" + body + following)
                self.assertTrue(answer.startswith(b"HTTP/1.1 " + status + b" "), answer[:80])
                self.assertIn(b"\r\nConnection: close\r\n", answer)
                self.assertEqual(answer.count(b"HTTP/1.1 "), 1)

    def test_a_body_in_chunks(self):
        # The .NET clients send every message this way.
        body = json.dumps(request("ping")).encode()
        following = b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n"

        def chunk(data: bytes, extension: bytes = b"") -> bytes:
            return b"%x%s\r\n%s\r\n" % (len(data), extension, data)

        whole, end = chunk(body), b"0\r\n\r\n"
        half, rest = body[: len(body) // 2], body[len(body) // 2 :]
        for name, sent, status in (
            ("one", whole + end, b"200"),
            ("two, in capitals and with extensions", chunk(half, b";a=b").upper().replace(half.upper(), half) + chunk(rest, b' ;c="d"') + end, b"200"),
            ("bytes one by one", b"".join(chunk(bytes([byte])) for byte in body) + end, b"200"),
            ("trailers", whole + b"0\r\nX-Checksum: 1\r\nX-More: 2\r\n\r\n", b"200"),
            ("nothing", end, b"400"),
            ("a size too small", b"5\r\n" + body + b"\r\n" + end, b"400"),
            ("a size too large", b"%x\r\n" % (len(body) + 1) + body + b"\r\n" + end, b"400"),
            ("a sign", b"+" + whole + end, b"400"),
            ("a prefix", b"0x" + whole + end, b"400"),
            ("no size", b"\r\n" + body + b"\r\n" + end, b"400"),
            ("a bare line feed", whole.replace(b"\r\n", b"\n") + end, b"400"),
            ("trailers without end", whole + b"0\r\n" + b"X: 1\r\n" * 40, b"400"),
            ("as much as fits", chunk(body.ljust(serve.MCP_MAX_BODY)) + end, b"200"),
            ("a byte more", chunk(body.ljust(serve.MCP_MAX_BODY)) + b"1\r\n", b"413"),
            ("a size of gigabytes", b"ffffffff\r\n", b"413"),
        ):
            with self.subTest(name):
                head = b"POST /mcp HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\nTransfer-Encoding: Chunked\r\n\r\n"
                # Bytes the server never reads may reset the connection, and
                # take the answer with it: none follow a refused body.
                answer = self.raw(head + sent + (following if status == b"200" else b""))
                self.assertTrue(answer.startswith(b"HTTP/1.1 " + status + b" "), answer[:80])
                self.assertIn(b"\r\nConnection: close\r\n", answer)
                self.assertEqual(answer.count(b"HTTP/1.1 "), 1)
        old = b"POST /mcp HTTP/1.0\r\nHost: localhost\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n"
        self.assertTrue(self.raw(old + whole + end).startswith(b"HTTP/1.1 411 "))

    def test_a_client_that_asks_before_it_sends_the_body(self):
        body = json.dumps(request("ping")).encode()

        def head(length: int) -> bytes:
            return b"POST /mcp HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\nExpect: 100-continue\r\nContent-Length: %d\r\n\r\n" % length

        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as connection:
            connection.sendall(head(len(body)))
            self.assertEqual(connection.recv(65536), b"HTTP/1.1 100 Continue\r\n\r\n")
            connection.sendall(body)
            self.assertTrue(b"".join(iter(lambda: connection.recv(65536), b"")).startswith(b"HTTP/1.1 200 "))
        # A body that is not wanted is not asked for.
        self.assertTrue(self.raw(head(serve.MCP_MAX_BODY + 1)).startswith(b"HTTP/1.1 413 "))

    def test_a_body_that_never_comes_lets_go(self):
        with unittest.mock.patch.object(serve, "MCP_BODY_TIMEOUT", 0.2):
            began = time.monotonic()
            answer = self.raw(b"POST /mcp HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: 100\r\n\r\n{")
        self.assertEqual(answer, b"")
        self.assertLess(time.monotonic() - began, 5)


if __name__ == "__main__":
    unittest.main()
