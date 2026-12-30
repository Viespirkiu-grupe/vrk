import json
import re
import tempfile
import unittest
from pathlib import Path

from scraper.elections.savivaldybiu_2019.anketa_parser import parse_anketa_sample
from scraper.elections.savivaldybiu_2019.candidate_samples import expected_tabs_for

from local_data import Fixture, require


REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLES_ROOT = REPO_ROOT / "samples" / "html" / "2019-kovo-3-savivaldybiu-tarybu"

ELECTION_ID = "2019-kovo-3-savivaldybiu-tarybu"

# Council-only candidates publish five tabs; the campaign tab appears only for
# the people who also stand for mayor (see the candidate_samples tests below).
BASE_SECTIONS = [
    "profilis",
    "anketa",
    "biografija",
    "turto-ir-pajamu-deklaracijos",
    "privaciu-interesu-deklaracija",
    "kita",
]
MAYORAL_SECTIONS = [
    "profilis",
    "anketa",
    "biografija",
    "turto-ir-pajamu-deklaracijos",
    "privaciu-interesu-deklaracija",
    "politines-kampanijos-dalyvio-duomenys",
    "kita",
]

# The anketa is the 2016/2017 vintage: the biography questions (Q10-Q21) live
# inside it, so there is no separate biography question block and biografija is
# a free-text tab.
ANKETA_KEYS = [
    "gimimo-data",
    "adresas",
    "pareiskimai",
    "gimimo-vieta",
    "tautybe",
    "issilavinimas",
    "pedagoginis-vardas",
    "uzsienio-kalbos",
    "politine-organizacija",
    "anksciau-isrinktas",
    "pagrindine-darboviete",
    "visuomenine-veikla",
    "pomegiai",
    "seimine-padetis",
    "sutuoktinio-vardas-pavarde",
    "vaiku-vardai-pavardes",
    "kita-apie-save",
    "teistumo-detales",
]

TURTO_PAJAMU_KEYS = [
    "privalomas-registruoti-turtas",
    "vertybiniai-popieriai-meno-kuriniai-juvelyriniai-dirbiniai",
    "pinigines-lesos",
    "suteiktos-paskolos",
    "gautos-paskolos",
    "gautos-pajamos",
    "sumoketas-pajamu-mokestis",
]

# What issue #98's shared declaration reading appends after those seven: the
# four GPM lines of the 2018-and-later income extract, the year, form and
# scope of the newest declaration, and the per-extract breakdown list.
# Duplicated from scraper/shared/deklaracijos.py::DECLARATION_BLOCK_KEYS for
# the same reason PUBLISHED_AMOUNT_LABELS below is local: a change to the
# block's shape must fail here, not silently rewrite the expectation.
TURTO_PAJAMU_BLOCK_KEYS = TURTO_PAJAMU_KEYS + [
    "individualios-veiklos-pajamos",
    "individualios-veiklos-atskaitymai",
    "turto-pardavimo-pajamos",
    "turto-isigijimo-kaina",
    "deklaracijos-metai",
    "deklaracijos-forma",
    "deklaracijos-apimtis",
    "deklaracijos",
]

# The labels VRK actually prints on the 2019 "Turto ir pajamų deklaracijos"
# tab, transcribed from the fixture HTML rather than from the module. The asset
# rows (I-V) are worded as in 2017; the two income rows were rewritten between
# the elections — 2017 names GPM308 field numbers ("Gautų pajamų suma (GPM308
# formos 12, 13, 14 ... laukelių suma)"), 2019 states them in prose. Keeping
# this table local means the assertions below fail if the module ever falls
# back on another election's aliases, which is exactly how the two income keys
# came to be null for the whole election before they were fixed.
PUBLISHED_AMOUNT_LABELS = {
    "I. Privalomas registruoti turtas": "privalomas-registruoti-turtas",
    "II. Vertybiniai popieriai, meno kūriniai, juvelyriniai dirbiniai": (
        "vertybiniai-popieriai-meno-kuriniai-juvelyriniai-dirbiniai"
    ),
    "III. Piniginės lėšos": "pinigines-lesos",
    "IV. Suteiktos paskolos": "suteiktos-paskolos",
    "V. Gautos paskolos": "gautos-paskolos",
    "Deklaruota apmokestinamųjų ir neapmokestinamųjų pajamų suma": "gautos-pajamos",
    "Deklaruota mokėtina pajamų mokesčio suma": "sumoketas-pajamu-mokestis",
}


def _parse(candidate_id: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        output_path, _ = parse_anketa_sample(
            candidate_id=candidate_id,
            samples_root=SAMPLES_ROOT,
            output_root=Path(tmp),
        )
        return json.loads(output_path.read_text(encoding="utf-8"))


def _published_amount(value: str) -> int | float | None:
    """Read "246338 EUR" / "242774,5 EUR" the way a reader of the page would."""
    match = re.search(r"-?\d[\d\s ]*(?:[.,]\d+)?", value or "")
    if match is None:
        return None
    number = match.group(0).replace(" ", "").replace("\xa0", "").replace(",", ".")
    return float(number) if "." in number else int(number)


def _published_amounts(payload: dict) -> dict[str, int | float]:
    """The seven canonical amounts, read straight out of rawData by label."""
    amounts: dict[str, int | float] = {}
    for section in payload["rawData"]["turtoIrPajamuDeklaracijos"]["sections"]:
        for item in section["items"]:
            label = " ".join(str(item.get("key", "")).split())
            target = PUBLISHED_AMOUNT_LABELS.get(label)
            if target is None:
                continue
            amounts[target] = _published_amount(str(item.get("value", "")))
    return amounts


def _listed(block: dict) -> dict:
    """A candidacy block as the listing pages give it: without the votes,
    which come from a results file too big for git, so a clone has none."""
    return {key: value for key, value in block.items() if "alsai" not in key and not key.endswith("Saltinis")}


class Savivaldybiu2019ExpectedTabsTests(unittest.TestCase):
    def test_campaign_tab_is_expected_only_of_mayoral_candidates(self) -> None:
        # As in 2023: a council candidate's campaign is run by the party list,
        # so only the people who also stand for mayor register a participant of
        # their own. A fixed six-tab expectation would warn on all 13,256
        # council-only candidates of this election.
        for roles, campaign_expected in (
            (["tarybos-narys"], False),
            (["meras"], True),
            (["tarybos-narys", "meras"], True),
        ):
            with self.subTest(roles=roles):
                tabs = expected_tabs_for({"roles": roles})
                self.assertEqual(
                    "politines-kampanijos-dalyvio-duomenys" in tabs, campaign_expected
                )
                self.assertTrue(
                    {
                        "anketa",
                        "biografija",
                        "turto-ir-pajamu-deklaracijos",
                        "privaciu-interesu-deklaracijos",
                        "kita",
                    }.issubset(tabs)
                )


class Savivaldybiu2019AnketaParserTests(unittest.TestCase):
    # Five of the ten fixtures embed a base64 portrait that puts them over the
    # 1 MiB tracked-unit limit, so a clone -- and CI -- carries only the other
    # five (test_savivaldybiu_2019_sample_allowlist.py). Each is parsed the
    # first time a test reads it, so a test that reads an absent one skips
    # alone; the loops below read each candidate inside its own subTest, so
    # the tracked half is checked on CI and the rest skip by name (issue #111).
    aleksejevaite = Fixture(_parse, "agne-aleksejevaite-2409490")
    dauksys = Fixture(_parse, "gediminas-dauksys-2408494")
    ziliene = Fixture(_parse, "judita-ziliene-2409466")
    armonas = Fixture(_parse, "kestutis-armonas-2404237")
    cesiulis = Fixture(_parse, "nerijus-cesiulis-2406286")
    juska = Fixture(_parse, "ricardas-juska-2413847")
    mockevicius = Fixture(_parse, "skirmantas-mockevicius-2400117")
    mitrofanovas = Fixture(_parse, "vitalijus-mitrofanovas-2406746")
    jareckas = Fixture(_parse, "vytas-jareckas-2404239")
    # The only fixture that answers the conviction question "Taip"; VRK
    # nests the conviction-detail table inside the anketa for these pages.
    orda = Fixture(_parse, "gintas-orda-2400958")

    COUNCIL_ONLY = ("aleksejevaite", "ziliene", "armonas", "orda")
    MAYORAL = ("dauksys", "cesiulis", "juska", "mockevicius", "mitrofanovas", "jareckas")
    EVERYONE = COUNCIL_ONLY + MAYORAL

    # ------------------------------------------------------------------
    # Top-level record
    # ------------------------------------------------------------------

    def test_top_level_fields(self) -> None:
        for name in self.EVERYONE:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                self.assertEqual(
                    list(payload.keys()),
                    [
                        "electionId",
                        "candidateId",
                        "candidateName",
                        "candidateNote",
                        "kandidatavimas",
                        "source",
                        "rawData",
                        "normalized",
                        "provenance",
                    ],
                )
                self.assertEqual(payload["electionId"], ELECTION_ID)
                self.assertIsNone(payload["candidateNote"])
        for name, candidate_id, candidate_name in (
            ("dauksys", "gediminas-dauksys-2408494", "Gediminas DAUKŠYS"),
            ("ziliene", "judita-ziliene-2409466", "Judita ŽILIENĖ"),
        ):
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                self.assertEqual(payload["candidateId"], candidate_id)
                self.assertEqual(payload["candidateName"], candidate_name)

    def test_candidate_id_carries_the_vrk_candidate_id(self) -> None:
        # Name slugs collide across 13,666 candidates and the batch runner
        # resumes off data/<candidateId>-<electionId>.json, so the id has to be
        # stable rather than order-dependent. Unlike 2023 the page stem has no
        # year in it: savKandidatasAnketa_rkndId-N.html.
        for name in self.EVERYONE:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                vrk_id = payload["kandidatavimas"]["vrkCandidateId"]
                self.assertTrue(payload["candidateId"].endswith(f"-{vrk_id}"))
                self.assertTrue(
                    payload["source"]["candidateSourceUrl"].endswith(
                        f"savKandidatasAnketa_rkndId-{vrk_id}.html"
                    ),
                    payload["source"]["candidateSourceUrl"],
                )

    # ------------------------------------------------------------------
    # kandidatavimas: the listing-only candidacy context
    # ------------------------------------------------------------------

    def test_kandidatavimas_block_shape(self) -> None:
        for name in self.EVERYONE:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                self.assertEqual(
                    list(_listed(payload["kandidatavimas"])),
                    [
                        "vrkCandidateId",
                        "savivaldybe",
                        "roles",
                        "tarybosNarys",
                        "meras",
                        "isrinktas",
                    ],
                )
                self.assertEqual(
                    list(payload["kandidatavimas"]["savivaldybe"].keys()),
                    ["id", "number", "name"],
                )

    def test_a_candidate_for_both_offices_has_the_votes_of_both(self) -> None:
        require(Path("sitemaps") / f"{ELECTION_ID}.results.json")
        block = self.dauksys["kandidatavimas"]
        self.assertEqual((block["pirmumoBalsai"], block["tarybosNarys"]["sarasoBalsai"]), (1498, 3946))
        # First in round one, second in the runoff.
        first, second = block["vienmandatesBalsai"], block["vienmandatesBalsai2"]
        self.assertEqual((first["isViso"], first["vieta"], second["isViso"], second["vieta"]), (4160, 1, 7248, 2))

    def test_kandidatavimas_council_only(self) -> None:
        kandidatavimas = self.aleksejevaite["kandidatavimas"]
        self.assertEqual(kandidatavimas["vrkCandidateId"], "2409490")
        self.assertEqual(
            kandidatavimas["savivaldybe"],
            {"id": "19982", "number": 1, "name": "Akmenės rajono"},
        )
        self.assertEqual(kandidatavimas["roles"], ["tarybos-narys"])
        self.assertIsNone(kandidatavimas["meras"])
        self.assertFalse(kandidatavimas["isrinktas"])
        self.assertEqual(
            _listed(kandidatavimas["tarybosNarys"]),
            {
                "partyList": {
                    "id": "28698",
                    "number": 2,
                    "name": "Lietuvos valstiečių ir žaliųjų sąjunga",
                },
                "listPosition": 8,
                "postElectionPosition": 6,
                "elected": False,
            },
        )

        # Same list, elected: the post-election position moved her up to 2.
        self.assertEqual(
            _listed(self.ziliene["kandidatavimas"]["tarybosNarys"]),
            {
                "partyList": {
                    "id": "28698",
                    "number": 2,
                    "name": "Lietuvos valstiečių ir žaliųjų sąjunga",
                },
                "listPosition": 4,
                "postElectionPosition": 2,
                "elected": True,
            },
        )
        self.assertTrue(self.ziliene["kandidatavimas"]["isrinktas"])

        # 2019 has no politiniai komitetai, but coalitions are carried verbatim.
        self.assertEqual(
            self.armonas["kandidatavimas"]["tarybosNarys"]["partyList"]["name"],
            "VYTO JARECKO koalicija „VIENINGI BIRŽAI“ (Lietuvos valstiečių ir "
            "žaliųjų sąjunga, Lietuvos Respublikos liberalų sąjūdis)",
        )
        self.assertTrue(self.armonas["kandidatavimas"]["isrinktas"])

    def test_kandidatavimas_mayor_only(self) -> None:
        # 31 people stood only for mayor. They hold no list seat at all.
        for name in ("juska", "mockevicius"):
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                self.assertEqual(payload["kandidatavimas"]["roles"], ["meras"])
                self.assertIsNone(payload["kandidatavimas"]["tarybosNarys"])

        self.assertEqual(
            self.mockevicius["kandidatavimas"]["meras"],
            {"round": "II", "nominatedBy": "išsikėlė pats", "elected": True},
        )
        self.assertTrue(self.mockevicius["kandidatavimas"]["isrinktas"])

        # Same municipality, same round, party-nominated, beaten.
        self.assertEqual(
            self.juska["kandidatavimas"]["meras"],
            {
                "round": "II",
                "nominatedBy": "Lietuvos Respublikos liberalų sąjūdis",
                "elected": False,
            },
        )
        self.assertFalse(self.juska["kandidatavimas"]["isrinktas"])

    def test_kandidatavimas_dual_candidates_carry_both_roles(self) -> None:
        # 379 people stood for both a council seat and the mayoralty under one
        # VRK candidate id; the two candidacies are decided independently.
        for name in ("dauksys", "cesiulis", "mitrofanovas", "jareckas"):
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                self.assertEqual(
                    payload["kandidatavimas"]["roles"], ["tarybos-narys", "meras"]
                )
                self.assertIsInstance(payload["kandidatavimas"]["tarybosNarys"], dict)
                self.assertIsInstance(payload["kandidatavimas"]["meras"], dict)

        # Elected mayor in round II; the list seat went to the runner-up rules.
        with self.subTest(candidate="cesiulis"):
            self.assertEqual(
                self.cesiulis["kandidatavimas"]["meras"],
                {
                    "round": "II",
                    "nominatedBy": "Lietuvos socialdemokratų partija",
                    "elected": True,
                },
            )
            self.assertFalse(self.cesiulis["kandidatavimas"]["tarybosNarys"]["elected"])
            self.assertTrue(self.cesiulis["kandidatavimas"]["isrinktas"])

        # Elected mayor in round I.
        with self.subTest(candidate="mitrofanovas"):
            self.assertEqual(
                self.mitrofanovas["kandidatavimas"]["meras"],
                {
                    "round": "I",
                    "nominatedBy": "Lietuvos socialdemokratų partija",
                    "elected": True,
                },
            )
            self.assertFalse(self.mitrofanovas["kandidatavimas"]["tarybosNarys"]["elected"])

        # Jareckas is nominated for mayor by one of the coalition's two parties
        # while standing on the coalition's list — the two nominations differ.
        with self.subTest(candidate="jareckas"):
            self.assertEqual(
                self.jareckas["kandidatavimas"]["meras"],
                {
                    "round": "I",
                    "nominatedBy": "Lietuvos valstiečių ir žaliųjų sąjunga",
                    "elected": True,
                },
            )
            self.assertEqual(
                self.jareckas["kandidatavimas"]["tarybosNarys"]["partyList"]["name"],
                "VYTO JARECKO koalicija „VIENINGI BIRŽAI“ (Lietuvos valstiečių ir "
                "žaliųjų sąjunga, Lietuvos Respublikos liberalų sąjūdis)",
            )

    def test_dauksys_won_the_council_seat_and_lost_the_mayoralty(self) -> None:
        # The asymmetry that a single "elected" boolean would destroy: Daukšys
        # took his committee list's first seat and was beaten in the mayoral
        # run-off. isrinktas is the OR of the two candidacies, so it is true
        # even though meras.elected is false — and his profile note is the
        # list-seat one, not the mayoral one (see test_profilis_pastaba_forms).
        kandidatavimas = self.dauksys["kandidatavimas"]
        self.assertEqual(kandidatavimas["roles"], ["tarybos-narys", "meras"])
        self.assertEqual(
            _listed(kandidatavimas["tarybosNarys"]),
            {
                "partyList": {
                    "id": "27808",
                    "number": 3,
                    "name": "Visuomeninis rinkimų komitetas „Už Alytų“",
                },
                "listPosition": 1,
                "postElectionPosition": 1,
                "elected": True,
            },
        )
        self.assertEqual(
            kandidatavimas["meras"],
            {
                "round": "II",
                "nominatedBy": "Visuomeninis rinkimų komitetas „Už Alytų“",
                "elected": False,
            },
        )
        self.assertTrue(kandidatavimas["isrinktas"])
        # The man who beat him in the same municipality and round.
        self.assertTrue(self.cesiulis["kandidatavimas"]["meras"]["elected"])
        self.assertEqual(
            self.cesiulis["kandidatavimas"]["savivaldybe"],
            kandidatavimas["savivaldybe"],
        )

    # ------------------------------------------------------------------
    # Section presence
    # ------------------------------------------------------------------

    def test_normalized_section_order_for_mayoral_candidates(self) -> None:
        for name in self.MAYORAL:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                self.assertEqual(list(payload["normalized"].keys()), MAYORAL_SECTIONS)

    def test_council_only_candidates_have_no_campaign_section(self) -> None:
        # Not a gap in the scrape: a council candidate registers no political
        # campaign of their own — the party list does — so VRK publishes five
        # tabs for them and never a campaign one. The absence is expected, and
        # the candidate_samples expectation above is what keeps it from being
        # reported as a MissingExpectedTab anomaly.
        for name in self.COUNCIL_ONLY:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                self.assertEqual(list(payload["normalized"].keys()), BASE_SECTIONS)
                self.assertNotIn(
                    "politinesKampanijosDalyvioDuomenys", payload["rawData"]
                )
                self.assertEqual(payload["kandidatavimas"]["roles"], ["tarybos-narys"])
                self.assertNotIn(
                    "politines-kampanijos-dalyvio-duomenys",
                    expected_tabs_for(payload["kandidatavimas"]),
                )

    def test_raw_data_section_order(self) -> None:
        # One mayoral page and one council-only page, both ones a clone carries.
        self.assertEqual(
            list(self.mitrofanovas["rawData"].keys()),
            [
                "profile",
                "anketa",
                "biografija",
                "turtoIrPajamuDeklaracijos",
                "privaciuInteresuDeklaracija",
                "politinesKampanijosDalyvioDuomenys",
                "kita",
            ],
        )
        self.assertEqual(
            list(self.ziliene["rawData"].keys()),
            [
                "profile",
                "anketa",
                "biografija",
                "turtoIrPajamuDeklaracijos",
                "privaciuInteresuDeklaracija",
                "kita",
            ],
        )

    # ------------------------------------------------------------------
    # profilis
    # ------------------------------------------------------------------

    def test_profilis_shape_and_photo(self) -> None:
        for name in self.EVERYONE:
            with self.subTest(candidate=name):
                profilis = getattr(self, name)["normalized"]["profilis"]
                self.assertEqual(
                    list(profilis.keys()),
                    ["vardas-pavarde", "pastaba", "nuotrauka", "kita", "kandidatuoja-i", "dokumentu-pateikimo-data"],
                )
        with self.subTest(candidate="dauksys"):
            self.assertEqual(self.dauksys["normalized"]["profilis"]["vardas-pavarde"], "GEDIMINAS DAUKŠYS")

        # This vintage embeds the portrait; it is externalized to a sidecar
        # file and both photo fields carry the relative path.
        for name in self.MAYORAL:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                expected = f"photos/{payload['candidateId']}.jpg"
                self.assertEqual(payload["normalized"]["profilis"]["nuotrauka"], expected)
                self.assertEqual(payload["rawData"]["profile"]["photoSrc"], expected)
                self.assertGreater(payload["rawData"]["profile"]["photoMeta"]["bytes"], 0)

        # The three council-only fixtures publish no portrait at all — their
        # pages carry no image element, not an image the parser missed.
        for name in self.COUNCIL_ONLY:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                self.assertIsNone(payload["normalized"]["profilis"]["nuotrauka"])
                self.assertEqual(
                    payload["rawData"]["profile"].get("candidatePhoto"), None
                )

    def test_profilis_kita_keys_vary_by_role(self) -> None:
        # Council-only pages carry no nomination line and no round.
        for name in self.COUNCIL_ONLY:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                kita = payload["normalized"]["profilis"]["kita"]
                self.assertEqual(
                    list(kita.keys()),
                    [
                        "savivaldybe",
                        "sarasas",
                        "numeris-sarase",
                        "porinkiminis-numeris-sarase",
                    ],
                )
                self.assertNotIn("turas", kita)

        # Every mayoral candidate — dual or mayor-only — is nominated under the
        # single 2019 label. Note there is no "ir": 2019 says "Iškėlė į tarybos
        # narius - merus", where 2023 says "Iškėlė į tarybos narius ir merus"
        # for dual candidates and "Iškėlė į savivaldybės merus" for mayor-only
        # ones. Keying off the 2023 wording finds nothing here.
        for name in self.MAYORAL:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                kita = payload["normalized"]["profilis"]["kita"]
                self.assertEqual(
                    list(kita.keys()),
                    [
                        "savivaldybe",
                        "iskele-i-tarybos-narius-merus",
                        "turas",
                        "sarasas",
                        "numeris-sarase",
                        "porinkiminis-numeris-sarase",
                    ],
                )
                self.assertEqual(
                    kita["iskele-i-tarybos-narius-merus"]["pavadinimas"],
                    "Iškėlė į tarybos narius - merus",
                )
                self.assertEqual(
                    kita["turas"]["reiksme"],
                    payload["kandidatavimas"]["meras"]["round"],
                )
                self.assertEqual(
                    kita["iskele-i-tarybos-narius-merus"]["reiksme"],
                    payload["kandidatavimas"]["meras"]["nominatedBy"],
                )

    def test_profilis_kita_values(self) -> None:
        kita = self.armonas["normalized"]["profilis"]["kita"]
        self.assertEqual(kita["savivaldybe"]["pavadinimas"], "Savivaldybė")
        self.assertEqual(kita["savivaldybe"]["reiksme"], "Biržų rajono (6)")
        self.assertTrue(
            kita["savivaldybe"]["nuorodos"][0].endswith(
                "savKandidataiApygardoje_rpgId-19962.html"
            )
        )
        self.assertEqual(kita["numeris-sarase"]["reiksme"], "1")
        self.assertEqual(kita["porinkiminis-numeris-sarase"]["reiksme"], "2")
        self.assertEqual(
            kita["sarasas"]["reiksme"],
            self.armonas["kandidatavimas"]["tarybosNarys"]["partyList"]["name"],
        )

        # Mayor-only candidates stand on no list, so the three list rows are
        # published empty rather than dropped.
        for name in ("juska", "mockevicius"):
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                mayor_kita = payload["normalized"]["profilis"]["kita"]
                self.assertIsNone(mayor_kita["sarasas"]["reiksme"])
                self.assertIsNone(mayor_kita["numeris-sarase"]["reiksme"])
                self.assertIsNone(mayor_kita["porinkiminis-numeris-sarase"]["reiksme"])
                self.assertIsNone(payload["kandidatavimas"]["tarybosNarys"])

        # Self-nomination is written in the nomination row itself.
        with self.subTest(candidate="mockevicius"):
            self.assertEqual(
                self.mockevicius["normalized"]["profilis"]["kita"][
                    "iskele-i-tarybos-narius-merus"
                ]["reiksme"],
                "išsikėlė pats",
            )

    def test_profilis_pastaba_forms(self) -> None:
        # Three shapes appear on the 2019 pages, all gendered.
        #
        # 1. The list-seat note, naming the list in the genitive. A dual
        #    candidate who won the seat but lost the mayoralty (Daukšys) gets
        #    the list note, not the mayoral one.
        list_seat_notes = {
            "ziliene": "Išrinkta pagal Lietuvos valstiečių ir žaliųjų sąjungos sąrašą",
            "armonas": (
                "Išrinktas pagal VYTO JARECKO koalicijos „VIENINGI BIRŽAI“ (Lietuvos "
                "valstiečių ir žaliųjų sąjungos, Lietuvos Respublikos liberalų "
                "sąjūdžio) sąrašą"
            ),
            "dauksys": "Išrinktas pagal Visuomeninio rinkimų komiteto „Už Alytų“ sąrašą",
        }
        # 2. The mayoral note, naming the municipality and the round.
        mayoral_notes = {
            "mitrofanovas": "Išrinktas Akmenės rajono (Nr.1) savivaldybėje I ture",
            "jareckas": "Išrinktas Biržų rajono (Nr.6) savivaldybėje I ture",
            "cesiulis": "Išrinktas Alytaus miesto (Nr.2) savivaldybėje II ture",
            "mockevicius": "Išrinktas Jurbarko rajono (Nr.12) savivaldybėje II ture",
        }
        for name, note in {**list_seat_notes, **mayoral_notes}.items():
            with self.subTest(candidate=name):
                self.assertEqual(getattr(self, name)["normalized"]["profilis"]["pastaba"], note)

        # 3. Nothing at all, for everyone who won neither contest.
        for name in ("aleksejevaite", "juska"):
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                self.assertIsNone(payload["normalized"]["profilis"]["pastaba"])
                self.assertFalse(payload["kandidatavimas"]["isrinktas"])

        # The note and the sitemap's elected flags never disagree.
        for name in self.EVERYONE:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                self.assertEqual(
                    payload["normalized"]["profilis"]["pastaba"] is not None,
                    payload["kandidatavimas"]["isrinktas"],
                )

    # ------------------------------------------------------------------
    # anketa
    # ------------------------------------------------------------------

    def test_anketa_key_set_is_the_2016_era_one(self) -> None:
        # Q5-Q21 with the biography questions inside the anketa — no separate
        # biography question block, no membership table, no conviction detail
        # sub-object. This is the meru_2017 shape, not the 2023 one.
        for name in self.EVERYONE:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                self.assertEqual(
                    list(payload["normalized"]["anketa"].keys()), ANKETA_KEYS
                )

    def test_anketa_core_fields(self) -> None:
        # Q6 is answered "Neskelbiamas" throughout this election — the address
        # is withheld on the page, not missing from the parse.
        for name in self.EVERYONE:
            with self.subTest(candidate=name):
                self.assertEqual(
                    getattr(self, name)["normalized"]["anketa"]["adresas"], "Neskelbiamas"
                )

        with self.subTest(candidate="dauksys"):
            anketa = self.dauksys["normalized"]["anketa"]
            self.assertEqual(anketa["gimimo-data"], "1963-04-29")
            self.assertEqual(anketa["gimimo-vieta"], "Alytus")
            self.assertEqual(anketa["tautybe"], "Lietuvis")
            self.assertEqual(anketa["uzsienio-kalbos"], ["Anglų", "Rusų", "Lenkų"])
            self.assertEqual(anketa["pagrindine-darboviete"], "UAB Vėtrija, Direktorius")
            self.assertEqual(anketa["pomegiai"], "Futbolas, žvejyba, kalnų slidinėjimas")
            self.assertEqual(anketa["seimine-padetis"], "Vedęs")
            self.assertEqual(anketa["sutuoktinio-vardas-pavarde"], "Inga")
            self.assertEqual(anketa["vaiku-vardai-pavardes"], "Laurynas, Eglė ir Martynas")
            # "Nenurodė" normalizes to null rather than being carried through.
            self.assertIsNone(anketa["politine-organizacija"])
            self.assertIsNone(anketa["kita-apie-save"])

        # Feminine forms occur.
        with self.subTest(candidate="aleksejevaite"):
            anketa = self.aleksejevaite["normalized"]["anketa"]
            self.assertEqual(anketa["tautybe"], "Lietuvė")
            self.assertEqual(
                anketa["politine-organizacija"],
                "Jokiai politinei partinei nepriklausau ir nesu priklausiusi.",
            )

    def test_anketa_of_a_candidate_who_answered_nothing(self) -> None:
        # Juška filled in Q5, Q6 and the declarations and answered "Nenurodė"
        # to every one of Q10-Q21. All of these nulls are on the page.
        anketa = self.juska["normalized"]["anketa"]
        self.assertEqual(anketa["gimimo-data"], "1960-05-11")
        for key in (
            "gimimo-vieta",
            "tautybe",
            "pedagoginis-vardas",
            "politine-organizacija",
            "pagrindine-darboviete",
            "visuomenine-veikla",
            "pomegiai",
            "seimine-padetis",
            "sutuoktinio-vardas-pavarde",
            "vaiku-vardai-pavardes",
            "kita-apie-save",
        ):
            with self.subTest(key=key):
                self.assertIsNone(anketa[key])
        self.assertEqual(anketa["uzsienio-kalbos"], [])
        self.assertEqual(anketa["issilavinimas"], {"aprasas": None, "irasai": []})
        self.assertEqual(anketa["anksciau-isrinktas"], {"aprasas": None, "irasai": []})

    def test_record_tables_attached_to_their_questions(self) -> None:
        with self.subTest(candidate="aleksejevaite"):
            anketa = self.aleksejevaite["normalized"]["anketa"]
            issilavinimas = anketa["issilavinimas"]["irasai"]
            self.assertEqual(len(issilavinimas), 3)
            self.assertEqual(
                issilavinimas[0],
                {
                    "issilavinimas": "Aukštasis universitetinis",
                    "mokymo-istaigos-pavadinimas": "Mykolo Romerio universitetas",
                    "specialybe": "Civilinė teisė",
                    "baigimo-metai": "2016",
                },
            )
            # Q12 and Q15 render as record tables with no free-text description
            # in this era, so `aprasas` is legitimately null wherever records
            # exist.
            self.assertIsNone(anketa["issilavinimas"]["aprasas"])
            # Never elected before: the table is absent, the list empty.
            self.assertEqual(anketa["anksciau-isrinktas"]["irasai"], [])

        with self.subTest(candidate="dauksys"):
            mandates = self.dauksys["normalized"]["anketa"]["anksciau-isrinktas"]
            self.assertIsNone(mandates["aprasas"])
            self.assertEqual(
                mandates["irasai"],
                [
                    {
                        "institucijos-pavadinimas-pareigos": (
                            "Alytaus miesto savivaldybės taryba, Tarybos narys"
                        ),
                        "laikotarpis": "2000 - 2015",
                    }
                ],
            )

    def test_unnumbered_rows_matched_by_prompt(self) -> None:
        # Two rows carry no question number. The first asks for the pedagogic
        # title *and* the academic degree in one prompt ("Jei turite,
        # nurodykite pedagoginį vardą, mokslo laipsnį"), which is why a degree
        # lands under `pedagoginis-vardas` — one published row, one field.
        for name in ("dauksys", "aleksejevaite"):
            with self.subTest(candidate=name):
                self.assertEqual(
                    getattr(self, name)["normalized"]["anketa"]["pedagoginis-vardas"],
                    "Magistras",
                )
        with self.subTest(candidate="dauksys"):
            self.assertEqual(
                self.dauksys["normalized"]["anketa"]["sutuoktinio-vardas-pavarde"], "Inga"
            )

    def test_pareiskimai_are_the_savivaldybiu_tarybu_istatymas_declarations(
        self,
    ) -> None:
        # This election is run under the savivaldybių tarybų rinkimų įstatymas
        # (36 str. 11-12 d.), not the Rinkimų kodeksas. The sub-question numbers
        # are written without a dot ("8.2 Ar nesate ..."), which a strict
        # question-number pattern reads as question 8 and collapses onto the
        # section heading.
        #
        # Every answer is compared against what the page publishes rather than
        # against a hardcoded "Ne". An earlier version asserted "Ne" for the
        # conviction question across the whole fixture set, which certified as
        # working the one path that was broken — a candidate who answers "Taip"
        # used to lose the entire questionnaire.
        for name in self.EVERYONE:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                pareiskimai = payload["normalized"]["anketa"]["pareiskimai"]
                published = {
                    str(row.get("questionNumber")): row.get("answer")
                    for row in payload["rawData"]["anketa"]["rows"]
                }
                self.assertEqual(
                    pareiskimai["ar-atliekate-karo-tarnyba"], published["8.2"]
                )
                self.assertEqual(
                    pareiskimai["ar-turite-kitos-valstybes-pilietybe"], published["8.5"]
                )
                self.assertEqual(
                    pareiskimai["ar-buvote-pripazintas-kaltu"], published["9"]
                )

        # Both answers occur in the fixture set, so the assertion above is not
        # vacuous in either direction.
        with self.subTest("both answers occur in the fixture set"):
            answers = {
                getattr(self, name)["normalized"]["anketa"]["pareiskimai"][
                    "ar-buvote-pripazintas-kaltu"
                ]
                for name in self.EVERYONE
            }
            self.assertEqual(answers, {"Ne", "Taip"})

        # Two declarations in the fixture set carry a non-default answer, and
        # both are on the page — a parser that always returned the negative
        # form would still look right on eight of the nine fixtures.
        #
        # Q8.3: Jareckas was the sitting Biržų mayor, so he declared "Einu" —
        # he does hold office incompatible with a council seat.
        with self.subTest(candidate="jareckas"):
            self.assertEqual(
                self.jareckas["normalized"]["anketa"]["pareiskimai"][
                    "ar-eina-nesuderinamas-pareigas"
                ],
                "Einu",
            )
        # Q8.4: Aleksejevaitė declared "Esu" — a member of another state's
        # elected authority.
        with self.subTest(candidate="aleksejevaite"):
            self.assertEqual(
                self.aleksejevaite["normalized"]["anketa"]["pareiskimai"][
                    "ar-kitos-valstybes-institucijos-narys"
                ],
                "Esu",
            )
        for name in self.EVERYONE:
            with self.subTest(candidate=name):
                pareiskimai = getattr(self, name)["normalized"]["anketa"]["pareiskimai"]
                self.assertEqual(
                    pareiskimai["ar-eina-nesuderinamas-pareigas"],
                    "Einu" if name == "jareckas" else "Neinu",
                )
                self.assertEqual(
                    pareiskimai["ar-kitos-valstybes-institucijos-narys"],
                    "Esu" if name == "aleksejevaite" else "Nesu",
                )

    def test_every_published_declaration_is_normalized(self) -> None:
        # 2019 asks four declarations the April 2017 pages do not: Q8.1 (their
        # sub-questions start at 8.2) and Q9.2-9.4 (absent entirely). Inheriting
        # the 2017 mapping unchanged parsed all four into rawData and dropped
        # them from normalized — conviction-related answers lost for the whole
        # election. Keys follow meru_2021, which asks the same set under the
        # same statute.
        #
        # The list is exact on purpose: the earlier version of this test
        # prescribed only six keys, which would have locked in the loss of
        # 9.2-9.4 the moment it went green.
        for name in self.EVERYONE:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                rows = payload["rawData"]["anketa"]["rows"]
                published = {
                    str(row.get("questionNumber")): row.get("answer") for row in rows
                }
                for number in ("8.1", "8.2", "8.3", "8.4", "8.5", "9", "9.2", "9.3", "9.4"):
                    self.assertIn(number, published, f"page does not publish Q{number}")

                pareiskimai = payload["normalized"]["anketa"]["pareiskimai"]
                self.assertEqual(
                    list(pareiskimai.keys()),
                    [
                        "ar-nebaigta-teismo-paskirta-bausme",
                        "ar-atliekate-karo-tarnyba",
                        "ar-eina-nesuderinamas-pareigas",
                        "ar-kitos-valstybes-institucijos-narys",
                        "ar-turite-kitos-valstybes-pilietybe",
                        "ar-buvote-pripazintas-kaltu",
                        "ar-veika-dekriminalizuota",
                        "ar-buvote-pripazintas-kaltu-uzsienyje",
                        "ar-buvote-pripazintas-kaltu-del-politinio-persekiojimo",
                    ],
                )
                # Every declaration the page answers must reach normalized.
                self.assertEqual(
                    pareiskimai["ar-nebaigta-teismo-paskirta-bausme"], published["8.1"]
                )
                self.assertEqual(pareiskimai["ar-veika-dekriminalizuota"], published["9.2"])
                self.assertEqual(
                    pareiskimai["ar-buvote-pripazintas-kaltu-uzsienyje"], published["9.3"]
                )

    def test_a_declared_conviction_keeps_the_whole_questionnaire(self) -> None:
        # VRK nests the conviction-detail table inside the anketa table for any
        # candidate who answers Q9 "Taip". A recursive <th> lookup used to
        # classify the whole anketa as a records table, so these candidates lost
        # every question from birth date to nationality along with all nine
        # declarations — silently, with no anomaly raised. This fixture is the
        # only one in the set that answers "Taip".
        payload = self.orda
        anketa = payload["normalized"]["anketa"]

        self.assertEqual(anketa["pareiskimai"]["ar-buvote-pripazintas-kaltu"], "Taip")
        self.assertEqual(anketa["gimimo-data"], "1966-07-26")
        self.assertEqual(anketa["gimimo-vieta"], "Kuršėnų m., Šiaulių raj.")
        self.assertEqual(anketa["tautybe"], "Lietuvis")
        self.assertEqual(anketa["adresas"], "Neskelbiamas")
        # The block used to collapse to 13 rows; a full questionnaire has 27,
        # plus the captured Q9.1 conviction-detail records row.
        self.assertEqual(len(payload["rawData"]["anketa"]["rows"]), 28)
        for value in anketa["pareiskimai"].values():
            self.assertIsNotNone(value)

    def test_conviction_details_are_normalized(self) -> None:
        # Q9.1 lists each conviction — date, country, court and offence — in a
        # table VRK nests inside a row of its own. The shared 2019-era parse
        # used to drop that row before anything could read it, so the details
        # reached neither rawData nor normalized. The keys and the shape match
        # meru_2021, which asks the same questions under the same statute.
        payload = self.orda
        self.assertEqual(
            payload["normalized"]["anketa"]["teistumo-detales"],
            {
                "irasai": [
                    {
                        "nuosprendzio-data": "1988",
                        "nuosprendzio-valstybe": "LTSR",
                        "nuosprendzio-institucija": "LTSR Aukščiausiasis Teismas",
                        "nusikalstama-veika": "Chuliganizmas",
                    }
                ]
            },
        )
        # Every candidate carries the key; without a "Taip" answer it is empty.
        for name in self.EVERYONE:
            with self.subTest(candidate=name):
                anketa = getattr(self, name)["normalized"]["anketa"]
                self.assertIn("teistumo-detales", anketa)
                if anketa["pareiskimai"]["ar-buvote-pripazintas-kaltu"] != "Taip":
                    self.assertEqual(anketa["teistumo-detales"], {"irasai": []})

    # ------------------------------------------------------------------
    # biografija
    # ------------------------------------------------------------------

    def test_biografija_is_free_text(self) -> None:
        # 2016-era pages publish the biography as one prose block, not the
        # question-keyed object of the 2023+ modules.
        for name in self.EVERYONE:
            with self.subTest(candidate=name):
                self.assertEqual(
                    list(getattr(self, name)["normalized"]["biografija"].keys()), ["tekstas"]
                )

        with self.subTest(candidate="dauksys"):
            tekstas = self.dauksys["normalized"]["biografija"]["tekstas"]
            self.assertTrue(tekstas.startswith("Gimė 1963 m. balandžio 29 d. Alytuje."))
            self.assertIn("Vilniaus universiteto", tekstas)
        with self.subTest(candidate="mockevicius"):
            self.assertTrue(
                self.mockevicius["normalized"]["biografija"]["tekstas"].startswith(
                    "Gimė 1965 m. gruodžio 18 d. Jurbarke."
                )
            )

        # The three council-only fixtures have an empty biography tab: VRK
        # wrote no biography for them, so null is the page's own answer.
        for name in self.COUNCIL_ONLY:
            with self.subTest(candidate=name):
                self.assertIsNone(getattr(self, name)["normalized"]["biografija"]["tekstas"])

    # ------------------------------------------------------------------
    # turto ir pajamu deklaracijos
    # ------------------------------------------------------------------

    def test_turto_ir_pajamu_key_order(self) -> None:
        for name in self.EVERYONE:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                self.assertEqual(
                    list(payload["normalized"]["turto-ir-pajamu-deklaracijos"].keys()),
                    TURTO_PAJAMU_BLOCK_KEYS,
                )

    def test_every_published_amount_reaches_the_normalized_record(self) -> None:
        # The regression this whole block exists for: with the 2017 income
        # aliases, `gautos-pajamos` and `sumoketas-pajamu-mokestis` came out
        # null for 9 of 9 fixtures — and for the whole election — while the
        # figures sat untouched in rawData. Nothing may be null when the page
        # prints a number.
        for name in self.EVERYONE:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                normalized = payload["normalized"]["turto-ir-pajamu-deklaracijos"]
                published = _published_amounts(payload)
                # All seven rows are printed on every 2019 declaration page.
                self.assertEqual(sorted(published), sorted(TURTO_PAJAMU_KEYS))
                for key in TURTO_PAJAMU_KEYS:
                    self.assertIsNotNone(
                        normalized[key],
                        f"{key} is null although the page publishes "
                        f"{published[key]}",
                    )
                    self.assertEqual(normalized[key], published[key], key)

    def test_turto_ir_pajamu_amounts(self) -> None:
        # The comma decimal separator parses to a fraction; every 2019 page
        # publishes one GPM308 extract for 2017, gyventojo-seimos scope. The
        # per-extract `deklaracijos` list is pinned once, in
        # test_gpm308_breakdown_is_normalized below — here the scalars.
        def scalars(payload: dict) -> dict:
            block = payload["normalized"]["turto-ir-pajamu-deklaracijos"]
            return {k: v for k, v in block.items() if k != "deklaracijos"}

        GPM308_2017 = {
            "deklaracijos-metai": 2017,
            "deklaracijos-forma": "GPM308",
            "deklaracijos-apimtis": "gyventojo-seimos",
        }
        expected = {
            "dauksys": {
                "privalomas-registruoti-turtas": 29223,
                "vertybiniai-popieriai-meno-kuriniai-juvelyriniai-dirbiniai": 91805,
                "pinigines-lesos": 76824,
                "suteiktos-paskolos": 0,
                "gautos-paskolos": 0,
                "gautos-pajamos": 12023.63,
                "sumoketas-pajamu-mokestis": 1345,
                "individualios-veiklos-pajamos": 0,
                "individualios-veiklos-atskaitymai": 0,
                "turto-pardavimo-pajamos": 0,
                "turto-isigijimo-kaina": 0,
                **GPM308_2017,
            },
            "ziliene": {
                "privalomas-registruoti-turtas": 246338,
                "vertybiniai-popieriai-meno-kuriniai-juvelyriniai-dirbiniai": 0,
                "pinigines-lesos": 24674,
                "suteiktos-paskolos": 0,
                "gautos-paskolos": 0,
                "gautos-pajamos": 242774.5,
                "sumoketas-pajamu-mokestis": 4855,
                "individualios-veiklos-pajamos": 202389,
                "individualios-veiklos-atskaitymai": 139802.02,
                "turto-pardavimo-pajamos": 976,
                "turto-isigijimo-kaina": 976,
                **GPM308_2017,
            },
            "armonas": {
                "privalomas-registruoti-turtas": 481880,
                "vertybiniai-popieriai-meno-kuriniai-juvelyriniai-dirbiniai": 0,
                "pinigines-lesos": 13241,
                "suteiktos-paskolos": 0,
                "gautos-paskolos": 142671,
                "gautos-pajamos": 395658.6,
                "sumoketas-pajamu-mokestis": 6785,
                "individualios-veiklos-pajamos": 347357,
                "individualios-veiklos-atskaitymai": 212264,
                "turto-pardavimo-pajamos": 0,
                "turto-isigijimo-kaina": 0,
                **GPM308_2017,
            },
            "mockevicius": {
                "privalomas-registruoti-turtas": 9413,
                "vertybiniai-popieriai-meno-kuriniai-juvelyriniai-dirbiniai": 29,
                "pinigines-lesos": 3173,
                "suteiktos-paskolos": 0,
                "gautos-paskolos": 0,
                "gautos-pajamos": 34241.13,
                "sumoketas-pajamu-mokestis": 5136,
                "individualios-veiklos-pajamos": 0,
                "individualios-veiklos-atskaitymai": 0,
                "turto-pardavimo-pajamos": 0,
                "turto-isigijimo-kaina": 0,
                **GPM308_2017,
            },
            # A declaration whose asset half is all zeros — the rows are
            # published as "0 EUR", so zero and "not declared" stay
            # distinguishable.
            "aleksejevaite": {
                "privalomas-registruoti-turtas": 0,
                "vertybiniai-popieriai-meno-kuriniai-juvelyriniai-dirbiniai": 0,
                "pinigines-lesos": 0,
                "suteiktos-paskolos": 0,
                "gautos-paskolos": 0,
                "gautos-pajamos": 11599.07,
                "sumoketas-pajamu-mokestis": 1710,
                "individualios-veiklos-pajamos": 0,
                "individualios-veiklos-atskaitymai": 0,
                "turto-pardavimo-pajamos": 0,
                "turto-isigijimo-kaina": 0,
                **GPM308_2017,
            },
        }
        for name, amounts in expected.items():
            with self.subTest(candidate=name):
                self.assertEqual(scalars(getattr(self, name)), amounts)
        with self.subTest(candidate="cesiulis"):
            self.assertEqual(
                self.cesiulis["normalized"]["turto-ir-pajamu-deklaracijos"][
                    "suteiktos-paskolos"
                ],
                29049,
            )

    def test_gpm308_breakdown_is_normalized(self) -> None:
        # 2019 also publishes individual-activity income, its deductions, and
        # asset-sale income with its acquisition cost. Until issue #98 nothing
        # normalized them — this test used to pin them *out* of the block —
        # and the shared declaration reading now carries them as first-class
        # keys plus a per-extract `deklaracijos` list, while rawData keeps the
        # published rows as ever.
        armonas_raw = self.armonas["rawData"]["turtoIrPajamuDeklaracijos"]
        labels = {
            " ".join(str(item["key"]).split())
            for section in armonas_raw["sections"]
            for item in section["items"]
        }
        self.assertIn("Deklaruota individualios veiklos pajamų suma", labels)
        normalized = self.armonas["normalized"]["turto-ir-pajamu-deklaracijos"]
        self.assertEqual(normalized["individualios-veiklos-pajamos"], 347357)
        self.assertEqual(
            normalized["deklaracijos"],
            [
                {
                    "pavadinimas": (
                        "METINĖS GYVENTOJO (ŠEIMOS) TURTO DEKLARACIJOS "
                        "PAGRINDINIŲ DUOMENŲ IŠRAŠAS (2017 m.)"
                    ),
                    "rusis": "turto",
                    "apimtis": "gyventojo-seimos",
                    "metai": 2017,
                    "forma": None,
                    "reiksmes": {
                        "privalomas-registruoti-turtas": 481880,
                        "vertybiniai-popieriai-meno-kuriniai-juvelyriniai-dirbiniai": 0,
                        "pinigines-lesos": 13241,
                        "suteiktos-paskolos": 0,
                        "gautos-paskolos": 142671,
                    },
                },
                {
                    "pavadinimas": (
                        "METINĖS PAJAMŲ MOKESČIO DEKLARACIJOS GPM308 FORMOS "
                        "PAGRINDINIŲ DUOMENŲ IŠRAŠAS (2017 m.)"
                    ),
                    "rusis": "pajamu",
                    "apimtis": None,
                    "metai": 2017,
                    "forma": "GPM308",
                    "reiksmes": {
                        "gautos-pajamos": 395658.6,
                        "individualios-veiklos-pajamos": 347357,
                        "individualios-veiklos-atskaitymai": 212264,
                        "turto-pardavimo-pajamos": 0,
                        "turto-isigijimo-kaina": 0,
                        "sumoketas-pajamu-mokestis": 6785,
                    },
                },
            ],
        )

    # ------------------------------------------------------------------
    # privaciu interesu deklaracija
    # ------------------------------------------------------------------

    def test_privaciu_interesu_sections_keyed_by_id(self) -> None:
        # The 2016-era private-interest pages use ID001x section anchors rather
        # than the named sections of the 2023 modules.
        with self.subTest(candidate="dauksys"):
            privaciu = self.dauksys["normalized"]["privaciu-interesu-deklaracija"]
            self.assertEqual(privaciu["deklaruojantis-asmuo"], "GEDIMINAS DAUKŠYS")
            sutuoktinis = privaciu[
                "deklaruojancio-asmens-sutuoktinis-sugyventinis-partneris"
            ]
            self.assertEqual(sutuoktinis["vardas"], "INGA")
            self.assertEqual(sutuoktinis["pavarde"], "DAUKŠIENĖ")
            self.assertEqual(len(privaciu["id001j"]), 3)
            self.assertEqual(
                privaciu["id001j"][0]["juridinio-asmens-pavadinimas"],
                "ALYTAUS APSKRITIES FUTBOLO FEDERACIJA",
            )
            self.assertEqual(privaciu["id001j"][0]["rysio-pradzios-data"], "2012-04-27")
            self.assertIsNone(privaciu["id001j"][0]["rysio-pabaigos-data"])

        # Sections appear only when the declaration carries them, and the set
        # differs per declarant — id001s/id001a/id001f/id001i all occur.
        for name, sections in (
            ("cesiulis", ["id001j", "id001s", "id001i"]),
            ("mitrofanovas", ["id001j", "id001s", "id001f"]),
        ):
            with self.subTest(candidate=name):
                self.assertEqual(
                    list(getattr(self, name)["normalized"]["privaciu-interesu-deklaracija"].keys()),
                    [
                        "deklaruojantis-asmuo",
                        "deklaruojancio-asmens-sutuoktinis-sugyventinis-partneris",
                        *sections,
                    ],
                )

        # An unmarried declarant still gets the spouse block, with null fields
        # rather than the block being dropped.
        with self.subTest(candidate="aleksejevaite"):
            aleksejevaite = self.aleksejevaite["normalized"][
                "privaciu-interesu-deklaracija"
            ]
            self.assertEqual(
                list(aleksejevaite.keys()),
                [
                    "deklaruojantis-asmuo",
                    "deklaruojancio-asmens-sutuoktinis-sugyventinis-partneris",
                ],
            )
            self.assertEqual(
                aleksejevaite["deklaruojancio-asmens-sutuoktinis-sugyventinis-partneris"],
                {
                    "vardas": None,
                    "pavarde": None,
                    "sutuoktinio-sugyventinio-partnerio-darboviete-kitos-darbovietes-"
                    "nurodomos-id001j-priede": None,
                },
            )

    # ------------------------------------------------------------------
    # politines kampanijos dalyvio duomenys
    # ------------------------------------------------------------------

    def test_campaign_shape(self) -> None:
        for name in self.MAYORAL:
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                campaigns = payload["normalized"][
                    "politines-kampanijos-dalyvio-duomenys"
                ]
                self.assertEqual(len(campaigns), 1)
                self.assertEqual(
                    list(campaigns[0].keys()),
                    [
                        "statusas",
                        "registravimo-data",
                        "sprendimo-numeris",
                        "kontaktai",
                        "izdininkas",
                        "auditorius",
                        "aukos-pagal-sekcija",
                        "finansavimo-ataskaitos",
                        "sutartys",
                        "sprendimai",
                    ],
                )

    def test_represented_participants_publish_only_a_status(self) -> None:
        # Five of the six mayoral fixtures are "Atstovaujamasis" — represented
        # by their party's or committee's candidate list, which holds the
        # money. Their participant page carries a status and two contact rows
        # and literally nothing else: no registration date, no treasurer, no
        # donations table. The empties are the page, not a failed fetch.
        for name in ("dauksys", "cesiulis", "juska", "mitrofanovas", "jareckas"):
            with self.subTest(candidate=name):
                payload = getattr(self, name)
                campaign = payload["normalized"][
                    "politines-kampanijos-dalyvio-duomenys"
                ][0]
                self.assertEqual(campaign["statusas"], "Atstovaujamasis")
                self.assertEqual(
                    list(campaign["kontaktai"].keys()),
                    ["telefonas-pasiteirauti", "el-pastas"],
                )
                self.assertEqual(campaign["kontaktai"]["el-pastas"], "neskelbtina")
                self.assertIsNone(campaign["registravimo-data"])
                self.assertIsNone(campaign["sprendimo-numeris"])
                self.assertEqual(campaign["izdininkas"], {})
                self.assertEqual(campaign["auditorius"], {})
                self.assertEqual(campaign["aukos-pagal-sekcija"], {})
                self.assertEqual(campaign["finansavimo-ataskaitos"], [])
                self.assertEqual(campaign["sutartys"], [])
                self.assertEqual(campaign["sprendimai"], [])

                raw = payload["rawData"]["politinesKampanijosDalyvioDuomenys"][
                    "campaigns"
                ][0]
                self.assertEqual(raw["availableTabs"], [])
                self.assertEqual(
                    raw["participant"]["participantType"],
                    "Atstovaujamasis politinės kampanijos dalyvis",
                )
                self.assertIn("atstovaujamasis_pkdId-", raw["campaignUrl"])

        # The contact rows are the participant's own, not a constant: Jareckas
        # published a phone number where the other four withheld theirs.
        with self.subTest(candidate="jareckas"):
            self.assertEqual(
                self.jareckas["normalized"]["politines-kampanijos-dalyvio-duomenys"][0][
                    "kontaktai"
                ],
                {"telefonas-pasiteirauti": "68575567", "el-pastas": "neskelbtina"},
            )
        for name in ("dauksys", "cesiulis", "juska", "mitrofanovas"):
            with self.subTest(candidate=name):
                self.assertEqual(
                    getattr(self, name)["normalized"]["politines-kampanijos-dalyvio-duomenys"][0][
                        "kontaktai"
                    ]["telefonas-pasiteirauti"],
                    "neskelbtina",
                )

    def test_self_financed_participant_carries_the_full_campaign(self) -> None:
        campaign = self.mockevicius["normalized"][
            "politines-kampanijos-dalyvio-duomenys"
        ][0]
        self.assertEqual(campaign["statusas"], "Savarankiškas")
        self.assertEqual(campaign["registravimo-data"], "2018-11-30")
        self.assertEqual(campaign["sprendimo-numeris"], "PK1-2018STR-S160")
        self.assertEqual(campaign["izdininkas"]["vardas-pavarde"], "RAMUTĖ MOCKEVIČIENĖ")
        self.assertEqual(campaign["auditorius"]["vardas-pavarde"], "ARTŪRAS VITKAUSKAS")
        self.assertEqual(campaign["auditorius"]["imones-kodas"], "120612714")
        self.assertEqual(len(campaign["finansavimo-ataskaitos"]), 1)
        self.assertEqual(
            campaign["finansavimo-ataskaitos"][0]["approvedDate"], "2019-04-03"
        )
        self.assertEqual(len(campaign["sutartys"]), 2)
        self.assertEqual(
            campaign["sutartys"][0]["counterparty"],
            'Uždaroji akcinė bendrovė "BALTICUM TV"',
        )
        self.assertEqual(campaign["sutartys"][1]["agreementNumber"], "F4-9")

        donations = campaign["aukos-pagal-sekcija"]["gautos-ir-priimtos-aukos"]
        self.assertEqual(list(donations.keys()), ["title", "records", "totals"])
        self.assertEqual(len(donations["records"]), 7)
        self.assertEqual(
            donations["records"][0],
            {
                "rowNumber": "1.",
                "donor": "SKIRMANTAS MOCKEVIČIUS",
                "municipality": None,
                "date": "2018-12-29",
                "incomeSourceCode": "KL",
                "amount": 1000.0,
                "notes": "Piniginės lėšos, Priimtas",
            },
        )
        # He financed the campaign entirely himself, so the rows sum to both
        # the grand total and the candidate's-own-funds total.
        self.assertEqual(donations["totals"]["is-viso"], 3436.35)
        self.assertEqual(donations["totals"]["kandidato-nuosavos-lesos"], 3436.35)
        self.assertEqual(donations["totals"]["fiziniu-asmenu"], 0.0)
        self.assertEqual(
            round(sum(record["amount"] for record in donations["records"]), 2),
            donations["totals"]["is-viso"],
        )

    # ------------------------------------------------------------------
    # kita
    # ------------------------------------------------------------------

    def test_kita_tab_carries_the_published_attachments(self) -> None:
        # Daukšys is the only fixture whose "Kita" tab has anything on it: the
        # signed pledge not to bribe voters, with its download link.
        with self.subTest(candidate="dauksys"):
            self.assertEqual(
                self.dauksys["normalized"]["kita"],
                {
                    "tekstai": ["Pasižadėjimas laikytis draudimo papirkti rinkėjus.pdf"],
                    "nuorodos": [
                        "https://www.vrk.lt/statiniai/puslapiai/rinkimai/864/rnk1144/"
                        "kandidatai/kpdFileDownload/17736/"
                        "G_DAUKSYS_PASIZADEJIMAS_NEPAPIRKTI.pdf"
                    ],
                },
            )

        for name in self.EVERYONE:
            if name == "dauksys":
                continue
            with self.subTest(candidate=name):
                self.assertEqual(
                    getattr(self, name)["normalized"]["kita"], {"tekstai": [], "nuorodos": []}
                )


if __name__ == "__main__":
    unittest.main()
