"""Votes of the elections from 2016 on (issue #232): one shared builder, a
results file that says nothing about who was elected, and the join that adds
the votes to a record. The rows are VRK's own, cut down."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scraper.shared import election_results as er

RND1 = er.ResultsRound(1, "1544/1/2150")
RND2 = er.ResultsRound(2, "1544/2/2148")


def mob(race, candidate, precinct, post, total, voters_share, valid_share=None, **extra) -> dict:
    row = {
        "id": candidate,
        "balsadezeje_taip": precinct,
        "pastu_taip": post,
        "viso_taip": total,
        "proc_taip": voters_share,
        "tipas": "V",
        **extra,
    }
    if race:
        row["rpg_id"] = race
    if valid_share is not None:
        row["proc_galiojanciu_taip"] = valid_share
    return row


def race_row(candidate, precinct, post, total, share) -> dict:
    return {
        "kandidatas": "X",
        "rknd_id": candidate,
        "balsadezese": precinct,
        "pastu": post,
        "is_viso": total,
        "proc_nuo_gal_biul": share,
        "proc_nuo_dal_rinkeju": "1",
    }


def ballots(race, valid, reported="8") -> dict:
    return {"rpg_id": race, "apylinkiu_pateike_sk": reported, "galiojanciu": valid}


def overview(*races, total="0") -> dict:
    # The last row of the real file is the total and has no rpg_id.
    return {"bendraInfo": {"galiojanciu": total}, "biuleteniai": [*races, {"galiojanciu": total}]}


LIST_PAGE = """
<table class="partydata">
<tr><th>Porinkiminis nr sąraše</th><th>Vardas, pavardė</th><th>Priešrinkiminis nr sąraše</th><th>Pirmumo balsai</th><th>Reitingo balai</th></tr>
<tr><td>1</td><td><a href="?srcUrl=/rinkimai/1544/rnk1870/kandidatai/KandidatasAnketa_rkndId-2437259.html">VILIJA BLINKEVIČIŪTĖ</a></td><td>1</td><td>91526</td><td>99999</td></tr>
<tr><td>2</td><td><a href="?srcUrl=/rinkimai/1544/rnk1870/kandidatai/KandidatasAnketa_rkndId-2437189.html">GINTAUTAS PALUCKAS</a> (V)</td><td>2</td><td>58827</td><td>58827</td></tr>
{last}
</table>
"""


class PagesTest(unittest.TestCase):
    """Serves result pages from a dict; a page not in it fails the test."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.pages: dict[str, str] = {}
        patched = mock.patch.object(er, "fetch_page", lambda _dir, url: self.pages[url])
        patched.start()
        self.addCleanup(patched.stop)
        self.collection = er.VoteCollection(self.tmp)

    def serve(self, results_round: er.ResultsRound, name: str, data) -> None:
        text = data if isinstance(data, str) else json.dumps({"header": {}, "data": data})
        self.pages[results_round.url(name)] = text

    def rounds_of(self, candidate: str) -> list[dict]:
        return self.collection.votes[candidate]["vienmandate"]


class RaceTests(PagesTest):
    def test_the_share_is_of_valid_ballots_and_never_of_voters(self) -> None:
        self.serve(RND1, "rezultataiVienmVrt.json", overview(ballots("7", "1000")))
        self.serve(
            RND1,
            "mobRezultVrt.json",
            [
                mob("7", "1", "500", "100", "600", "55.5", "60"),
                mob("7", "2", "300", "100", "400", "37"),
                {"id": "34666", "viso_taip": "9", "tipas": "D"},
            ],
        )
        er.read_races(self.collection, RND1)
        self.assertEqual(
            self.rounds_of("1"),
            [
                {
                    "turas": 1,
                    "balsadezese": 500,
                    "pastu": 100,
                    "isViso": 600,
                    "procentai": 60.0,
                    "vieta": 1,
                    "saltinis": RND1.url("mobRezultVrt.json"),
                }
            ],
        )
        self.assertEqual((self.rounds_of("2")[0]["procentai"], self.rounds_of("2")[0]["vieta"]), (40.0, 2))
        self.assertNotIn("34666", self.collection.votes)
        self.assertEqual(self.collection.mismatches, [])

    def test_a_race_named_only_in_the_detail_is_found(self) -> None:
        # 2020 and 2024 leave `rpg_id` off the row itself.
        self.serve(RND1, "rezultataiVienmVrt.json", overview(ballots("24284", "318")))
        row = mob(None, "2435943", "248", "70", "318", "1.95", "2.05", detalizacija=[{"rpg_id": "24284"}])
        self.serve(RND1, "mobRezultVrt.json", [row])
        er.read_races(self.collection, RND1)
        self.assertEqual(self.rounds_of("2435943")[0]["isViso"], 318)

    def test_a_president_takes_the_national_row_once(self) -> None:
        detail = [
            {"rpg_id": "23638", "viso_taip": "1361"},
            {"rpg_id": "23692", "viso_taip": "580"},
        ]
        self.serve(
            RND1,
            "rezultataiVienmVrt.json",
            overview(ballots("23638", "9000"), ballots("23692", "9178"), total="921585"),
        )
        self.serve(
            RND1,
            "mobRezultVrt.json",
            [
                mob(None, "2435326", "495505", "137306", "632811", "43.95", detalizacija=detail),
                mob(None, "2435330", "200000", "88774", "288774", "20.05", detalizacija=detail),
            ],
        )
        er.read_races(self.collection, RND1)
        self.assertEqual(self.collection.races, 1)
        (row,) = self.rounds_of("2435326")
        self.assertEqual((row["isViso"], row["procentai"], row["vieta"]), (632811, 68.67, 1))
        self.assertEqual(self.collection.mismatches, [])

    def test_a_first_round_without_rows_is_read_race_by_race(self) -> None:
        self.serve(RND1, "rezultataiVienmVrt.json", overview(ballots("19156", "7573")))
        self.serve(RND1, "mobRezultVrt.json", [])
        rows = [race_row("1106692", "5241", "763", "6004", "79.28"), race_row("1200001", "1338", "231", "1569", "20.72")]
        self.serve(
            RND1,
            "rezultataiVienmRpg19156.json",
            {"balsai": [*rows, {"kandidatas": "Iš viso: ", "is_viso": "7573"}], "biuleteniai": []},
        )
        er.read_races(self.collection, RND1)
        self.assertEqual(sorted(self.collection.votes), ["1106692", "1200001"])
        self.assertEqual(self.rounds_of("1200001")[0]["procentai"], 20.72)

    def test_the_first_round_of_2016_reads_the_other_file(self) -> None:
        # rezultataiVienmRpg<id>.json exists in that folder and holds the
        # second round; asking for it is a KeyError here.
        first = er.VOTES_ONLY_ELECTIONS["2016-seimo"].rounds[0]
        self.serve(first, "rezultataiVienmVrt.json", overview(ballots("18756", "1599")))
        self.serve(first, "mobRezultVrt.json", [{"id": "26088", "viso_taip": "42", "tipas": "D"}])
        self.serve(
            first,
            "mobRezultRpg18756.json",
            [
                {"rpg_id": "18756", "id": "26088", "viso_taip": "42", "tipas": "D"},
                mob("18756", "1104548", "465", "281", "746", "2.6"),
                mob("18756", "1102996", "758", "95", "853", "2.97"),
            ],
        )
        er.read_races(self.collection, first)
        self.assertEqual(sorted(self.collection.votes), ["1102996", "1104548"])
        self.assertEqual(self.rounds_of("1102996")[0]["procentai"], 53.35)

    def test_a_race_no_precinct_reported_has_no_votes(self) -> None:
        # Jonava, 2025. A real zero in a race that was held stays a zero.
        self.serve(RND1, "rezultataiVienmVrt.json", overview(ballots("24484", "0", "0"), ballots("24486", "5")))
        self.serve(RND1, "mobRezultVrt.json", [])
        self.serve(RND1, "rezultataiVienmRpg24484.json", {"balsai": [race_row("2437787", "0", "0", "0", "0")]})
        self.serve(
            RND1,
            "rezultataiVienmRpg24486.json",
            {"balsai": [race_row("1", "5", "0", "5", "100"), race_row("2", "0", "0", "0", "0")]},
        )
        er.read_races(self.collection, RND1)
        self.assertNotIn("2437787", self.collection.votes)
        self.assertEqual(self.collection.not_held[0]["candidates"], ["2437787"])
        self.assertEqual(self.rounds_of("2")[0]["isViso"], 0)

    def _runoff_of_naujamiestis(self, own_total: str) -> None:
        self.serve(RND2, "rezultataiVienmVrt.json", overview(ballots("18756", "20289")))
        self.serve(
            RND2,
            "mobRezultVrt.json",
            [mob("18756", "1103498", "3599", "2902", "6501", "31.1"), mob("18756", "1104062", "7254", "6535", "13789", "65.97")],
        )
        self.serve(
            RND2,
            "rezultataiVienmRpg18756.json",
            {
                "balsai": [
                    race_row("1104062", "7254", "6534", own_total, "67.96"),
                    race_row("1103498", "3599", "2902", "6501", "32.04"),
                ]
            },
        )
        er.read_races(self.collection, RND2)

    def test_the_races_own_file_wins_when_only_it_adds_up(self) -> None:
        self._runoff_of_naujamiestis("13788")
        self.assertEqual(self.rounds_of("1104062")[0]["isViso"], 13788)
        self.assertEqual(self.rounds_of("1104062")[0]["saltinis"], RND2.url("rezultataiVienmRpg18756.json"))
        self.assertEqual(self.collection.mismatches, [])

    def test_a_difference_in_both_files_is_reported_and_not_patched(self) -> None:
        self._runoff_of_naujamiestis("13789")
        self.assertEqual(self.rounds_of("1104062")[0]["isViso"], 13789)
        (found,) = self.collection.mismatches
        self.assertEqual((found["expected"], found["found"]), (20289, 20290))

    def test_a_race_without_rows_is_an_error(self) -> None:
        self.serve(RND2, "rezultataiVienmVrt.json", overview(ballots("7", "10"), ballots("8", "10")))
        self.serve(RND2, "mobRezultVrt.json", [mob("7", "1", "10", "0", "10", "99")])
        with self.assertRaisesRegex(ValueError, "not the races of the round"):
            er.read_races(self.collection, RND2)

    def test_a_tie_shares_a_place(self) -> None:
        rows = [{"id": i, "balsadezese": n, "pastu": 0, "isViso": n, "procentai": None} for i, n in (("1", 5), ("2", 5), ("3", 1))]
        self.collection.add_race(1, rows, 11, "u")
        self.assertEqual([self.rounds_of(i)[0]["vieta"] for i in "123"], [1, 1, 3])


class ListTests(PagesTest):
    def test_preference_votes_are_not_the_points(self) -> None:
        for last, printed in (
            ("<tr><td>Iš viso</td><td></td><td></td><td>150353</td><td>158826</td></tr>", 150353),
            ("<tr><td></td><td>Iš viso</td><td></td><td>150353</td><td>158826</td></tr>", 150353),
            ("", None),  # 2016 prints no sum
        ):
            with self.subTest(last):
                rows, total = er.parse_preference_votes_page(LIST_PAGE.format(last=last))
                self.assertEqual(rows, [{"id": "2437259", "votes": 91526}, {"id": "2437189", "votes": 58827}])
                self.assertEqual(total, printed)

    def test_each_candidate_gets_the_lists_total(self) -> None:
        self.serve(
            RND1,
            "rezultataiDaugmVrt.json",
            {"balsai": [{"rorg_id": "34666", "partija": "3. LSDP", "is_viso": "240503"}, {"is_viso": "240503"}]},
        )
        self.serve(RND1, "lt/rezultataiDaugmPartPirmVrt_rorgId-34666.html", LIST_PAGE.format(last=""))
        er.read_lists(self.collection, RND1, "rezultataiDaugmPartPirmVrt")
        self.assertEqual(
            self.collection.votes["2437259"],
            {
                "pirmumoBalsai": 91526,
                "pirmumoBalsuSaltinis": RND1.url("lt/rezultataiDaugmPartPirmVrt_rorgId-34666.html"),
                "sarasoBalsai": 240503,
                "sarasoRezultatuSaltinis": RND1.url("rezultataiDaugmVrt.json"),
            },
        )
        self.assertEqual(self.collection.mismatches, [])

    def test_more_preference_votes_than_the_list_has_is_reported(self) -> None:
        self.collection.add_list([{"id": "1", "votes": 11}], None, 10, "page", "lists")
        self.assertEqual(self.collection.mismatches[0]["what"], "preference-votes-over-list-total")


MUNICIPALITY_PAGE = """
<table class="partydata"><tr><td>Apylinkių skaičius – 22 Pagal gautus iš apylinkių duomenis:</td></tr></table>
<table class="partydata">
<tr><th>Rinkimų Nr</th><th>Kandidatų sąrašo pavadinimas</th><th>Pirmumo balsai</th><th>Paduotų balsų skaičius</th></tr>
<tr><td>10</td><td><a href="rezultataiSavPartBalsaiApg_rpgId-19876_rorgId-28594.html">Lietuvos Respublikos liberalų sąjūdis</a></td>
<td><a href="rezultataiSavPartPirmBalsaiApg_rpgId-19876_rorgId-28594.html">pirm.</a> (<a href="#">csv</a>)</td><td>1032</td><td>251</td><td>1283</td><td>16,40</td><td>71,24</td><td>4</td></tr>
<tr><td>9</td><td><a href="rezultataiSavPartBalsaiApg_rpgId-19876_rorgId-28196.html">„Už Zarasų krašto ateitį!“</a></td>
<td><a href="rezultataiSavPartPirmBalsaiApg_rpgId-19876_rorgId-28196.html">pirm.</a> (<a href="#">csv</a>)</td><td>404</td><td>121</td><td>525</td><td>6,71</td><td>69,14</td><td>1</td></tr>
<tr><td></td><td></td><td>Iš viso:</td><td>1436</td><td>372</td><td>1808</td><td>95,22</td><td>66,04</td><td>20</td></tr>
</table>
<table class="partydata">
<tr><th>Kandidatas</th><th>Iškėlė</th><th>Paduotų balsų skaičius</th></tr>
<tr><td><a href="rezultataiVienmKandRpg_rpgId-19876_rkndId-2406786_rus-A.html">Nikolajus GUSEVAS</a></td><td>LSDP</td><td>1306</td><td>481</td><td>1787</td><td>53,44</td><td>52,01</td></tr>
<tr><td><a href="rezultataiVienmKandRpg_rpgId-19876_rkndId-2406876_rus-A.html">Kęstutis STANKEVIČIUS</a></td><td>LRLS</td><td>1241</td><td>316</td><td>1557</td><td>46,56</td><td>45,32</td></tr>
<tr><td></td><td>Iš viso:</td><td>2547</td><td>797</td><td>3344</td><td>100,00</td><td>97,38</td></tr>
</table>
"""


def council_list_page(list_votes: int, *rows: tuple[str, int]) -> str:
    body = "".join(
        f'<tr><td>1</td><td><a href="?srcUrl=/rinkimai/864/rnk1144/kandidatai/savKandidatasAnketa_rkndId-{i}.html">X</a></td>'
        f"<td>2</td><td>{votes}</td><td>0</td></tr>"
        for i, votes in rows
    )
    # In 2023 the line above the table is a "partydata" table as well, and
    # the "Rinkimų reitingas" beside the votes is 0 where the votes are not.
    return f"""
<table class="partydata"><tr><td>Sąrašo gauti balsai: {list_votes} Biuletenių su pirmumo balsais: 520</td></tr></table>
<table class="partydata">
<tr><th>Porinkiminis Nr. sąraše</th><th>Vardas, pavardė</th><th>Priešrinkiminis Nr. sąraše</th><th>Pirmumo balsai</th><th>Rinkimų reitingas</th></tr>
{body}<tr><td>Iš viso:</td><td></td><td></td><td>{sum(votes for _, votes in rows)}</td><td>0</td></tr>
</table>"""


class CouncilTests(PagesTest):
    """2019 and 2023: one page per municipality, one per list in it."""

    ELECTION = er.VOTES_ONLY_ELECTIONS["2019-kovo-3-savivaldybiu-tarybu"]

    def _read(self, own_total: int = 1283, country: str = "1808") -> None:
        first, second = self.ELECTION.rounds
        page = "lt/rezultataiSavPartPirmBalsaiApg_rpgId-19876_rorgId-{}.html"
        self.serve(
            first,
            "rezultataiVienmVrt.json",
            {
                "bendraInfo": {"galiojanciu": "3344", "galiojanciu_d": country},
                "biuleteniai": [ballots("19876", "3344"), {"galiojanciu": "3344"}],
            },
        )
        self.serve(first, "lt/rezultataiTarNariaiMeraiSavivaldybeje_rpgId-19876.html", MUNICIPALITY_PAGE)
        self.serve(first, page.format("28594"), council_list_page(own_total, ("2406876", 700), ("5", 0)))
        self.serve(first, page.format("28196"), council_list_page(525, ("6", 300)))
        self.serve(second, "rezultataiVienmVrt.json", overview(ballots("19876", "6861")))
        self.serve(
            second,
            "mobRezultVrt.json",
            [mob("19876", "2406786", "2487", "1022", "3509", "50.42"), mob("19876", "2406876", "2445", "907", "3352", "48.16")],
        )
        er.read_election_votes(self.collection, self.ELECTION)

    def test_a_candidate_for_both_offices_has_both_kinds_of_votes(self) -> None:
        self._read()
        both = self.collection.votes["2406876"]
        self.assertEqual((both["pirmumoBalsai"], both["sarasoBalsai"]), (700, 1283))
        self.assertEqual([(r["turas"], r["isViso"], r["vieta"]) for r in both["vienmandate"]], [(1, 1557, 2), (2, 3352, 2)])
        # Printed in round one, computed in round two: both of valid ballots.
        self.assertEqual([r["procentai"] for r in both["vienmandate"]], [46.56, 48.86])
        self.assertTrue(both["sarasoRezultatuSaltinis"].endswith("Savivaldybeje_rpgId-19876.html"))
        self.assertTrue(both["pirmumoBalsuSaltinis"].endswith("_rpgId-19876_rorgId-28594.html"))
        # Nobody voted for this one: a zero, not an absence.
        self.assertEqual(self.collection.votes["5"]["pirmumoBalsai"], 0)
        self.assertEqual((self.collection.lists, self.collection.races, self.collection.mismatches), (2, 2, []))

    def test_a_candidate_struck_off_after_the_vote_has_no_votes(self) -> None:
        # Raseiniai, 2019: "302 pirmumo balsai pripažinti negaliojančiais".
        # The row has no final place and a 0, which nobody counted.
        page = council_list_page(1190, ("2410999", 145)).replace(
            "<tr><td>Iš viso:",
            '<tr><td></td><td><a href="?srcUrl=/x/savKandidatasAnketa_rkndId-2410995.html">Gytis ŠULINSKAS</a>'
            " (Išbraukimo priežastis: Dėl šiurkščių rinkimų įstatymo pažeidimų)</td><td>5</td><td>0</td><td>0</td></tr>"
            "<tr><td>Iš viso:",
        )
        rows, total = er.parse_preference_votes_page(page)
        self.assertEqual((rows, total), ([{"id": "2410999", "votes": 145}, {"id": "2410995", "votes": None}], 145))
        self.collection.add_list(rows, total, 1190, "page", "lists")
        self.assertEqual(self.collection.mismatches, [])
        block: dict = {"tarybosNarys": {}}
        er.apply_votes(block, self.collection.votes["2410995"])
        self.assertNotIn("pirmumoBalsai", block)
        self.assertEqual((block["pirmumoBalsuSaltinis"], block["tarybosNarys"]["sarasoBalsai"]), ("page", 1190))

    def test_every_total_vrk_prints_is_checked(self) -> None:
        self._read(own_total=1284, country="1809")
        self.assertEqual(
            [found["what"] for found in self.collection.mismatches],
            ["list-votes-vs-its-own-page", "list-votes-vs-valid-ballots"],
        )


class VotesOnlyFileTests(PagesTest):
    VOTES = {"votes": {"5": {"pirmumoBalsai": 1}}}

    def test_the_file_never_answers_who_was_elected(self) -> None:
        path = self.tmp / "x.results.json"
        er.write_results(path, "x", {}, {}, [], self.VOTES, votes_only=True)
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertIs(payload["votesOnly"], True)
        self.assertIsNone(er.load_results_lookup(path))
        self.assertEqual(er.load_votes(path), self.VOTES["votes"])

    def test_a_votes_only_file_needs_votes_and_no_winner(self) -> None:
        path = self.tmp / "x.results.json"
        for elected, details, nobody in (
            ({}, {}, False),
            ({}, {"votes": {}}, False),
            ({"5": {"seat": "meras"}}, self.VOTES, False),
            ({}, self.VOTES, True),
        ):
            with self.subTest(elected=elected, details=details, nobody=nobody), self.assertRaises(ValueError):
                er.write_results(path, "x", elected, {}, [], details, votes_only=True, nobody_elected=nobody)
        self.assertFalse(path.exists())

    def test_the_other_kind_of_file_is_refused_as_votes(self) -> None:
        path = self.tmp / "x.results.json"
        er.write_results(path, "x", {"5": {"seat": "meras"}}, {}, [])
        with self.assertRaisesRegex(ValueError, "not a votes-only"):
            er.load_votes(path)
        self.assertEqual(er.load_votes(self.tmp / "absent.json"), {})

    def test_the_builder_joins_on_rknd_id_and_names_who_is_left_out(self) -> None:
        address = "https://www.vrk.lt/x/KandidatasAnketa_rkndId-{}.html"
        sitemap = self.tmp / "s.json"
        sitemap.write_text(
            json.dumps(
                {
                    "entries": [
                        {"candidateName": "A", "candidateId": "a", "url": address.format(1)},
                        {"candidateName": "B", "candidateId": "b", "url": address.format(2), "candidateNote": "išbraukta"},
                    ]
                }
            ),
            encoding="utf-8",
        )

        def reader(collection, _election) -> None:
            collection.add_race(1, [{"id": "1", "balsadezese": 3, "pastu": 0, "isViso": 3, "procentai": None}], 3, "u")
            collection.add_list([{"id": "9", "votes": 1}], None, 2, "p", "l")

        with mock.patch.object(er, "read_election_votes", reader):
            path, stats = er.build_votes_only_results("2024-seimo", sitemap, self.tmp, self.tmp / "o.json")
        details = json.loads(path.read_text(encoding="utf-8"))["details"]
        self.assertEqual(stats["candidatesWithVotes"], 2)
        self.assertEqual(details["votesUnresolved"], ["9"])
        self.assertEqual(details["withoutVotes"], [{"vrkCandidateId": "2", "candidateId": "b", "note": "išbraukta"}])


class JoinTests(unittest.TestCase):
    URL = "https://www.vrk.lt/statiniai/puslapiai/rinkimai/1/rnk2/kandidatai/KandidatasAnketa_rkndId-5.html"

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        votes = {
            "5": {
                "sarasoBalsai": 10,
                "pirmumoBalsai": 0,
                "vienmandate": [{"turas": 1, "isViso": 7, "vieta": 1}, {"turas": 2, "isViso": 9, "vieta": 2}],
            }
        }
        er.write_results(Path("sitemaps/x.results.json"), "x", {}, {}, [], {"votes": votes}, votes_only=True)

    def test_the_note_decides_the_outcome_and_the_file_adds_the_votes(self) -> None:
        for note, outcome in (
            ("Išrinktas pagal sąrašą", {"isrinktas": True, "isrinktasKaip": "daugiamandate"}),
            (None, {"isrinktas": False}),
        ):
            with self.subTest(note):
                block = er.candidacy_from_elected_note(note, "x", self.URL)
                self.assertEqual({k: v for k, v in block.items() if k.startswith("isrinktas")}, outcome)
                self.assertEqual((block["pirmumoBalsai"], block["sarasoBalsai"]), (0, 10))
                self.assertEqual((block["vienmandatesBalsai"]["isViso"], block["vienmandatesBalsai2"]["isViso"]), (7, 9))

    def test_without_a_file_or_a_row_the_block_is_the_note_alone(self) -> None:
        for election, url in (("absent", self.URL), ("x", self.URL.replace("-5.", "-6.")), ("x", None)):
            with self.subTest(election=election, url=url):
                self.assertEqual(er.candidacy_from_elected_note("", election, url), {"isrinktas": False})

    def test_a_councils_list_total_goes_inside_the_council_block(self) -> None:
        block = {"tarybosNarys": {"listPosition": 1}, "isrinktas": False}
        er.apply_votes(block, er.votes_for_candidate("x", self.URL))
        self.assertEqual(block["tarybosNarys"]["sarasoBalsai"], 10)
        self.assertNotIn("sarasoBalsai", block)


class CachePathTests(unittest.TestCase):
    def test_the_two_rounds_do_not_share_a_file(self) -> None:
        paths = {er.page_path(Path("r"), r.url("mobRezultVrt.json")).name for r in (RND1, RND2)}
        self.assertEqual(paths, {"1544_1_2150__mobRezultVrt.json", "1544_2_2148__mobRezultVrt.json"})

    def test_the_older_trees_keep_their_names(self) -> None:
        url = "https://www.vrk.lt/statiniai/puslapiai/2012_seimo_rinkimai/output_lt/a/b.html"
        self.assertEqual(er.page_path(Path("r"), url).name, "a__b.html")


if __name__ == "__main__":
    unittest.main()
