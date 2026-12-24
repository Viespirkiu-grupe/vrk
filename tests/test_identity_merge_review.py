"""Unit tests for the identity merge-candidate scorer (issue #96).

The scorer's tiers matter because they route review effort: `strong` pairs
were mergeable nearly on sight, `given-name` pairs are the scorer's known
false-positive shape (a shared middle given name is not a kept surname), and
the extension test marks the pairs that needed no judgement at all. These pin
the tier boundaries on the real shapes from the review.
"""

from __future__ import annotations

import contextlib
import csv
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location(
    "find_identity_merge_candidates",
    REPO_ROOT / "scripts" / "find_identity_merge_candidates.py",
)
review = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(review)


class ScorePairTests(unittest.TestCase):
    def test_a_kept_maiden_name_in_a_double_barrel_is_strong(self):
        self.assertEqual(
            review.score_pair("MORKŪNAITĖ", "MORKŪNAITĖ-MIKULĖNIENĖ"), "strong"
        )

    def test_the_maiden_to_married_stem_rule_is_strong(self):
        self.assertEqual(review.score_pair("KERUCKYTĖ", "KERUCKIENĖ"), "strong")

    def test_a_space_joined_compound_surname_is_strong(self):
        # BRAZIENĖ is the whole surname on one side and the first half of a
        # space-joined compound on the other — a surname token, not a middle
        # name.
        self.assertEqual(review.score_pair("BRAZIENĖ GITELMAN", "BRAZIENĖ"), "strong")

    def test_a_shared_middle_given_name_is_not_strong(self):
        # Raimonda Marija Gasperavičienė / Gerasimovičienė: MARIJA links them,
        # but MARIJA closes neither name and has no surname morphology — it is
        # somebody's second given name. This shape used to score strong and
        # was the old scorer's documented false-positive.
        self.assertEqual(
            review.score_pair("MARIJA GASPERAVIČIENĖ", "MARIJA GERASIMOVIČIENĖ"),
            "given-name",
        )

    def test_unrelated_surnames_are_weak(self):
        self.assertEqual(review.score_pair("PETRAITYTĖ", "KAZLAUSKIENĖ"), "weak")


class DiacriticFoldingTests(unittest.TestCase):
    """A missing macron is not a different surname (issue #141)."""

    def test_a_surname_differing_only_in_diacritics_is_strong(self):
        # Both on birth date 1954-06-06 / 1968-07-25 in the corpus; the old
        # byte-wise comparison scored them `weak` and buried them among 1,404
        # other weak pairs.
        self.assertEqual(review.score_pair("GREBLIAUSKAS", "GRĖBLIAUSKAS"), "strong")
        self.assertEqual(review.score_pair("BARTKUNIENĖ", "BARTKŪNIENĖ"), "strong")

    def test_folding_does_not_make_different_surnames_the_same(self):
        self.assertEqual(review.score_pair("PETRAITIS", "PETRAUSKAS"), "weak")

    def test_fold_strips_diacritics_and_upper_cases(self):
        self.assertEqual(review.fold("Šimonytė"), "SIMONYTE")
        self.assertEqual(review.fold("ŠIMONYTĖ"), review.fold("simonyte"))


class FragmentKeyTests(unittest.TestCase):
    """A key shorter than a birth date, beside the person it belongs to.

    The corpus's 222 `NAME|?` and `NAME|~YYYY` persons come from the
    1996-1999 Seimas archive, which publishes no birth date. 147 of them were
    a second copy of somebody already in the index, and the review could not
    form one of those pairs: it bucketed on the exact birth string and
    skipped a falsy one, so a `~YYYY` bucket could never hold a full-date
    person (issue #141).
    """

    HELD = {"1996-spalio-20-seimo": "1996-10-20", "2020-seimo": "2020-10-11"}

    @staticmethod
    def person(key, name, birth, elections):
        return {
            "k": key,
            "n": name,
            "b": birth,
            "e": [{"id": e, "c": "x"} for e in elections],
        }

    def rows(self, people):
        def pair_row(a, b, score):
            return {"score": score, "name_a": a["n"], "name_b": b["n"], "key_a": a["k"], "key_b": b["k"]}

        return review.fragment_pairs(people, pair_row, self.HELD)

    def test_a_name_only_fragment_pairs_with_its_sole_full_date_bearer(self):
        rows = self.rows([
            self.person("VYTAUTAS LANDSBERGIS|?", "Vytautas Landsbergis", None, ["1996-spalio-20-seimo"]),
            self.person("VYTAUTAS LANDSBERGIS|1932-10-18", "Vytautas LANDSBERGIS", "1932-10-18", ["2020-seimo"]),
        ])
        self.assertEqual([r["score"] for r in rows], ["strong"])

    def test_a_year_only_fragment_needs_the_year_to_agree(self):
        bearer = self.person("EDUARDAS ŠABLINSKAS|1957-10-19", "Eduardas ŠABLINSKAS", "1957-10-19", ["2020-seimo"])
        agrees = self.person("EDUARDAS ŠABLINSKAS|~1957", "Eduardas Šablinskas", "~1957", ["1996-spalio-20-seimo"])
        differs = self.person("EDUARDAS ŠABLINSKAS|~1961", "Eduardas Šablinskas", "~1961", ["1996-spalio-20-seimo"])
        self.assertEqual([r["score"] for r in self.rows([agrees, bearer])], ["strong"])
        self.assertEqual(self.rows([differs, bearer]), [], "a disagreeing year forms no pair")

    def test_several_bearers_of_the_name_is_a_real_ambiguity(self):
        rows = self.rows([
            self.person("JONAS GENYS|?", "Jonas Genys", None, ["1996-spalio-20-seimo"]),
            self.person("JONAS GENYS|1950-01-01", "Jonas GENYS", "1950-01-01", ["2020-seimo"]),
            self.person("JONAS GENYS|1961-02-02", "Jonas Genys", "1961-02-02", ["2020-seimo"]),
        ])
        self.assertEqual(sorted(r["score"] for r in rows), ["given-name", "given-name"])

    def test_one_ballot_settles_it_the_other_way(self):
        # Marija Puč: VRK issued two candidate ids in the 2015 Trakai repeat
        # and published one as a page with no birth date.
        rows = self.rows([
            self.person("MARIJA PUČ|?", "Marija Puč", None, ["1996-spalio-20-seimo"]),
            self.person("MARIJA PUČ|1964-08-13", "Marija PUČ", "1964-08-13", ["1996-spalio-20-seimo"]),
        ])
        self.assertEqual([r["score"] for r in rows], ["same-ballot"])

    def test_a_bearer_who_was_a_minor_is_somebody_else(self):
        # Vytautas Astrauskas: born 1982-09-11 on his 2019 municipal card,
        # 14 years old at the 1996 Seimas election his namesake contested.
        # The only one of the 147 the age check rejected, and the only one
        # whose two birthplaces contradicted.
        rows = self.rows([
            self.person("VYTAUTAS ASTRAUSKAS|?", "Vytautas Astrauskas", None, ["1996-spalio-20-seimo"]),
            self.person("VYTAUTAS ASTRAUSKAS|1982-09-11", "Vytautas ASTRAUSKAS", "1982-09-11", ["2020-seimo"]),
        ])
        self.assertEqual([r["score"] for r in rows], ["impossible"])
        self.assertIn("1996-spalio-20-seimo", rows[0]["note"])

    def test_the_names_are_matched_folded(self):
        rows = self.rows([
            self.person("JOLANTA BARTKUNIENĖ|?", "Jolanta Bartkunienė", None, ["1996-spalio-20-seimo"]),
            self.person("JOLANTA BARTKŪNIENĖ|1968-07-25", "Jolanta Bartkūnienė", "1968-07-25", ["2020-seimo"]),
        ])
        self.assertEqual([r["score"] for r in rows], ["strong"])

    def test_is_fragment_and_birth_year(self):
        self.assertTrue(review.is_fragment({"b": None}))
        self.assertTrue(review.is_fragment({"b": "~1957"}))
        self.assertFalse(review.is_fragment({"b": "1957-10-19"}))
        self.assertIsNone(review.birth_year(None))
        self.assertEqual(review.birth_year("~1957"), "1957")
        self.assertEqual(review.birth_year("1957-10-19"), "1957")


class GivenNameTests(unittest.TestCase):
    """One birth date and one surname, two given names (issue #141).

    The other passes pair only inside an exact first-name match, so 64 such
    pairs were never scored at all — and 21 of them stand in one election,
    which settles those the other way.
    """

    @staticmethod
    def person(name, elections):
        return {"n": name, "e": [{"id": e, "c": "x"} for e in elections]}

    def score(self, first_a, first_b, elections_a=("a",), elections_b=("b",)):
        return review.score_given_names(
            first_a,
            first_b,
            self.person(f"{first_a} X", elections_a),
            self.person(f"{first_b} X", elections_b),
        )

    def test_an_inflection_of_the_same_name_is_strong(self):
        self.assertEqual(self.score("VIKTOR", "VIKTORAS"), "strong")
        self.assertEqual(self.score("VLADIMIR", "VLADIMIRAS"), "strong")

    def test_a_transliteration_is_at_least_worth_review(self):
        for a, b in (("EDUARD", "EDVARD"), ("WALDEMAR", "VALDEMAR"), ("ČESLOVAS", "ČESLAVAS")):
            with self.subTest(f"{a}/{b}"):
                self.assertIn(self.score(a, b), {"strong", "given-name"})

    def test_two_different_names_are_weak(self):
        self.assertEqual(self.score("KAZYS", "JONAS"), "weak")
        self.assertEqual(self.score("EDITA", "HENRIETA"), "weak")

    def test_one_ballot_outranks_every_name_similarity(self):
        # Darjuš and Kšištof Lavrinovič share a birthday and a ballot: twins,
        # not one person. So do 20 other pairs among the 64.
        self.assertEqual(
            self.score("VIKTOR", "VIKTORAS", elections_a=("2016-seimo",), elections_b=("2016-seimo",)),
            "same-ballot",
        )


class ExtensionTests(unittest.TestCase):
    def test_a_hyphenated_married_addition_is_an_extension(self):
        self.assertTrue(
            review.is_extension("Radvilė MORKŪNAITĖ", "Radvilė MORKŪNAITĖ-MIKULĖNIENĖ")
        )

    def test_a_prefixed_maiden_name_is_an_extension(self):
        self.assertTrue(
            review.is_extension("Laima MOGENIENĖ", "Laima VYSKUPAITYTĖ-MOGENIENĖ")
        )

    def test_a_middle_name_on_one_side_only_is_an_extension(self):
        self.assertTrue(
            review.is_extension("Antanas PETUŠKA", "Antanas Juozas Petuška")
        )

    def test_two_different_married_additions_are_not(self):
        self.assertFalse(
            review.is_extension(
                "Edita PUPKEVIČIŪTĖ-BAČĖNĖ", "Edita PUPKEVIČIŪTĖ-KIGUOLĖ"
            )
        )


def person(name, birth, elections, **candidacy):
    """One synthetic person: `elections` are ids, the rest goes on each."""
    return {
        "k": f"{name.upper()}|{birth or '?'}",
        "n": name,
        "b": birth,
        "e": [{"id": e, "c": f"{name}-{birth}", **candidacy} for e in elections],
    }


class RespellTests(unittest.TestCase):
    """Polish and Russian spellings beside the Lithuanian ones."""

    def test_two_spellings_of_one_name_fold_to_one(self):
        for a, b in (
            ("Valdemar GRONOVSKI", "Waldemar GRONOWSKI"),
            ("Tadeuš ANDŽEJEVSKI", "Tadeusz ANDRZEJEWSKI"),
            ("Alina MALOVSKAJA", "Alina MAŁOWSKA"),
            ("Viktor OREŠIN", "Viktoras OREŠINAS"),
            ("Valerij BANKEVIČ", "Valerijus Bankevičius"),
        ):
            with self.subTest(f"{a}/{b}"):
                self.assertEqual(review.respell(a), review.respell(b))

    def test_different_names_stay_apart(self):
        for a, b in (
            ("Jonas PETRAITIS", "Jonas PETRAUSKAS"),
            ("Darius RINKEVIČIUS", "Marius MONKEVIČIUS"),
            ("Birutė DAPKIENĖ", "Birutė KAIRIENĖ"),
        ):
            with self.subTest(f"{a}/{b}"):
                self.assertGreater(review.edit_distance(review.respell(a), review.respell(b)), 2)

    def test_a_short_name_keeps_its_ending(self):
        # -AS is not an ending when nothing would be left of the name.
        self.assertEqual(review.respell("Al AS"), "AL AS")


class LaterPassTests(unittest.TestCase):
    """The passes that respelt names and mistyped dates needed.

    53 pairs of one birth date and one name in two spellings, 25 of one name
    and two dates a digit apart, and the -Ė surnames were either never formed
    or scored `weak`, which prints nothing.
    """

    HELD = {"1996": "1996-10-20", "2007": "2007-02-25", "2019": "2019-03-03", "2023": "2023-03-05"}

    def rows(self, *people, agrees=("birthplace",)):
        def pair_row(a, b, score):
            return {"score": score, "key_a": a["k"], "key_b": b["k"]}

        return review.later_pairs(list(people), pair_row, self.HELD, lambda a, b: list(agrees))

    def scores(self, *people, **kwargs):
        return [row["score"] for row in self.rows(*people, **kwargs)]

    # -- one name in two spellings

    def test_a_name_respelt_in_both_parts_is_found(self):
        a = person("Valdemar GRONOVSKI", "1965-03-04", ["2007", "2019"])
        b = person("Waldemar GRONOWSKI", "1965-03-04", ["2023"])
        self.assertEqual(self.scores(a, b), ["respelled"])
        # Equal once respelt, on one birth date: that needs no second fact.
        self.assertEqual(self.scores(a, b, agrees=()), ["respelled"])

    def test_a_letter_or_two_needs_a_fact_in_common(self):
        a = person("Vytas PRANEVIČIUS", "1940-01-02", ["2007"])
        b = person("Vytas PRANAVIČIUS", "1940-01-02", ["2019"])
        self.assertEqual(self.scores(a, b), ["respelled"])
        self.assertEqual(self.scores(a, b, agrees=()), ["weak"])
        self.assertEqual(self.scores(a, b, agrees=("party",)), ["weak"], "a party is not evidence")

    def test_a_respelt_name_on_another_date_forms_no_pair(self):
        a = person("Valdemar GRONOVSKI", "1965-03-04", ["2007"])
        b = person("Waldemar GRONOWSKI", "1965-03-05", ["2023"])
        self.assertEqual(self.rows(a, b), [])

    def test_one_ballot_makes_two_people_of_any_spelling(self):
        a = person("Tadas GRONOVSKI", "1982-07-17", ["2019"])
        b = person("Tomas GRONOVSKI", "1982-07-17", ["2019"])
        self.assertEqual(self.scores(a, b), ["same-ballot"])

    # -- one name, two dates

    def test_dates_a_slip_apart(self):
        for a, b, slip in (
            ("1958-03-01", "1958-04-01", "one digit"),
            ("1940-01-08", "1941-01-08", "one digit"),
            ("1961-01-12", "1961-01-21", "two digits swapped"),
            ("1983-03-31", "1983-04-01", "a day apart"),
            ("1969-09-30", "1969-10-01", "a day apart"),
        ):
            with self.subTest(f"{a}/{b}"):
                self.assertEqual(review.date_slip(a, b), slip)
                self.assertEqual(review.date_slip(b, a), slip)

    def test_dates_that_are_simply_different(self):
        for a, b in (
            ("1957-05-21", "1957-07-29"),  # two digits, not swapped
            ("1961-02-13", "1961-03-12"),  # swapped, but not neighbours
            ("1971-11-02", "1994-11-02"),  # a father and a son
            ("1958-03-01", "1958-03-01"),
            ("1958-02-30", "1958-03-01"),  # no such day, and two digits off
        ):
            with self.subTest(f"{a}/{b}"):
                self.assertIsNone(review.date_slip(a, b))

    def test_one_name_on_two_close_dates_needs_a_fact_in_common(self):
        a = person("Julius GRĖBLYS", "1958-03-01", ["1996"])
        b = person("Julius GREBLYS", "1958-04-01", ["2007", "2019"])
        rows = self.rows(a, b)
        self.assertEqual([(r["score"], r["note"]) for r in rows], [("near-date", "one digit")])
        self.assertEqual(self.scores(a, b, agrees=()), ["weak"])
        self.assertEqual(self.scores(a, b, agrees=("party",)), ["weak"])

    def test_two_close_dates_on_one_ballot_are_namesakes(self):
        a = person("Petras GRĖBLYS", "1953-10-10", ["2007"])
        b = person("Petras GRĖBLYS", "1953-10-30", ["2007", "2019"])
        self.assertEqual(self.scores(a, b), ["same-ballot"])

    def test_a_minor_at_the_other_halfs_election_is_somebody_else(self):
        a = person("Gintaras GRĖBLYS", "1971-11-02", ["1996"])
        b = person("Gintaras GRĖBLYS", "1981-11-02", ["2019"])
        rows = self.rows(a, b)
        self.assertEqual([(r["score"], r["note"]) for r in rows], [("impossible", "under 18 at 1996")])

    def test_a_key_without_a_full_date_is_left_to_the_fragment_pass(self):
        a = person("Gintaras GRĖBLYS", "~1971", ["1996"])
        b = person("Gintaras GRĖBLYS", "~1972", ["2019"])
        c = person("Gintaras GRĖBLYS", None, ["2007"])
        d = person("Gintaras GRĖBLIS", "~1971", ["2023"])
        self.assertEqual(self.rows(a, b, c, d), [])

    # -- one surname in two endings

    def test_one_stem_in_two_womens_endings(self):
        for a, b in (
            ("Janina BALNIČIŪTĖ", "Janina BALNIČĖ"),
            ("Jelena BALNIONIENĖ", "Jelena BALNIONĖ"),
            ("Regina BALNONAITĖ", "Regina BALNONĖ"),
            ("Vytautė BALNKOVA", "Vytautė BALNKOVIENĖ"),
            ("Ingrida KISELYTĖ-BALNĖ", "Ingrida BALNIENĖ"),
            ("Beata BALNICKAJA", "Beata BALNICKA-KISEL"),
        ):
            with self.subTest(f"{a}/{b}"):
                pair = person(a, "1962-12-27", ["2007"]), person(b, "1962-12-27", ["2019"])
                self.assertEqual(self.scores(*pair, agrees=()), ["married-form"])

    def test_another_stem_another_given_name_or_a_man_is_not(self):
        for a, b in (
            ("Janina BALNIENĖ", "Janina KAIRIENĖ"),
            ("Janina BALNIENĖ", "Regina BALNĖ"),
            ("Jonas BALNYS", "Jonas BALNIENIUS"),
            ("Ona RIENĖ", "Ona RAITĖ"),  # one letter left is no stem
        ):
            with self.subTest(f"{a}/{b}"):
                pair = person(a, "1962-12-27", ["2007"]), person(b, "1962-12-27", ["2019"])
                self.assertNotIn("married-form", self.scores(*pair))


class EvidenceTests(unittest.TestCase):
    """What the two halves say of themselves, from their records."""

    CONCEPTS = {
        "gimimo-vieta": {"paths": {"2007": "anketa.vieta", "2019": "biografija.vieta"}},
        "issilavinimas": {"paths": {"2007": "anketa.mokslas", "2019": "anketa.mokslas"}},
        "sutuoktinio-vardas-pavarde": {"paths": {"2007": "anketa.sutuoktinis", "2019": "anketa.sutuoktinis"}},
        "vaiku-vardai-pavardes": {"paths": {"2007": "anketa.vaikai", "2019": "anketa.vaikai"}},
    }

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.data = Path(holder.name)

    def record(self, someone, election, **normalized):
        folder = self.data / election
        folder.mkdir(exist_ok=True)
        path = folder / f"{someone['e'][0]['c']}-{election}.json"
        path.write_text(json.dumps({"normalized": normalized}, ensure_ascii=False), encoding="utf-8")

    def evidence(self, *people):
        index = {"municipalities": ["Vilniaus miesto", "Trakų rajono"], "people": list(people)}
        return review.Evidence(index, self.CONCEPTS, self.data)

    @staticmethod
    def school(name, year):
        return {"irasai": [{"mokymo-istaigos-pavadinimas": name, "baigimo-metai": year}]}

    def test_the_same_answers_in_other_words_agree(self):
        a = person("Ona KALNĖ", "1970-01-01", ["2007"], sv=1, wp="AB „Senovė“, vadovė", p="lsdp")
        b = person("Ona KALNIENĖ", "1970-01-01", ["2019"], sv=1, wp="Senovė, direktorė", p="lsdp")
        self.record(
            a, "2007",
            anketa={"vieta": "Trakai", "mokslas": self.school("Vilniaus universitetas", "1992"),
                    "sutuoktinis": "Jonas Kalnas", "vaikai": "Eglė, Lukas"},
        )
        self.record(
            b, "2019",
            biografija={"vieta": "Trakų r., Lentvaris"},
            anketa={"mokslas": self.school("Vilniaus valst. universitetas", "1992"),
                    "sutuoktinis": "Jonas", "vaikai": "Lukas ir Eglė Kalnai"},
        )
        evidence = self.evidence(a, b)
        self.assertEqual(evidence.agrees(a, b), list(review.FACTS))
        self.assertEqual(evidence.facts(a)["birthplace"], ["Trakai"])
        self.assertEqual(evidence.facts(a)["education"], ["Vilniaus universitetas 1992"])
        self.assertEqual(evidence.facts(b)["municipality"], ["Trakų rajono"])

    def test_what_everybody_shares_is_not_an_agreement(self):
        a = person("Ona KALNĖ", "1970-01-01", ["2007"], sv=0, p="issikele-pats")
        b = person("Ona KALNIENĖ", "1970-01-01", ["2019"], sv=1, p="issikele-pats")
        self.record(
            a, "2007",
            anketa={"vieta": "Lietuva", "mokslas": self.school("Vilniaus universitetas", "1992"),
                    "vaikai": "Ona Kalnė, Tomas, Rūta"},
        )
        self.record(
            b, "2019",
            biografija={"vieta": "Lietuva"},
            # One year and the word "universitetas"; one common child's name
            # among several; and the family's own surname.
            anketa={"mokslas": self.school("Šiaulių universitetas", "1992"), "vaikai": "Tomas Kalnas, Ugnė Kalnaitė"},
        )
        self.assertEqual(self.evidence(a, b).agrees(a, b), [])

    def test_the_familys_surname_is_not_a_child(self):
        a = person("Petras KALNAS", "1970-01-01", ["2007"])
        b = person("Petras KALNAS", "1970-01-02", ["2019"])
        for mine, theirs, agreed in (
            ("Tomas Kalnas, Ona", "Tomas Kalnas, Rūta", []),
            ("Tomas Kalnas", "Tomas", ["children"]),
        ):
            with self.subTest(f"{mine} / {theirs}"):
                self.record(a, "2007", anketa={"vaikai": mine})
                self.record(b, "2019", anketa={"vaikai": theirs})
                self.assertEqual(self.evidence(a, b).agrees(a, b), agreed)

    def test_two_schools_or_towns_of_one_kind_are_two(self):
        a = person("Juozas KALNAS", "1966-01-01", ["2007"])
        b = person("Juozas KAIRYS", "1966-01-01", ["2019"])
        for mine, theirs in (
            ("A. Kirsnos vid. mokykla", "Alytaus Dzūkijos vidurinė mokykla"),
            ("Varnių profesinė m-kla", "Šiaulių 2-oji profesinė mokykla"),
            ("Kauno technikumas", "Telšių valstybinis technikumas"),
        ):
            with self.subTest(f"{mine} / {theirs}"):
                self.record(a, "2007", anketa={"vieta": "Joniškio mstl.", "mokslas": self.school(mine, "1984")})
                self.record(
                    b, "2019",
                    biografija={"vieta": "Veisiejų mstl., Lazdijų raj. savivaldybė"},
                    anketa={"mokslas": self.school(theirs, "1984")},
                )
                self.assertEqual(self.evidence(a, b).agrees(a, b), [])

    def test_words_beside_or_instead_of_a_name_are_not_the_name(self):
        a = person("Petras KALNAS", "1966-01-01", ["2007"])
        b = person("Petras KAIRYS", "1966-01-01", ["2019"])
        for mine, theirs, agreed in (
            (("Nėra", "Neturiu"), ("Nėra", "Neturiu"), []),
            (("Žmona Rasa", "Sūnus Tomas, sūnus Rokas"), ("Žmona Asta", "Sūnus Tomas, sūnus Jonas"), []),
            (("Žmona Rasa", "Sūnus Vidas"), ("Rasa Kairienė", "Vidas"), ["spouse", "children"]),
            (("R. Kalnienė", "Tomas"), ("J. Kalnienė", "Rokas"), []),
        ):
            with self.subTest(f"{mine} / {theirs}"):
                self.record(a, "2007", anketa={"sutuoktinis": mine[0], "vaikai": mine[1]})
                self.record(b, "2019", anketa={"sutuoktinis": theirs[0], "vaikai": theirs[1]})
                self.assertEqual(self.evidence(a, b).agrees(a, b), agreed)

    def test_a_common_word_names_no_workplace(self):
        crowd = [
            person(f"Žmogus {i}", "1950-01-01", ["2007"], wp="Savivaldybė")
            for i in range(review.RARE_WORKPLACE_WORD + 1)
        ]
        a = person("Ona KALNĖ", "1970-01-01", ["2007"], wp="Savivaldybė")
        b = person("Ona KALNIENĖ", "1970-01-01", ["2019"], wp="Savivaldybė, vedėja")
        self.assertEqual(self.evidence(a, b, *crowd).agrees(a, b), [])
        self.assertEqual(self.evidence(a, b).agrees(a, b), ["workplace"])

    def test_without_the_records_the_index_still_answers(self):
        a = person("Ona KALNĖ", "1970-01-01", ["2007"], sv=1)
        b = person("Ona KALNIENĖ", "1970-01-01", ["2019"], sv=1)
        evidence = self.evidence(a, b)
        self.assertEqual(evidence.agrees(a, b), ["municipality"])
        self.assertEqual(evidence.facts(a)["birthplace"], [])


class ReviewRunTests(unittest.TestCase):
    """The whole run on a synthetic index: what is printed and what is not."""

    ELECTIONS = [{"id": "2007", "date": "2007-02-25"}, {"id": "2019", "date": "2019-03-03"}]

    def run_review(self, people, decisions=()):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        root = Path(holder.name)
        paths = {
            "INDEX_PATH": root,
            "REGISTRY_PATH": root / "elections.json",
            "OVERRIDES_PATH": root / "overrides.json",
            "OUTPUT_PATH": root / "merge-review.csv",
        }
        paths["REGISTRY_PATH"].write_text(json.dumps({"elections": self.ELECTIONS}), encoding="utf-8")
        paths["OVERRIDES_PATH"].write_text(json.dumps({"decisions": list(decisions)}), encoding="utf-8")
        for i, someone in enumerate(people):
            someone["pid"] = f"p{i:012x}"
        index = {"municipalities": ["Vilniaus miesto", "Trakų rajono"], "people": people}
        with (
            mock.patch.multiple(review, **paths),
            mock.patch.object(review, "index_exists", return_value=True),
            mock.patch.object(review, "load_index", return_value=index),
            contextlib.redirect_stdout(io.StringIO()) as printed,
        ):
            self.assertEqual(review.main(), 0)
        with paths["OUTPUT_PATH"].open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle)), printed.getvalue()

    def test_a_pair_the_first_pass_left_weak_is_listed_with_its_evidence(self):
        # One given name, so the first pass forms the pair too, as `weak`.
        a = person("Alina MALOVSKAJA", "1981-09-23", ["2007"], sv=1, w=True)
        b = person("Alina MAŁOWSKA", "1981-09-23", ["2019"], sv=1, w=False)
        rows, printed = self.run_review([a, b])
        self.assertEqual([(r["score"], r["agrees"], r["won_a"], r["won_b"]) for r in rows], [("respelled", "municipality", "2007", "")])
        self.assertEqual(rows[0]["municipality_b"], "Trakų rajono")
        self.assertIn("undecided respelled: 1", printed)
        self.assertIn("p000000000000  1 candidacy 2007, 1 won; municipality: Trakų rajono", printed)
        self.assertIn("undecided strong/given-name: 0", printed)

    def test_a_decided_pair_is_not_listed_again(self):
        a = person("Alina MALOVSKAJA", "1981-09-23", ["2007"], sv=1)
        b = person("Alina MAŁOWSKA", "1981-09-23", ["2019"], sv=1)
        rows, printed = self.run_review([a, b], [{"keys": [b["k"], a["k"]], "decision": "distinct"}])
        self.assertEqual([r["decision"] for r in rows], ["distinct"])
        self.assertIn("undecided respelled: 0", printed)
        self.assertNotIn("<->", printed)

    def test_the_older_scores_are_left_alone(self):
        # Both the #141 pass and the respelling one form this pair.
        a = person("Gžegož KALNYS", "1975-12-19", ["2007"], sv=1)
        b = person("Grzegorz KALNYS", "1975-12-19", ["2019"], sv=1)
        rows, printed = self.run_review([a, b])
        self.assertEqual([r["score"] for r in rows], ["given-name"])
        self.assertIn("undecided strong/given-name: 1", printed)

    def test_one_ballot_settles_a_pair_the_names_alone_call_strong(self):
        for name_a, name_b in (("Rasa BALNYTĖ", "Rasa BALNYTĖ-KAIRIENĖ"), ("Rasa BALNYTĖ", "BALNYTĖ Rasa")):
            for election, score in (("2007", "strong"), ("2019", "same-ballot")):
                with self.subTest(f"{name_a} / {name_b}, {election}"):
                    a = person(name_a, "1984-10-05", [election], sv=1)
                    b = person(name_b, "1984-10-05", ["2019"], sv=1)
                    rows, printed = self.run_review([a, b])
                    self.assertEqual([r["score"] for r in rows], [score])
                    self.assertIn(f"undecided strong/given-name: {int(score == 'strong')}", printed)

    def test_weak_pairs_come_out_by_how_much_agrees(self):
        # A surname changed whole: no name rule sees it, the facts do.
        shared = {"sv": 1, "p": "lsdp", "wp": "UAB „Senovė“"}
        a = person("Rasa BALNYTĖ", "1984-10-05", ["2007"], **shared)
        b = person("Rasa KAIRIENĖ", "1984-10-05", ["2019"], **shared)
        c = person("Asta MIKYTĖ", "1961-01-01", ["2007"], sv=0)
        d = person("Asta ZUBRIENĖ", "1961-01-01", ["2019"], sv=1)
        rows, printed = self.run_review([c, d, a, b])
        self.assertEqual([(r["score"], r["agrees"]) for r in rows], [("weak", "workplace;municipality;party"), ("weak", "")])
        self.assertIn("of which 1 undecided agree on 3 facts or more", printed)
        self.assertNotIn("<->", printed)


if __name__ == "__main__":
    unittest.main()
