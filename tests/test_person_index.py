"""Unit tests for the cross-election person index builder.

The builder groups candidacies into persons by normalized name + birth date —
measured over the corpus: birth date present on 33,118 of 33,119 records, zero
same-election collisions, 305 namesake names that name-only grouping would
merge wrongly. These tests pin the grouping rules on synthetic records so the
identity key cannot drift silently.
"""

from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location(
    "build_person_index", REPO_ROOT / "scripts" / "build_person_index.py"
)
build_person_index = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_person_index)


def _record(name, birth=None, birth_section="anketa", elected_note=None):
    normalized = {}
    if birth is not None:
        normalized[birth_section] = {"gimimo-data": birth}
    if elected_note is not None:
        normalized["profilis"] = {"pastaba": elected_note}
    return {"candidateName": name, "normalized": normalized}


class NormalizeNameTests(unittest.TestCase):
    def test_case_and_whitespace_fold(self):
        self.assertEqual(
            build_person_index.normalize_name("  Ingrida   Šimonytė "),
            "INGRIDA ŠIMONYTĖ",
        )

    def test_diacritics_are_preserved(self):
        # ŠIMONYTĖ and SIMONYTE are different names; folding diacritics is the
        # search layer's job, not the identity key's.
        self.assertNotEqual(
            build_person_index.normalize_name("Šimonytė"),
            build_person_index.normalize_name("Simonyte"),
        )


class BirthDateTests(unittest.TestCase):
    def test_anketa_first_then_biografija(self):
        self.assertEqual(
            build_person_index.birth_date_of(_record("X", "1974-11-15", "anketa")),
            "1974-11-15",
        )
        self.assertEqual(
            build_person_index.birth_date_of(_record("X", "1974-11-15", "biografija")),
            "1974-11-15",
        )
        self.assertIsNone(build_person_index.birth_date_of(_record("X")))


class RegistryCarriageTests(unittest.TestCase):
    """The index copies the registry entries whole, `parent` and `note`
    included: the dashboard's term grouping (issue #122) and the remark it
    prints under an election read those fields and nothing else, and a parent
    that names no registered election must fail the build rather than leave
    its by-election ungrouped."""

    REGISTRY = [
        {"id": "2016-seimo", "date": "2016-10-09", "kind": "seimo",
         "name": "2016 m. spalio 9 d. Lietuvos Respublikos Seimo rinkimai", "shortName": "2016 Seimas",
         "note": "Pastaba puslapiui."},
        {"id": "2017-balandzio-23-seimo-anyksciai-panevezys", "date": "2017-04-23", "kind": "seimo",
         "parent": "2016-seimo", "name": "2017 m. balandžio 23 d. nauji Lietuvos Respublikos Seimo rinkimai",
         "shortName": "2017-04 Seimas"},
        {"id": "2020-seimo", "date": "2020-10-11", "kind": "seimo",
         "name": "2020 m. spalio 11 d. Lietuvos Respublikos Seimo rinkimai", "shortName": "2020 Seimas"},
    ]

    def test_present_elections_ride_whole_into_the_index_parent_and_note_included(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for eid in ("2016-seimo", "2017-balandzio-23-seimo-anyksciai-panevezys"):
                (root / eid).mkdir()
                record = dict(_record("Jonas JONAITIS", "1970-01-01"), candidateId="jonas-jonaitis")
                (root / eid / f"jonas-jonaitis-{eid}.json").write_text(
                    json.dumps(record, ensure_ascii=False), encoding="utf-8"
                )
            index = build_person_index.build_index(
                root, registry=self.REGISTRY, overrides={"decisions": []}
            )
        self.assertEqual(index["elections"], self.REGISTRY[:2])

    def test_a_parent_that_names_no_registered_election_fails_to_load(self):
        import tempfile

        broken = [dict(e) for e in self.REGISTRY]
        broken[1]["parent"] = "2016-seimas"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "elections.json"
            path.write_text(json.dumps({"elections": broken}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unregistered parent"):
                build_person_index.load_registry(path)


class PartyTableTests(unittest.TestCase):
    """people.json's parties table carries, per used nominator id, the label,
    the kind and -- since issue #123 -- `pr`, the registry's `predecessors`,
    which the dashboard's party facet turns into lineage rows."""

    def test_predecessors_ride_into_the_parties_table_whole(self):
        import tempfile

        registry = build_person_index.load_registry()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "2023-kovo-5-savivaldybiu-tarybu-ir-meru").mkdir()
            record = dict(
                _record("Jonas JONAITIS", "1970-01-01"),
                candidateId="jonas-jonaitis",
                kandidatavimas={
                    "roles": ["tarybos-narys"],
                    "savivaldybe": "Kauno miesto",
                    "tarybosNarys": {"partyList": {"name": "Vieningas Kaunas"}},
                },
            )
            (root / "2023-kovo-5-savivaldybiu-tarybu-ir-meru" / "jonas-jonaitis.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            index = build_person_index.build_index(root, registry=registry, overrides={"decisions": []})
        self.assertEqual(index["people"][0]["e"][0]["p"], "vieningas-kaunas")
        # The whole registry list, even though this index carries no candidacy
        # of the committee: the page skips what it lacks rather than the
        # builder deciding what a lineage is.
        self.assertEqual(index["parties"]["vieningas-kaunas"]["pr"], ["komitetas-vieningas-kaunas"])
        self.assertEqual(index["parties"]["vieningas-kaunas"]["t"], "partija")


class GroupingTests(unittest.TestCase):
    def _build(self, tmp_records, overrides=None):
        # lay records out as data/<election>/<cid>-<election>.json
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for eid, cid, record in tmp_records:
                d = root / eid
                d.mkdir(exist_ok=True)
                record = dict(record, candidateId=cid)
                (d / f"{cid}-{eid}.json").write_text(
                    json.dumps(record, ensure_ascii=False), encoding="utf-8"
                )
            return build_person_index.build_index(
                root, overrides=overrides or {"decisions": []}
            )

    def test_same_name_and_birth_groups_across_elections(self):
        index = self._build(
            [
                ("2016-seimo", "jonas-jonaitis", _record("Jonas JONAITIS", "1970-01-01")),
                ("2020-seimo", "jonas-jonaitis", _record("Jonas JONAITIS", "1970-01-01")),
            ]
        )
        self.assertEqual(index["stats"]["persons"], 1)
        self.assertEqual(index["stats"]["personsInMultipleElections"], 1)
        self.assertEqual(len(index["people"][0]["e"]), 2)
        # The records name the commit they were parsed at; the page's index
        # has no reader for one.
        self.assertNotIn("parserCommit", index["stats"])

    def test_namesakes_with_distinct_birth_dates_stay_apart(self):
        index = self._build(
            [
                ("2016-seimo", "jonas-jonaitis", _record("Jonas JONAITIS", "1970-01-01")),
                ("2020-seimo", "jonas-jonaitis", _record("Jonas JONAITIS", "1985-05-05")),
            ]
        )
        self.assertEqual(index["stats"]["persons"], 2)
        self.assertEqual(index["stats"]["personsInMultipleElections"], 0)

    def test_missing_birth_date_groups_by_name_and_is_counted(self):
        index = self._build(
            [("2020-seimo", "jonas-korsakas", _record("Jonas KORSAKAS"))]
        )
        self.assertEqual(index["stats"]["recordsWithoutBirthDate"], 1)
        self.assertIsNone(index["people"][0]["b"])

    def test_birth_year_keys_apart_what_a_date_would_have(self):
        # The 1996-1998 Seimas archive publishes no birth date but usually a
        # year; two same-named archive candidates born in different years
        # must not collapse into one person just because the date is absent.
        a = _record("Jonas JONAITIS")
        a["normalized"]["anketa"] = {"gimimo-metai": 1936}
        b = _record("Jonas JONAITIS")
        b["normalized"]["anketa"] = {"gimimo-metai": 1960}
        index = self._build(
            [("1996-spalio-20-seimo", "a", a), ("1997-kovo-23-seimo-pakartotiniai", "b", b)]
        )
        self.assertEqual(index["stats"]["persons"], 2)
        self.assertEqual(index["stats"]["recordsWithBirthYearOnly"], 2)
        self.assertEqual(
            sorted(p["b"] for p in index["people"]), ["~1936", "~1960"]
        )

    def test_a_full_date_still_beats_the_year(self):
        record = _record("Jonas JONAITIS", "1936-02-22")
        record["normalized"]["anketa"]["gimimo-metai"] = 1936
        index = self._build([("2000-seimo", "a", record)])
        self.assertEqual(index["people"][0]["b"], "1936-02-22")
        self.assertEqual(index["stats"]["recordsWithBirthYearOnly"], 0)

    def test_every_person_carries_a_deterministic_pid(self):
        index = self._build(
            [("2016-seimo", "jonas-jonaitis", _record("Jonas JONAITIS", "1970-01-01"))]
        )
        person = index["people"][0]
        # The literal digest pins the hash recipe itself: a quiet change to
        # the pid formula would silently break every shared deep link.
        self.assertEqual(person["pid"], build_person_index.person_pid(person["k"]))
        self.assertEqual(
            build_person_index.person_pid("JONAS JONAITIS|1970-01-01"),
            "pff9fb9faa17a",
        )

    def test_the_pid_survives_a_new_election(self):
        before = self._build(
            [("2016-seimo", "a-b", _record("A B", "1970-01-01"))]
        )
        after = self._build(
            [
                ("2016-seimo", "a-b", _record("A B", "1970-01-01")),
                ("2020-seimo", "a-b", _record("A B", "1970-01-01")),
            ]
        )
        self.assertEqual(before["people"][0]["pid"], after["people"][0]["pid"])

    def test_a_pid_collision_fails_the_build(self):
        with mock.patch.object(build_person_index, "person_pid", return_value="pdeadbeef0000"):
            with self.assertRaises(ValueError):
                self._build(
                    [
                        ("2016-seimo", "a-b", _record("A B", "1970-01-01")),
                        ("2016-seimo", "c-d", _record("C D", "1980-01-01")),
                    ]
                )

    def test_an_override_merge_folds_two_fragments_into_one_person(self):
        # Surname change between elections: two natural keys, one human.
        # The canonical fragment is the chronologically earliest, so the pid
        # does not move when a later election arrives; the other key lands in
        # "ak" so an old deep link still resolves; the display name and birth
        # follow the latest record, like an unmerged person's do.
        merge = {
            "decisions": [
                {
                    "decision": "merge",
                    "keys": ["A MAIDENYTĖ|1970-01-01", "A MAIDENYTĖ-VED|1970-01-01"],
                    "why": "test",
                }
            ]
        }
        index = self._build(
            [
                ("2016-seimo", "a-m", _record("A Maidenytė", "1970-01-01")),
                ("2020-seimo", "a-mv", _record("A MAIDENYTĖ-VED", "1970-01-01")),
            ],
            overrides=merge,
        )
        self.assertEqual(index["stats"]["persons"], 1)
        self.assertEqual(index["stats"]["mergedPersons"], 1)
        person = index["people"][0]
        self.assertEqual(person["k"], "A MAIDENYTĖ|1970-01-01")
        self.assertEqual(person["pid"], build_person_index.person_pid(person["k"]))
        self.assertEqual(person["ak"], ["A MAIDENYTĖ-VED|1970-01-01"])
        self.assertEqual(person["n"], "A MAIDENYTĖ-VED")
        self.assertEqual([e["id"] for e in person["e"]], ["2016-seimo", "2020-seimo"])
        self.assertEqual(index["unmatchedOverrideKeys"], [])

    def test_a_distinct_decision_merges_nothing(self):
        distinct = {
            "decisions": [
                {
                    "decision": "distinct",
                    "keys": ["A MAIDENYTĖ|1970-01-01", "A MAIDENYTĖ-VED|1970-01-01"],
                    "why": "test",
                }
            ]
        }
        index = self._build(
            [
                ("2016-seimo", "a-m", _record("A Maidenytė", "1970-01-01")),
                ("2020-seimo", "a-mv", _record("A MAIDENYTĖ-VED", "1970-01-01")),
            ],
            overrides=distinct,
        )
        self.assertEqual(index["stats"]["persons"], 2)
        self.assertEqual(index["stats"]["mergedPersons"], 0)

    def test_two_pair_entries_chain_into_a_three_way_merge(self):
        merge = {
            "decisions": [
                {"decision": "merge", "keys": ["A B|1970-01-01", "A B|~1970"], "why": "t"},
                {"decision": "merge", "keys": ["A B|~1970", "A B|?"], "why": "t"},
            ]
        }
        dated = _record("A B", "1970-01-01")
        year = _record("A B")
        year["normalized"]["anketa"] = {"gimimo-metai": 1970}
        bare = _record("A B")
        index = self._build(
            [
                ("2016-seimo", "d", dated),
                ("1996-spalio-20-seimo", "y", year),
                ("2020-seimo", "b", bare),
            ],
            overrides=merge,
        )
        self.assertEqual(index["stats"]["persons"], 1)
        person = index["people"][0]
        # 1996 is the earliest candidacy, so the year fragment is canonical —
        # and the shown birth is still the latest *full* date, not the year.
        self.assertEqual(person["k"], "A B|~1970")
        self.assertEqual(sorted(person["ak"]), ["A B|1970-01-01", "A B|?"])
        self.assertEqual(person["b"], "1970-01-01")

    def test_an_override_key_matching_no_person_is_reported(self):
        merge = {
            "decisions": [
                {
                    "decision": "merge",
                    "keys": ["A B|1970-01-01", "GONE PERSON|1900-01-01"],
                    "why": "test",
                }
            ]
        }
        index = self._build(
            [("2016-seimo", "a-b", _record("A B", "1970-01-01"))], overrides=merge
        )
        self.assertEqual(index["unmatchedOverrideKeys"], ["GONE PERSON|1900-01-01"])
        self.assertEqual(index["stats"]["persons"], 1)

    def test_a_stale_distinct_key_is_reported_too(self):
        # The presence check sat *after* the `!= "merge"` guard, so a
        # `distinct` whose key had gone stale failed nothing — although the
        # override file says a key matching no person fails the build. A
        # stale `distinct` is the worse of the two: it silently stops being a
        # decision at all, and the pair goes back to being an unreviewed
        # finding (issue #141).
        distinct = {
            "decisions": [
                {
                    "decision": "distinct",
                    "keys": ["A B|1970-01-01", "GONE PERSON|1900-01-01"],
                    "why": "test",
                }
            ]
        }
        index = self._build(
            [("2016-seimo", "a-b", _record("A B", "1970-01-01"))], overrides=distinct
        )
        self.assertEqual(index["unmatchedOverrideKeys"], ["GONE PERSON|1900-01-01"])
        self.assertEqual(index["stats"]["persons"], 1, "a distinct decision merges nothing")

    def test_a_distinct_whose_keys_all_match_reports_nothing(self):
        distinct = {
            "decisions": [
                {
                    "decision": "distinct",
                    "keys": ["A B|1970-01-01", "A B|1980-02-02"],
                    "why": "test",
                }
            ]
        }
        index = self._build(
            [
                ("2016-seimo", "a-b", _record("A B", "1970-01-01")),
                ("2020-seimo", "a-b-2", _record("A B", "1980-02-02")),
            ],
            overrides=distinct,
        )
        self.assertEqual(index["unmatchedOverrideKeys"], [])
        self.assertEqual(index["stats"]["persons"], 2)

    def test_the_win_flag_is_the_candidacy_resolvers_tri_state(self):
        # Elected status resolves through scraper/shared/kandidatura.py alone.
        # The prose-note pathway lives in the parsers now
        # (candidacy_from_elected_note, issue #100), which emit the root
        # kandidatavimas block these records carry — measured 2026-08-30, all
        # 3,522 Išrink…-noted records agree with the block, zero disagree.
        # "w" is emitted for both known outcomes and omitted where no results
        # exist, so "lost" and "no results data" are no longer the same
        # absence (issue #87).
        winner = _record("A B", "1970-01-01", elected_note="Išrinkta pagal sąrašą")
        winner["kandidatavimas"] = {"vrkCandidateId": "1", "isrinktas": True, "isrinktasKaip": "vienmandate"}
        loser = _record("A B", "1970-01-01")
        loser["kandidatavimas"] = {"vrkCandidateId": "2", "isrinktas": False}
        unknown = _record("A B", "1970-01-01")
        unknown["kandidatavimas"] = {"vrkCandidateId": "3", "isrinktas": None}
        index = self._build([("2012-seimo", "a-b", winner), ("2014-ep", "a-b", loser), ("2015-kovo-1-savivaldybiu", "a-b", unknown)])
        entries = index["people"][0]["e"]
        self.assertIs(entries[0].get("w"), True)
        self.assertIs(entries[1].get("w"), False)
        self.assertNotIn("w", entries[2])
        self.assertEqual(index["stats"]["candidaciesWon"], 1)
        self.assertEqual(index["stats"]["candidaciesLost"], 1)
        self.assertEqual(index["stats"]["candidaciesWithoutResultsData"], 1)

    def test_a_prose_note_without_the_block_does_not_win_on_its_own(self):
        # A record with only the note and no kandidatavimas block does not
        # exist in the corpus (the parsers guarantee the block); the builder
        # deliberately reads the one resolver rather than keeping a second
        # elected rule of its own.
        noted = _record("A B", "1970-01-01", elected_note="Išrinkta pagal sąrašą")
        index = self._build([("2016-seimo", "a-b", noted)])
        self.assertNotIn("w", index["people"][0]["e"][0])

    def test_archive_family_list_shaped_candidacy_becomes_the_win_flag(self):
        # The 1996-1999 Seimas archive family's kandidatavimas is a list under
        # `normalized` — a 1996 candidate could stand in a constituency and on
        # a list at once — so any elected candidacy wins the record, and a
        # record whose candidacies are all false lost.
        winner = _record("A B", "1970-01-01")
        winner["normalized"]["kandidatavimas"] = [
            {"apygarda": "Žirmūnų", "isrinktas": False},
            {"apygarda": "Daugiamandatė", "isrinktas": True, "isrinktas-kaip": "daugiamandate"},
        ]
        loser = _record("A B", "1970-01-01")
        loser["normalized"]["kandidatavimas"] = [
            {"apygarda": "Naujosios Vilnios", "isrinktas": False},
            {"apygarda": "Daugiamandatė", "isrinktas": False},
        ]
        index = self._build(
            [("1996-spalio-20-seimo", "a-b", winner), ("1999-kovo-21-seimo-pakartotiniai", "a-b", loser)]
        )
        entries = index["people"][0]["e"]
        self.assertIs(entries[0].get("w"), True)
        self.assertIs(entries[1].get("w"), False)

    def test_candidacy_facets_ride_into_the_index(self):
        # The dashboard's facets and search work off people.json alone
        # (issue #87): the interned municipality ("sv"), the mayor flag on a
        # two-office ballot ("r"), the workplace string the search box
        # matches ("wp", resolved through docs/concept-map.json), and the
        # education rank ("ed", scraper/shared/education.py's ordinal).
        record = _record("A B", "1970-01-01")
        record["kandidatavimas"] = {
            "savivaldybe": {"id": "1", "number": 45, "name": "Šiaulių rajono"},
            "roles": ["meras", "tarybos-narys"],
            "isrinktas": False,
        }
        record["normalized"]["anketa"]["pagrindine-darboviete"] = "AB Žeimena, inspektorė"
        record["normalized"]["anketa"]["issilavinimas"] = {
            "aprasas": None,
            "irasai": [{"issilavinimas": "Aukštasis universitetinis"}],
        }
        index = self._build([("2019-kovo-3-savivaldybiu-tarybu", "a-b", record)])
        entry = index["people"][0]["e"][0]
        # The facet lists the registry's official name, whatever the era's
        # card said (issue #137).
        self.assertEqual(index["municipalities"], ["Šiaulių rajono savivaldybė"])
        # Its county rides parallel to the name (issue #213), with the fixed
        # county order the filter groups by.
        self.assertEqual(index["municipalityCounties"], ["Šiaulių"])
        self.assertEqual(index["counties"][0], "Vilniaus")
        self.assertEqual(len(index["counties"]), 10)
        self.assertEqual(index["unresolvedMunicipalities"], [])
        self.assertEqual(entry["sv"], 0)
        self.assertEqual(entry["r"], "tm")
        self.assertEqual(entry["wp"], "AB Žeimena, inspektorė")
        self.assertEqual(entry["ed"], 10)

    def test_a_concept_the_map_renamed_fails_the_build(self):
        # Workers only see the paths of their election, where a missing name
        # reads as a question not asked: every workplace would be gone, quietly.
        for name in (*build_person_index.WORKPLACE_CONCEPTS, "tautybe", "deklaracijos-apimtis"):
            concept_map = build_person_index.load_concept_map()
            concept_map["concepts"][f"{name}-2"] = concept_map["concepts"].pop(name)
            with self.subTest(name), self.assertRaisesRegex(ValueError, name):
                build_person_index.build_index(Path("not-read"), concept_map=concept_map)

    def test_the_votes_and_the_constituency_ride_into_the_index(self):
        # Issue #133: 29.5 million preference votes on 59,275 candidacies
        # reached no consumer; the constituency was dropped on the way to
        # people.json.
        record = _record("A B", "1970-01-01")
        record["kandidatavimas"] = {
            "roles": ["daugiamandate", "vienmandate"],
            "vienmandate": {"apygarda": "Akmenės Joniškio", "apygardosNumeris": 39},
            "daugiamandate": {"sarasas": "LSDP", "numerisSarase": 9},
            "isrinktas": False,
            "pirmumoBalsai": 4321,
            "vienmandatesBalsai": {"isViso": 321, "procentai": 1.67, "vieta": 7},
            "vienmandatesBalsai2": {"isViso": 6999, "procentai": 55.5, "vieta": 1},
        }
        index = self._build([("2000-seimo", "a-b", record)])
        entry = index["people"][0]["e"][0]
        self.assertEqual(entry["v"], 4321)
        self.assertEqual(entry["cv"], 6999)
        self.assertEqual(index["constituencies"], ["Akmenės–Joniškio"])
        self.assertEqual(entry["ap"], 0)
        self.assertEqual(index["stats"]["candidaciesWithVotes"], 1)

    def test_a_2016_candidacy_carries_the_constituency_and_no_votes(self):
        record = _record("A B", "1970-01-01")
        record["normalized"]["profilis"] = {"kita": {"vienmandate-apygarda": {"pavadinimas": "x", "reiksme": "Dzūkijos (Nr. 69)", "nuorodos": []}}}
        index = self._build([("2016-seimo", "a-b", record)])
        entry = index["people"][0]["e"][0]
        self.assertEqual(index["constituencies"], ["Dzūkijos"])
        # Its counties ride parallel to the name (issue #217).
        self.assertEqual(index["constituencyCounties"], [["Alytaus"]])
        self.assertEqual(index["constituencyGroups"], [["Alytaus apskritis"]])
        self.assertEqual(index["constituencyGroupOrder"][:2], ["Vilniaus miestas", "Vilniaus apskritis"])
        self.assertEqual(entry["ap"], 0)
        self.assertNotIn("v", entry)
        self.assertNotIn("cv", entry)
        self.assertEqual(index["stats"]["candidaciesWithVotes"], 0)

    def test_campaigns_nationality_and_coverage_ride_into_the_index(self):
        # Issue #162: the campaign money, the declared nationality and the
        # concept x election matrix the corpus held and no consumer read.
        def with_campaign(record, key, total):
            record = json.loads(json.dumps(record))
            record["rawData"] = {"politinesKampanijosDalyvioDuomenys": {"campaigns": [{"campaignKey": key}]}}
            record["normalized"]["politines-kampanijos-dalyvio-duomenys"] = [
                {"statusas": "Savarankiškas", "aukos-pagal-sekcija": {"gautos-ir-priimtos-aukos": {"totals": {"is-viso": total}}}}
            ]
            return record

        first = with_campaign(_record("A B", "1970-01-01"), "partija-1", 1000.0)
        first["normalized"]["anketa"]["tautybe"] = "Lietuvis (-ė)"
        second = with_campaign(_record("C D", "1980-01-01"), "partija-1", 1000.0)
        second["normalized"]["anketa"]["tautybe"] = "LENKĖ"
        index = self._build([("2016-seimo", "a-b", first), ("2016-seimo", "c-d", second)])

        # One party campaign, carried once with the candidacies it covers --
        # never a figure a reader could take for one candidate's money.
        self.assertEqual(index["campaigns"], [{"k": "partija-1", "d": 1000.0, "n": 2}])
        entries = {person["n"]: person["e"][0] for person in index["people"]}
        self.assertEqual(entries["A B"]["ck"], 0)
        self.assertEqual(entries["C D"]["ck"], 0)
        self.assertEqual(index["stats"]["candidaciesWithCampaign"], 2)

        # The two spellings fold to the census's group names.
        self.assertEqual(index["nationalities"][entries["A B"]["tb"]], {"id": "lietuviai", "label": "lietuviai"})
        self.assertEqual(index["nationalities"][entries["C D"]["tb"]], {"id": "lenkai", "label": "lenkai"})
        self.assertEqual(index["unresolvedNationalities"], [])

        coverage = index["coverage"]
        self.assertEqual(coverage["records"], {"2016-seimo": 2})
        filled = coverage["filled"]["2016-seimo"]
        self.assertEqual(filled[coverage["concepts"].index("tautybe")], 2)
        # A question the 2016 form never asks is null, not a zero.
        self.assertIsNone(filled[coverage["concepts"].index("bendradarbiavimas-su-ssrs-tarnybomis")])

    def test_an_unclaimed_nationality_spelling_blocks_the_build(self):
        record = _record("A B", "1970-01-01")
        record["normalized"]["anketa"]["tautybe"] = "Marsietis"
        index = self._build([("2016-seimo", "a-b", record)])
        self.assertEqual(index["unresolvedNationalities"], ["marsietis"])
        self.assertTrue(any("scraper/shared/tautybe.py" in line for line in build_person_index.index_problems(index)))

    def test_two_wordings_of_one_municipality_are_one_facet_row(self):
        # 'Vilniaus miesto' (2019) and 'Vilniaus miesto savivaldybė' (2015)
        # were two adjacent rows in the select, each showing half the
        # history (issue #137).
        older = _record("A B", "1970-01-01")
        older["kandidatavimas"] = {"savivaldybe": "Vilniaus miesto savivaldybė", "roles": ["tarybos-narys"], "isrinktas": False}
        newer = _record("A B", "1970-01-01")
        newer["kandidatavimas"] = {"savivaldybe": {"id": "1", "number": 1, "name": "Vilniaus miesto"}, "roles": ["tarybos-narys"], "isrinktas": False}
        index = self._build([("2015-kovo-1-savivaldybiu", "a-b", older), ("2019-kovo-3-savivaldybiu-tarybu", "a-b", newer)])
        self.assertEqual(index["municipalities"], ["Vilniaus miesto savivaldybė"])
        self.assertEqual([e["sv"] for e in index["people"][0]["e"]], [0, 0])

    def test_a_wording_the_registry_lacks_is_reported_not_hidden(self):
        record = _record("A B", "1970-01-01")
        record["kandidatavimas"] = {"savivaldybe": "Naujoji savivaldybė", "roles": ["tarybos-narys"], "isrinktas": False}
        index = self._build([("2019-kovo-3-savivaldybiu-tarybu", "a-b", record)])
        self.assertEqual(index["municipalities"], ["Naujoji savivaldybė"])
        self.assertEqual(index["municipalityCounties"], [None])
        self.assertEqual(index["unresolvedMunicipalities"], ["Naujoji savivaldybė"])

    def test_the_mayor_flag_is_only_carried_on_two_office_ballots(self):
        # On a mero-kind election the kind alone decides the office, so the
        # per-candidacy flag would be redundant bytes 1,368 times over.
        record = _record("A B", "1970-01-01")
        index = self._build([("2021-spalio-10-meru", "a-b", record)])
        self.assertNotIn("r", index["people"][0]["e"][0])

    def test_a_dual_candidacy_carries_both_offices_and_both_outcomes(self):
        # Issue #140: one code and one flag showed 448 council winners who
        # lost the mayoralty as elected mayors.
        record = _record("A B", "1970-01-01")
        record["kandidatavimas"] = {
            "savivaldybe": {"id": "1", "number": 13, "name": "Kaišiadorių rajono"},
            "roles": ["tarybos-narys", "meras"],
            "tarybosNarys": {"partyList": {"id": "2", "number": 4, "name": "LSDP"}, "listPosition": 1, "elected": True},
            "meras": {"round": "I", "elected": False},
            "isrinktas": True,
        }
        entry = self._build([("2019-kovo-3-savivaldybiu-tarybu", "a-b", record)])["people"][0]["e"][0]
        self.assertEqual(entry["r"], "tm")
        self.assertIs(entry["w"], True)
        self.assertIs(entry["wt"], True)
        self.assertIs(entry["wm"], False)

    def test_a_mayor_only_run_carries_the_code_and_no_split_outcome(self):
        record = _record("A B", "1970-01-01")
        record["kandidatavimas"] = {"savivaldybe": "Kauno miesto", "roles": ["meras"], "tarybosNarys": None, "meras": {"elected": False}, "isrinktas": False}
        entry = self._build([("2019-kovo-3-savivaldybiu-tarybu", "a-b", record)])["people"][0]["e"][0]
        self.assertEqual(entry["r"], "m")
        self.assertNotIn("wt", entry)
        self.assertNotIn("wm", entry)

    def test_a_council_only_run_carries_neither(self):
        record = _record("A B", "1970-01-01")
        record["kandidatavimas"] = {"savivaldybe": "Kauno miesto", "roles": ["tarybos-narys"], "tarybosNarys": {"elected": True}, "isrinktas": True}
        entry = self._build([("2019-kovo-3-savivaldybiu-tarybu", "a-b", record)])["people"][0]["e"][0]
        self.assertNotIn("r", entry)
        self.assertNotIn("wt", entry)

    def test_the_education_ladder_rides_with_lithuanian_labels(self):
        # The slugs are ASCII-folded, so de-slugging in the page would lose
        # the diacritics; the labels travel in people.json, rank-ordered.
        index = self._build([("2016-seimo", "a-b", _record("A B", "1970-01-01"))])
        levels = index["educationLevels"]
        self.assertEqual(len(levels), 13)
        self.assertEqual(
            levels[9], {"id": "aukstasis-universitetinis", "label": "Aukštasis universitetinis"}
        )

    def test_litas_declarations_are_converted_to_euro_and_flagged(self):
        # The 2012-2015 pages declare in litas; the index converts at the
        # irrevocable 3.4528 Lt/€ changeover rate so a person's series stays
        # comparable across 2015→2016, and flags the converted candidacy.
        litas = _record("A B", "1970-01-01")
        litas["normalized"]["turto-ir-pajamu-deklaracijos"] = {
            "privalomas-registruoti-turtas": 345280,
            "pinigines-lesos": "34 528,00",
            "gautos-pajamos": None,
            "valiuta": "Lt",
        }
        euro = _record("A B", "1970-01-01")
        euro["normalized"]["turto-ir-pajamu-deklaracijos"] = {
            "privalomas-registruoti-turtas": 100000,
            "pinigines-lesos": 10000,
            "gautos-pajamos": 5000,
        }
        index = self._build([("2012-seimo", "a-b", litas), ("2016-seimo", "a-b", euro)])
        entries = index["people"][0]["e"]
        # The fourth slot is the 1996-1997 form's combined turtas + piniginės
        # lėšos, which neither of these modern-shaped records declares.
        self.assertEqual(entries[0]["m"], [100000.0, 10000.0, None, None])
        self.assertTrue(entries[0].get("lt"))
        self.assertEqual(entries[1]["m"], [100000.0, 10000.0, 5000.0, None])
        self.assertNotIn("lt", entries[1])

    def test_the_archive_combined_turtas_lands_in_the_fourth_slot(self):
        # The 1996-1997 pages sum turtas and piniginės lėšos, so those two
        # keys are null and the combined figure carries the era's only asset
        # number. Babravičius 1996: 381,757 Lt at the changeover rate.
        record = _record("A B", "1970-01-01")
        record["normalized"]["turto-ir-pajamu-deklaracijos"] = {
            "privalomas-registruoti-turtas": None,
            "pinigines-lesos": None,
            "gautos-pajamos": 169391,
            "turtas-ir-pinigines-lesos-metu-pabaigoje": 381757,
            "valiuta": "Lt",
        }
        index = self._build([("1996-spalio-20-seimo", "a-b", record)])
        entry = index["people"][0]["e"][0]
        self.assertEqual(entry["m"], [None, None, 49059.02, 110564.47])
        self.assertTrue(entry.get("lt"))

    def test_a_contradicted_figure_is_flagged_and_its_amount_kept(self):
        # Korotajeva 1997: VRK's page prints 355,397,021 Lt of year-end wealth
        # against 3,553 at the start of the year. It led the biggest falls as
        # a loss of 103 million euro.
        record = _record("Nina KOROTAJEVA", "1950-01-01")
        record["normalized"]["turto-ir-pajamu-deklaracijos"] = {
            "gautos-pajamos": 0.0,
            "turtas-ir-pinigines-lesos-metu-pabaigoje": 355397021.0,
            "valiuta": "Lt",
        }
        eid = "1997-kovo-23-savivaldybiu-tarybu"
        index = self._build([(eid, "korotajeva-nina", record), (eid, "somebody-else", dict(record, candidateName="X Y"))])
        flagged, other = (p["e"][0] for p in index["people"])
        self.assertEqual(flagged["me"], [3])
        self.assertEqual(flagged["m"], [None, None, 0.0, 102930091.81])
        self.assertNotIn("me", other)

    def test_every_source_error_names_a_figure_the_index_carries(self):
        for candidacy, error in build_person_index.SOURCE_ERRORS.items():
            with self.subTest(candidacy):
                employment = "gautos-pajamos-darbo-santykiu" in error.fields
                self.assertEqual(
                    len(build_person_index.contradicted_money(*candidacy, employment)), len(error.fields)
                )

    def test_contradicted_wages_are_flagged_where_they_are_the_income(self):
        # Paliakas 2000: wages of 8,112,436 Lt inside a total of 96,295.36.
        # The parser refuses the total, so the wages are the charted income.
        eid, candidate = "2000-kovo-19-savivaldybiu-tarybu", "paliakas-juozapas-91090"
        record = _record("Juozapas PALIAKAS", "1950-01-01")
        record["normalized"]["turto-ir-pajamu-deklaracijos"] = {
            "gautos-pajamos": None,
            "gautos-pajamos-darbo-santykiu": 8112436.0,
            "valiuta": "Lt",
        }
        entry = self._build([(eid, candidate, record)])["people"][0]["e"][0]
        self.assertEqual((entry["me"], entry["ds"]), ([2], True))
        # A total the parser did accept is another figure, and not flagged.
        record["normalized"]["turto-ir-pajamu-deklaracijos"]["gautos-pajamos"] = 96295.36
        self.assertNotIn("me", self._build([(eid, candidate, record)])["people"][0]["e"][0])

    def test_a_source_error_quotes_the_figures_of_its_record(self):
        # The flag rests on what the page prints, so the reason must quote it:
        # a corrected record, or a slug that names somebody else, shows here.
        for (election_id, candidate), error in build_person_index.SOURCE_ERRORS.items():
            path = REPO_ROOT / "data" / election_id / f"{candidate}-{election_id}.json"
            if not path.is_file():
                self.skipTest("the corpus is not in this checkout")
            declared = json.loads(path.read_text(encoding="utf-8"))["normalized"]["turto-ir-pajamu-deklaracijos"]
            for field in error.fields:
                with self.subTest(candidate, field=field):
                    figure = f"{declared[field]:,.2f}".removesuffix(".00")
                    self.assertIn(f"{figure} Lt", error.why)

    def test_a_declaration_without_the_spouse_is_flagged(self):
        def declared(scope, **amounts):
            record = _record("A B", "1970-01-01")
            record["normalized"]["turto-ir-pajamu-deklaracijos"] = {"deklaracijos-apimtis": scope, **amounts}
            return record

        for scope, amounts, want in (
            ("gyventojo", {"pinigines-lesos": 5}, True),
            ("gyventojo", {"pinigines-lesos": 0}, True),
            ("gyventojo", {}, None),  # nothing declared to qualify
            ("seimos", {"pinigines-lesos": 5}, None),
            ("gyventojo-seimos", {"pinigines-lesos": 5}, None),
            (None, {"pinigines-lesos": 5}, None),
        ):
            with self.subTest(scope=scope, amounts=amounts):
                index = self._build([("2007-vasario-25-savivaldybiu", "a-b", declared(scope, **amounts))])
                self.assertIs(index["people"][0]["e"][0].get("vg"), want)

    def test_a_family_form_of_2002_is_not_the_residents_own(self):
        # Releases up to corpus-2026-10-24 store `gyventojo` on both forms.
        family_item = "9. Deklaruotojo, jo sutuoktinio ir/arba vaikų bendros piniginės lėšos"
        for election_id, prompt, want in (
            ("2002-gruodzio-22-savivaldybiu-tarybu", family_item, None),
            ("2002-gruodzio-22-savivaldybiu-tarybu", "9. Deklaruotojo gautų paskolų suma", True),
            # The individual form of 2003 prints the item as well.
            ("2003-birzelio-15-seimo-nauji", family_item, True),
        ):
            with self.subTest(election_id, prompt=prompt):
                record = _record("A B", "1970-01-01")
                record["rawData"] = {**record.get("rawData", {}), "deklaracija": {"items": [{"prompt": prompt}]}}
                record["normalized"]["turto-ir-pajamu-deklaracijos"] = {
                    "deklaracijos-apimtis": "gyventojo", "pinigines-lesos": 5, "valiuta": "Lt",
                }
                index = self._build([(election_id, "a-b", record)])
                self.assertIs(index["people"][0]["e"][0].get("vg"), want)

    def test_undeclared_litas_record_carries_no_flag(self):
        record = _record("A B", "1970-01-01")
        record["normalized"]["turto-ir-pajamu-deklaracijos"] = {"valiuta": "Lt"}
        index = self._build([("2012-seimo", "a-b", record)])
        entry = index["people"][0]["e"][0]
        self.assertNotIn("m", entry)
        self.assertNotIn("lt", entry)


if __name__ == "__main__":
    unittest.main()
