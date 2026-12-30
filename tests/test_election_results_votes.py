"""Per-candidate votes from the 2007-2015 results trees (issue #99): the
preference pages, the extended district rows, the municipal ranking votes,
and the parse-stage join that writes them into `kandidatavimas`."""

import json
import tempfile
import unittest
from pathlib import Path

from scraper.elections.seimo_2000.results import parse_preference_page as parse_seimo_2000_preference_page
from scraper.elections.seimo_zirmunu_2015.anketa_parser import (
    _apply_results,
    load_results,
)
from scraper.shared.election_results import (
    apply_votes,
    collect_list_votes,
    collect_race_votes,
    parse_list_page_2007,
    parse_list_ranking_page,
    parse_list_totals_page,
    parse_preference_page,
    parse_race_table,
    parse_seimo_district_page,
    votes_lookup,
)

PREFERENCE_HTML = """
<html><body><table>
<tr><td>1</td><td><a href="/statiniai/puslapiai/rinkimai/416_lt/Kandidatai/Kandidatas66814/Kandidato66814Anketa.html">Algirdas BUTKEVIČIUS</a> (V)</td><td>1</td><td>75469</td><td>75469</td></tr>
<tr><td>2</td><td><a href="/statiniai/puslapiai/rinkimai/416_lt/Kandidatai/Kandidatas66815/Kandidato66815Anketa.html">Vilija BLINKEVIČIŪTĖ</a></td><td>5</td><td>59547</td><td>59547</td></tr>
</table></body></html>
"""

# The 2008-form district page: rows link the candidate's anketa, so the id is
# on the row; two percent columns follow the three counts.
DISTRICT_HTML_2008 = """
<html><body>
<font size="5">Šiaulių kaimiškoji (Nr. 45) apygarda</font>
<table>
<tr><td><a href="/400_lt/Kandidatai/Kandidatas22482/Kandidato22482Anketa.html">Edvardas ŽAKARIS</a></td><td>7466</td><td>290</td><td>7756</td><td>50,94%</td><td>48,14%</td><td></td></tr>
<tr><td><a href="/400_lt/Kandidatai/Kandidatas19632/Kandidato19632Anketa.html">Egidijus VAREIKIS</a></td><td>1859</td><td>159</td><td>2018</td><td>13,25%</td><td>12,53%</td><td></td></tr>
</table></body></html>
"""

# The 2012-form district page: rows link the re-issued `rezultatai_sm_kand`
# pages instead, so no id rides the row and the join is by name.
DISTRICT_HTML_2012 = """
<html><body>
<table>
<tr><td><a href="rezultatai_sm_kand123_sav7209_1_1_.html">Irena DEGUTIENĖ</a></td><td>8104</td><td>4284</td><td>12388</td><td>37,95%</td><td>36,61%</td><td></td></tr>
</table></body></html>
"""

RANKING_HTML = """
<html><body><table>
<tr><td>1</td><td><a href="/statiniai/puslapiai/rinkimai/440_lt/Kandidatai/Kandidatas80152/Kandidato80152Anketa.html">Apolinaras NICIUS</a></td><td>1</td><td>1048</td></tr>
<tr><td>2</td><td><a href="/statiniai/puslapiai/rinkimai/440_lt/Kandidatai/Kandidatas80153/Kandidato80153Anketa.html">Albinas KLIMAS</a></td><td>4</td><td>626</td></tr>
</table></body></html>
"""


class ParsePreferencePageTests(unittest.TestCase):
    def test_rows_carry_id_positions_votes_and_rating(self) -> None:
        rows = parse_preference_page(PREFERENCE_HTML, "http://example/pirmumo4136.html")
        self.assertEqual(len(rows), 2)
        self.assertEqual(
            rows[0],
            {
                "vrkCandidateId": "66814",
                "name": "Algirdas BUTKEVIČIUS",
                "porinkiminisNumerisSarase": 1,
                "numerisSarase": 1,
                "pirmumoBalsai": 75469,
                "reitingoBalai": 75469,
            },
        )
        self.assertEqual(rows[1]["numerisSarase"], 5)


class ParseSeimoDistrictPageTests(unittest.TestCase):
    def test_2008_rows_carry_the_anketa_id_and_the_breakdown(self) -> None:
        parsed = parse_seimo_district_page(DISTRICT_HTML_2008)
        self.assertEqual(parsed["number"], 45)
        first = parsed["rows"][0]
        self.assertEqual(first["vrkCandidateId"], "22482")
        self.assertEqual(
            (first["votesPrecinct"], first["votesPostal"], first["votes"]),
            (7466, 290, 7756),
        )
        self.assertEqual(first["percentValid"], 50.94)
        # vieta comes from the totals, not the page's sort variant.
        self.assertEqual([row["vieta"] for row in parsed["rows"]], [1, 2])

    def test_2012_rows_have_no_id_and_join_by_name(self) -> None:
        parsed = parse_seimo_district_page(DISTRICT_HTML_2012)
        row = parsed["rows"][0]
        self.assertIsNone(row["vrkCandidateId"])
        self.assertEqual(row["name"], "Irena DEGUTIENĖ")
        self.assertEqual(row["votes"], 12388)


class ParseListRankingPageTests(unittest.TestCase):
    def test_ranking_rows_carry_the_preference_votes(self) -> None:
        rows = parse_list_ranking_page(RANKING_HTML, "http://example/ranking.html")
        self.assertEqual(
            [(row["rank"], row["vrkCandidateId"], row["preferenceVotes"]) for row in rows],
            [(1, "80152", 1048), (2, "80153", 626)],
        )
        self.assertEqual(rows[1]["preElectionPosition"], 4)

    def test_voided_votes_are_not_a_zero(self) -> None:
        # Two rows of Šilutė, June 2015: a candidate nobody marked, and one
        # whose 510 votes VRK voided (issue #232).
        html = """<table>
        <tr><td>34</td><td><a href="Kandidatas87965/Kandidato87965Anketa.html">Aldona TREČIOKAITIENĖ</a></td><td>34</td><td>0</td></tr>
        <tr><td>-</td><td><a href="Kandidatas88174/Kandidato88174Anketa.html">Darius SOŠČEKA</a></td><td>7</td><td>0</td></tr>
        </table>"""
        rows = parse_list_ranking_page(html, "http://example/ranking.html")
        self.assertEqual([(row["rank"], row["preferenceVotes"]) for row in rows], [(34, 0), (None, None)])


# Telšiai, November 2015: a mayor's race prints the nominator before the counts.
MAYOR_RACE_HTML = """
<table>
<tr><td><a href="rezultatai_sav_kand88320_sav7935_1_1.html">Saulius URBONAS</a></td><td>Lietuvos socialdemokratų partija</td><td>4121</td><td>824</td><td>4945</td><td>39,45%</td><td>39,03%</td></tr>
<tr><td><a href="rezultatai_sav_kand88319_sav7935_1_1.html">Petras KUIZINAS</a></td><td>Darbo partija</td><td>2846</td><td>525</td><td>3371</td><td>26,89%</td><td>26,61%</td></tr>
<tr><td>Iš viso:</td><td>6967</td><td>1349</td><td>8316</td><td>66,34%</td><td>65,64%</td></tr>
</table>
"""
# The president, 2009: no nominator.
PRESIDENT_RACE_HTML = """
<table>
<tr><td><a href="rezultatai_prezidento_kand24900_lietuvoje1_1_.html">Dalia GRYBAUSKAITĖ</a></td><td>851306</td><td>99101</td><td>950407</td><td>69,09%</td><td>68,21%</td></tr>
<tr><td><a href="rezultatai_prezidento_kand24890_lietuvoje1_1_.html">Algirdas BUTKEVIČIUS</a></td><td>146128</td><td>16537</td><td>162665</td><td>11,82%</td><td>11,68%</td></tr>
</table>
"""


class RaceTableTests(unittest.TestCase):
    def test_a_nominator_column_does_not_shift_the_counts(self) -> None:
        race = parse_race_table(MAYOR_RACE_HTML)
        self.assertEqual(race["total"], 8316)
        self.assertEqual(
            race["rows"][0],
            {"name": "Saulius URBONAS", "votesPrecinct": 4121, "votesPostal": 824, "votes": 4945, "percentValid": 39.45, "vieta": 1},
        )
        president = parse_race_table(PRESIDENT_RACE_HTML)
        self.assertEqual([row["votes"] for row in president["rows"]], [950407, 162665])
        self.assertIsNone(president["total"])

    def test_a_row_joins_by_name_and_reports_what_it_cannot_join(self) -> None:
        # The ids on these rows are issued per round, so 88320 is nobody's.
        votes: dict = {}
        field = [{"candidateName": "Saulius URBONAS", "vrkCandidateId": "1"}]
        found = collect_race_votes(votes, parse_race_table(MAYOR_RACE_HTML), field, 1, "http://r1")
        self.assertEqual(set(votes), {"1"})
        self.assertEqual(votes["1"]["vienmandate"][0]["isViso"], 4945)
        self.assertEqual([row["name"] for row in found["unresolved"]], ["Petras KUIZINAS"])
        self.assertEqual(found["mismatches"], [])

    def test_votes_that_do_not_add_up_are_reported(self) -> None:
        race = parse_race_table(MAYOR_RACE_HTML.replace("8316", "8317"))
        found = collect_race_votes({}, race, [], 1, "http://r1")
        self.assertEqual(found["mismatches"], [{"expected": 8317, "found": 8316, "sourceUrl": "http://r1"}])


class ListVotesTests(unittest.TestCase):
    VOTES = {"sarasoBalsai": 3623, "sarasoRezultatuSaltinis": "http://m"}

    def test_the_lists_total_goes_into_the_block_that_names_the_list(self) -> None:
        for block in ("tarybosNarys", "daugiamandate"):
            with self.subTest(block):
                candidacy: dict = {block: {"listPosition": 1}}
                apply_votes(candidacy, self.VOTES)
                self.assertEqual(candidacy, {block: {"listPosition": 1, **self.VOTES}})

    def test_without_such_a_block_it_sits_beside_the_other_votes(self) -> None:
        candidacy: dict = {"isrinktas": False}
        apply_votes(candidacy, self.VOTES)
        self.assertEqual(candidacy, {"isrinktas": False, **self.VOTES})

    def test_a_zero_is_a_count(self) -> None:
        candidacy: dict = {}
        apply_votes(candidacy, {"pirmumoBalsai": 0, "porinkiminisNumerisSarase": 34})
        self.assertEqual(candidacy["pirmumoBalsai"], 0)


# The EP of 2014, one list, and Vilnius in 2007.
LIST_TOTALS_HTML = """
<table>
<tr><td>2</td><td><a href="partijos_balsai_apygardoje5046.html">Tėvynės sąjunga - Lietuvos krikščionys demokratai</a></td><td><a href="partijos_pirmumo_balsai5046.html">pirm.</a></td><td>163087</td><td>36306</td><td>199393</td><td>16.46%</td><td>17,43%</td><td></td><td>2</td></tr>
<tr><td>8</td><td><a href="partijos_balsai_apygardoje5041.html">Liberalų ir centro sąjunga</a></td><td><a href="partijos_pirmumo_balsai5041.html">pirm.</a></td><td>14230</td><td>2697</td><td>16927</td><td>1.40%</td><td>1,48%</td><td></td><td>0</td></tr>
<tr><td>Iš viso:</td><td></td><td>177317</td><td>39003</td><td>216320</td><td>94.46%</td><td>100.00%</td><td></td><td>11</td></tr>
</table>
"""
LIST_2007_HTML = """
<table>
<tr><td>1</td><td><a href="Kandidatas1659/Kandidato1659Anketa.html">PALECKIS ALGIRDAS</a></td><td>10643</td><td>1</td></tr>
<tr><td>2</td><td><a href="Kandidatas1897/Kandidato1897Anketa.html">POŽELA JURAS</a></td><td>6298</td><td>4</td></tr>
<tr><td>18</td><td><a href="Kandidatas12928/Kandidato12928Anketa.html">KLIMAŠAUSKAS ARNOLDAS</a></td><td>-</td><td>13</td></tr>
</table>
"""


class ListPagesTests(unittest.TestCase):
    def test_every_lists_votes_by_its_id(self) -> None:
        page = parse_list_totals_page(LIST_TOTALS_HTML)
        self.assertEqual(page, {"lists": {"5046": 199393, "5041": 16927}, "total": 216320})

    def test_the_2007_page_gives_the_final_place_and_a_dash_is_no_count(self) -> None:
        rows = parse_list_page_2007(LIST_2007_HTML)
        self.assertEqual(
            [(r["vrkCandidateId"], r["rank"], r["preferenceVotes"], r["listPosition"]) for r in rows],
            [("1659", 1, 10643, 1), ("1897", 2, 6298, 4), ("12928", 18, None, 13)],
        )

    def test_a_by_election_has_no_lists_and_reads_no_page(self) -> None:
        # The suite refuses the network, so a fetch here would raise.
        with tempfile.TemporaryDirectory() as tmp:
            votes, stats = collect_list_votes(Path(tmp), "tree", [{"vrkCandidateId": "1"}])
        self.assertEqual((votes, stats["preferencePages"], stats["voteSumMismatches"]), ({}, 0, []))


class BuiltFilesTests(unittest.TestCase):
    """The built files of 2004-2014: every row joined, every sum right."""

    SITEMAPS = Path(__file__).resolve().parents[1] / "sitemaps"

    def _payload(self, election_id: str) -> dict:
        path = self.SITEMAPS / f"{election_id}.results.json"
        if not path.exists():
            self.skipTest(f"{path.name} is not in this checkout")
        return json.loads(path.read_text(encoding="utf-8"))

    def test_every_row_joins_and_the_sums_are_vrks(self) -> None:
        for election_id, field, candidates in (
            ("2004-seimo", "constituencyCandidatesWithVotes", 602),
            ("2005-lapkricio-20-seimo-kedainiai", "candidatesWithVotes", 5),
            ("2008-seimo", "candidatesWithVotes", 1603),
            ("2009-ep", "candidatesWithVotes", 262),
            ("2014-ep", "candidatesWithVotes", 215),
            ("2014-prezidento", "candidatesWithVotes", 7),
        ):
            with self.subTest(election_id):
                stats = self._payload(election_id)["stats"]
                self.assertEqual(stats[field], candidates)
                self.assertEqual(stats["voteSumMismatches"], 0)
                self.assertEqual(stats.get("voteRowsUnresolved", 0), 0)

    def test_no_candidate_has_more_votes_than_their_list(self) -> None:
        for election_id in ("2007-vasario-25-savivaldybiu", "2008-seimo", "2009-ep", "2014-ep"):
            with self.subTest(election_id):
                votes = votes_lookup(self._payload(election_id)["details"]).values()
                on_lists = [v for v in votes if "porinkiminisNumerisSarase" in v]
                self.assertTrue(on_lists)
                self.assertFalse([v for v in on_lists if (v.get("pirmumoBalsai") or 0) > v["sarasoBalsai"]])

    def test_both_rounds_of_the_2014_president(self) -> None:
        votes = self._payload("2014-prezidento")["details"]["votes"].values()
        both = sorted([r["isViso"] for r in v["vienmandate"]] for v in votes if len(v["vienmandate"]) == 2)
        self.assertEqual(both, [[181659, 486214], [612485, 701999]])


class UnrankedListTests(unittest.TestCase):
    ROW = (
        '<table><tr><td>5.</td><td><a href="kandvl.htm-153730.htm">Šileikis Gintaras</a></td>'
        "<td>5.</td><td>{}</td><td>{}</td><td>{}</td></tr></table>"
    )

    def test_a_list_that_asked_not_to_be_ranked_has_no_votes(self) -> None:
        note = "<p>Lietuvos centro sąjungos prašymu jos\n sąrašas nebuvo reitinguojamas.</p>"
        (row,) = parse_seimo_2000_preference_page(note + self.ROW.format(0, 0, 0))
        self.assertEqual(row["rank"], 5)
        self.assertEqual([row[key] for key in ("preferenceVotes", "partyRating", "ratingPoints")], [None] * 3)

    def test_a_ranked_list_keeps_its_figures(self) -> None:
        (row,) = parse_seimo_2000_preference_page(self.ROW.format(10, 2, 20))
        self.assertEqual([row[key] for key in ("preferenceVotes", "partyRating", "ratingPoints")], [10, 2, 20])


class ApplyResultsVotesTests(unittest.TestCase):
    def _results_file(self, tmp: Path) -> Path:
        path = tmp / "x.results.json"
        path.write_text(
            json.dumps(
                {
                    "electionId": "x",
                    "elected": {"66814": {"seat": "daugiamandate", "sourceUrl": "http://e"}},
                    "details": {
                        "votes": {
                            "66814": {
                                "porinkiminisNumerisSarase": 1,
                                "pirmumoBalsai": 75469,
                                "reitingoBalai": 75469,
                                "pirmumoBalsuSaltinis": "http://pref",
                            },
                            "22482": {
                                "vienmandate": [
                                    {
                                        "turas": 1,
                                        "balsadezese": 7466,
                                        "pastu": 290,
                                        "isViso": 7756,
                                        "procentai": 50.94,
                                        "vieta": 1,
                                        "saltinis": "http://d1",
                                    },
                                    {
                                        "turas": 2,
                                        "balsadezese": 9000,
                                        "pastu": 400,
                                        "isViso": 9400,
                                        "procentai": 61.0,
                                        "vieta": 1,
                                        "saltinis": "http://d2",
                                    },
                                ]
                            },
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        return path

    def test_load_results_returns_elected_and_votes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            loaded = load_results(self._results_file(Path(tmp)))
        self.assertEqual(set(loaded), {"elected", "votes"})
        self.assertIn("66814", loaded["elected"])
        self.assertIn("22482", loaded["votes"])

    def test_votes_join_onto_winners_and_losers_alike(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            loaded = load_results(self._results_file(Path(tmp)))

        winner: dict = {}
        _apply_results(winner, {"vrkCandidateId": "66814"}, None, loaded)
        self.assertEqual(winner["kandidatavimas"]["isrinktas"], True)
        self.assertEqual(winner["kandidatavimas"]["pirmumoBalsai"], 75469)
        self.assertEqual(winner["kandidatavimas"]["porinkiminisNumerisSarase"], 1)

        loser: dict = {}
        _apply_results(loser, {"vrkCandidateId": "22482"}, None, loaded)
        candidacy = loser["kandidatavimas"]
        self.assertEqual(candidacy["isrinktas"], False)
        # Two rounds land as the pre-2005-shaped pair of blocks.
        self.assertEqual(candidacy["vienmandatesBalsai"]["isViso"], 7756)
        self.assertEqual(candidacy["vienmandatesBalsai"]["procentai"], 50.94)
        self.assertEqual(candidacy["vienmandatesBalsai2"]["isViso"], 9400)
        self.assertNotIn("pirmumoBalsai", candidacy)

    def test_a_bare_elected_map_still_joins(self) -> None:
        payload: dict = {}
        _apply_results(
            payload,
            {"vrkCandidateId": "9"},
            None,
            {"9": {"seat": "vienmandate", "sourceUrl": "http://e"}},
        )
        self.assertEqual(payload["kandidatavimas"]["isrinktas"], True)


if __name__ == "__main__":
    unittest.main()
