"""Which votes may share a line on a person's page (issue #233).

The rules live in frontend/src/lib/votes.js and are run here as the page runs
them, against the real election registry and records of each era's shape.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
VOTES = REPO_ROOT / "frontend" / "src" / "lib" / "votes.js"
NODE = shutil.which("node")

_registry = json.loads((REPO_ROOT / "scraper" / "elections.json").read_text(encoding="utf-8"))
ELECTIONS = _registry["elections"] if isinstance(_registry, dict) else _registry
INDEX = {
    "elections": ELECTIONS,
    "municipalities": ["Vilniaus miesto savivaldybė", "Trakų rajono savivaldybė", "Šilutės rajono savivaldybė"],
    "parties": {
        "a": {"n": "A", "t": "partija"},
        "a-new": {"n": "A nauja", "t": "partija", "pr": ["a"]},
        "a-plus": {"n": "A ir kiti", "t": "koalicija", "nr": ["a", "c"]},
        "b": {"n": "B", "t": "partija"},
    },
}
VILNIUS, TRAKAI, SILUTE = 0, 1, 2
MARCH_2015 = "2015-kovo-1-savivaldybiu"
JUNE_TRAKAI = "2015-birzelio-7-pakartotiniai-sirvintos-trakai"
JUNE_SILUTE = "2015-birzelio-21-pakartotiniai-silutes"
COUNCIL_2011, COUNCIL_2019 = "2011-vasario-27-savivaldybiu", "2019-kovo-3-savivaldybiu-tarybu"
COUNCIL_2023 = "2023-kovo-5-savivaldybiu-tarybu-ir-meru"


def seimas(election, votes, total=1000, party="a"):
    # The list total sits beside the list until 2014 and at the root from 2016.
    root = {"pirmumoBalsai": votes}
    if election < "2016":
        root["daugiamandate"] = {"sarasoBalsai": total}
    else:
        root["sarasoBalsai"] = total
    return [{"id": election, "p": party}, {"kandidatavimas": root}]


def council(election, municipality, votes, total=1000, party="a"):
    return [
        {"id": election, "p": party, "sv": municipality},
        {"kandidatavimas": {"pirmumoBalsai": votes, "tarybosNarys": {"sarasoBalsai": total}}},
    ]


def run(expression: str, **values) -> object:
    script = (
        f"import * as votes from {json.dumps(VOTES.as_uri())};\n"
        f"const index = {json.dumps(INDEX)};\n"
        + "".join(f"const {name} = {json.dumps(value)};\n" for name, value in values.items())
        + f"console.log(JSON.stringify({expression}));"
    )
    out = subprocess.run(
        [NODE, "--input-type=module", "-"], input=script, capture_output=True, text=True, timeout=30
    )
    if out.returncode != 0:
        raise AssertionError(out.stderr.strip())
    return json.loads(out.stdout)


def series(candidacies) -> list:
    return run("votes.voteSeries(candidacies, index)", candidacies=candidacies)


def figures(line) -> list:
    return [(slot["id"], slot["votes"] if slot["votes"] is not None else slot["missing"]) for slot in line["slots"]]


@unittest.skipIf(NODE is None, "node not installed")
class VoteLineTests(unittest.TestCase):
    def test_a_line_needs_two_results(self):
        self.assertEqual(series([seimas("2020-seimo", 5)]), [])
        self.assertEqual(series([seimas("2020-seimo", 5), council(COUNCIL_2019, VILNIUS, 7)]), [])

    def test_the_share_is_of_the_lists_voters_in_every_era(self):
        [line] = series([seimas("2012-seimo", 250), seimas("2016-seimo", 100, total=400)])
        self.assertEqual([slot["share"] for slot in line["slots"]], [25, 25])

    def test_two_municipalities_make_two_lines(self):
        lines = series([
            council(COUNCIL_2011, VILNIUS, 1), council(MARCH_2015, VILNIUS, 2),
            council(COUNCIL_2019, SILUTE, 3), council(COUNCIL_2023, SILUTE, 4),
        ])
        # As many results each: the newest comes first.
        self.assertEqual([line["label"] for line in lines], ["Taryba: Šilutės rajono", "Taryba: Vilniaus miesto"])
        self.assertEqual([slot["share"] for slot in lines[0]["slots"]], [0.3, 0.4])

    def test_the_line_with_the_most_results_comes_first(self):
        lines = series([
            seimas("2004-seimo", 1), seimas("2008-seimo", 2), seimas("2012-seimo", 3),
            council(COUNCIL_2019, VILNIUS, 4), council(COUNCIL_2023, VILNIUS, 5),
        ])
        self.assertEqual([line["label"] for line in lines], ["Seimas", "Taryba: Vilniaus miesto"])

    def test_the_june_2015_repeat_replaces_march(self):
        for municipality, repeat in ((TRAKAI, JUNE_TRAKAI), (SILUTE, JUNE_SILUTE)):
            with self.subTest(repeat):
                [line] = series([
                    council(COUNCIL_2011, municipality, 1), council(MARCH_2015, municipality, 99),
                    council(repeat, municipality, 2), council(COUNCIL_2019, municipality, 3),
                ])
                self.assertEqual(figures(line), [(COUNCIL_2011, 1), (repeat, 2), (COUNCIL_2019, 3)])

    def test_a_void_march_vote_does_not_count_for_who_did_not_stand_again(self):
        [line] = series([
            council(COUNCIL_2011, TRAKAI, 1), council(MARCH_2015, TRAKAI, 99), council(COUNCIL_2019, TRAKAI, 3),
        ])
        self.assertEqual(figures(line), [(COUNCIL_2011, 1), (JUNE_TRAKAI, "absent"), (COUNCIL_2019, 3)])

    def test_the_march_vote_stands_elsewhere(self):
        [line] = series([council(COUNCIL_2011, VILNIUS, 1), council(MARCH_2015, VILNIUS, 2)])
        self.assertEqual(figures(line), [(COUNCIL_2011, 1), (MARCH_2015, 2)])

    def test_1996_and_by_elections_stay_out(self):
        self.assertEqual(series([seimas("1996-spalio-20-seimo", 9000), seimas("2000-seimo", 5)]), [])
        self.assertEqual(series([seimas("2016-seimo", 5), seimas("2018-rugsejo-16-seimo-zanavykai", 6)]), [])

    def test_presidents_use_round_one(self):
        def run_for(election, block):
            return [{"id": election, "cv": 881495}, {"kandidatavimas": block}]

        [line] = series([
            run_for("2002-prezidento", {"turai": [
                {"turas": 2, "balsai": 9, "procentai-nuo-galiojanciu": 60},
                {"turas": 1, "balsai": 4, "procentai-nuo-galiojanciu": 30.5},
            ]}),
            run_for("2004-prezidento", {
                "vienmandatesBalsai": {"isViso": 5, "procentai": 31.2},
                "vienmandatesBalsai2": {"isViso": 8, "procentai": 65.7},
            }),
        ])
        self.assertEqual([(slot["votes"], slot["share"]) for slot in line["slots"]], [(4, 30.5), (5, 31.2)])
        # Before 2024 the pages name no party: nothing says that it changed.
        self.assertEqual([slot["moved"] for slot in line["slots"]], [False, False])

    def test_a_null_is_a_gap_with_its_reason_and_a_zero_a_result(self):
        [line] = series([
            seimas("2000-seimo", 0),
            seimas("2004-seimo", None),
            [{"id": "2008-seimo", "p": "a"}, {"kandidatavimas": {"vienmandatesBalsai": {"isViso": 700}}}],
            [{"id": "2016-seimo", "p": "a"}, {"_error": "HTTP 503"}],
            seimas("2020-seimo", 6),
        ])
        self.assertEqual(figures(line), [
            ("2000-seimo", 0), ("2004-seimo", "unpublished"), ("2008-seimo", "offlist"),
            ("2012-seimo", "absent"), ("2016-seimo", "failed"), ("2020-seimo", 6),
        ])

    def test_standing_in_another_municipality_is_said(self):
        [line] = series([
            council(COUNCIL_2011, VILNIUS, 1), council(JUNE_TRAKAI, TRAKAI, 5), council(COUNCIL_2019, VILNIUS, 3),
        ])
        self.assertEqual(figures(line)[1], (MARCH_2015, "elsewhere"))
        # In another term it is no reason.
        [line] = series([
            council(COUNCIL_2011, VILNIUS, 1), council(COUNCIL_2019, VILNIUS, 3), council(COUNCIL_2023, TRAKAI, 5),
        ])
        self.assertEqual(figures(line)[1], (MARCH_2015, "absent"))

    def test_a_record_that_failed_at_the_end_stays_in_sight(self):
        [line] = series([
            seimas("2012-seimo", 1), seimas("2016-seimo", 2), [{"id": "2024-seimo", "p": "a"}, {"_error": "HTTP 503"}],
        ])
        self.assertEqual(figures(line)[-1], ("2024-seimo", "failed"))

    def test_only_a_switch_from_the_previous_result_is_marked(self):
        parties = ["a", "a-new", "a-plus", "b", "b", None, "a"]
        years = [2000, 2004, 2008, 2012, 2016, 2020, 2024]
        [line] = series([seimas(f"{year}-seimo", year, party=party) for year, party in zip(years, parties)])
        self.assertEqual([slot["year"] for slot in line["slots"] if slot["moved"]], [2012])


@unittest.skipIf(NODE is None, "node not installed")
class VoteWordsTests(unittest.TestCase):
    def _words(self, *candidacies):
        summary, change = run(
            "(() => { const [line] = votes.voteSeries(candidacies, index);"
            " return [votes.voteSummary(line, id => id), votes.voteChange(line.slots)]; })()",
            candidacies=candidacies,
        )
        return summary.replace("\u00a0", " "), change and change.replace("\u00a0", " ")

    def test_the_last_result_and_the_best_one(self):
        summary, change = self._words(
            seimas("2016-seimo", 63558, 183000), seimas("2020-seimo", 3112, 19000, party="b"),
            seimas("2024-seimo", 26879, 115000, party="a"),
        )
        self.assertEqual(
            summary, "2024-seimo: 26 879 (23,4 % sąrašo rinkėjų) · geriausias 2016-seimo: 63 558 (34,7 %)"
        )
        self.assertEqual(change, "Didžiausias pokytis – 2020 m.: −60 446 balsai. Tuomet kandidatavo su kita partija.")

    def test_where_the_last_is_the_best_the_previous_one_stands_beside_it(self):
        summary, change = self._words(seimas("2020-seimo", 1), seimas("2024-seimo", 22, 100000))
        self.assertEqual(
            summary, "2024-seimo: 22 (<0,1 % sąrašo rinkėjų) – geriausias rezultatas · 2020-seimo: 1 (0,1 %)"
        )
        # One step is no "largest" one, and 21 takes the singular.
        self.assertEqual(change, "Pokytis – 2024 m.: +21 balsas.")

    def test_a_record_that_failed_takes_the_claims_away(self):
        summary, change = self._words(
            seimas("2012-seimo", 5), [{"id": "2016-seimo", "p": "a"}, {"_error": "HTTP 503"}], seimas("2020-seimo", 9),
        )
        self.assertEqual(summary, "2020-seimo: 9 (0,9 % sąrašo rinkėjų) · neįkelta: 2016-seimo")
        self.assertIsNone(change)

    def test_unpublished_votes_leave_only_the_best_of_the_published(self):
        summary, _ = self._words(seimas("2000-seimo", 9), seimas("2004-seimo", None), seimas("2008-seimo", 5))
        self.assertEqual(
            summary, "2008-seimo: 5 (0,5 % sąrašo rinkėjų) · geriausias iš paskelbtų 2000-seimo: 9 (0,9 %)")
        # After the last result they stay in sight too.
        candidacies = [seimas("2012-seimo", 5), seimas("2016-seimo", 9), seimas("2020-seimo", None)]
        summary, _ = self._words(*candidacies)
        self.assertEqual(
            summary, "2016-seimo: 9 (0,9 % sąrašo rinkėjų) – geriausias iš paskelbtų · 2012-seimo: 5 (0,5 %)")
        self.assertEqual(figures(series(candidacies)[0])[-1], ("2020-seimo", "unpublished"))

    def test_a_presidents_share_is_of_the_valid_ballots(self):
        def president(election, votes, share):
            return [{"id": election}, {"kandidatavimas": {"vienmandatesBalsai": {"isViso": votes, "procentai": share}}}]

        summary, _ = self._words(president("2019-prezidento", 441396, 31.2), president("2024-prezidento", 400000, 44.3))
        self.assertEqual(
            summary, "2024-prezidento: 400 000 (44,3 % galiojančių balsų) · geriausias 2019-prezidento: 441 396 (31,2 %)"
        )

    def test_no_change_has_no_sentence(self):
        self.assertIsNone(self._words(seimas("2020-seimo", 7), seimas("2024-seimo", 7))[1])


@unittest.skipIf(NODE is None, "node not installed")
class VoteComparisonTests(unittest.TestCase):
    def _compare(self, *people):
        return run("votes.voteComparison(people, index)", people=people)

    def test_a_line_needs_two_people_and_one_result_each_will_do(self):
        self.assertEqual(self._compare(
            ["Ona", [seimas("2016-seimo", 1), seimas("2020-seimo", 2)]], ["Jonas", [council(COUNCIL_2019, VILNIUS, 1)]]), [])
        [line] = self._compare(["Ona", [seimas("2016-seimo", 1)]], ["Jonas", [seimas("2024-seimo", 2)]])
        self.assertEqual([[slot["id"] for slot in who["slots"]] for who in line["series"]],
                         [["2016-seimo", "2020-seimo", "2024-seimo"]] * 2)

    def test_the_first_three_with_a_result_are_drawn(self):
        def who(name, *results):
            return [name, [seimas("2020-seimo", votes) for votes in results]]

        [line] = self._compare(who("A", 1), who("B"), who("C", 2), who("D", 3), who("E", 4))
        self.assertEqual([one["name"] for one in line["series"]], ["A", "C", "D"])
        self.assertEqual((line["withVotes"], line["without"], line["unread"]), (4, ["B"], []))

    def test_who_failed_to_load_is_not_said_to_have_no_votes(self):
        failed = [{"id": "2024-seimo", "p": "a"}, {"_error": "HTTP 503"}]
        [line] = self._compare(
            ["A", [seimas("2020-seimo", 1)]], ["B", [failed]], ["C", [seimas("2020-seimo", 2)]], ["D", []])
        self.assertEqual((line["withVotes"], line["without"], line["unread"]), (2, ["D"], ["B"]))


if __name__ == "__main__":
    unittest.main()
