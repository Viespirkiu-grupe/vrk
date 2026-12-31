"""Build the cross-election person index the dashboard reads.

One person appears in many elections under no shared VRK identifier — the
per-election rkndId is a registration id, not a person id — so identity is
resolved by normalized name + birth date. What the run prints is the current
measurement and this paragraph does not repeat it: it used to state the
figures from a 33,119-record corpus ("birth date present on 33,118 records…
there were two" without one) against a corpus three times the size, and
contradicted itself twenty lines later (issue #141).

Today, over 113,073 records: 64 carry no birth date and group by name alone,
170 carry a birth *year* only and group by name + `~year`, and the pair
collides for zero same-election record pairs — which is the property the key
rests on, and the one the review below uses as a discriminator in the other
direction. VRK issued Marija Puč two candidate ids in the 2015 Trakai repeat
election and published the council one as an unfilled "Rengiama" page, so
that record has a name and no birth date and splits off from her real entry.
Merging it on name alone is exactly what the birth-date key exists to
prevent, so it is left split and recorded in the override file as `distinct`
— see docs/DATASET.md.

A short key is not a second person, though, and 147 of them were being read
as one: a person whose 1996-1999 archive pages publish no birth date and
whose later pages do had a `NAME|?` or `NAME|~YYYY` entry beside their real
one, with 154 candidacies on the wrong side of it (issue #141). 145 of those
are merged now, on the evidence that the name has exactly one full-date
bearer, the year agrees where the fragment states one, the birthplace or
education entries corroborate on 120 of them, and no pair stands in one
election; two are recorded `distinct`, one because both halves stand in the
2015 Trakai repeat and one because the full-date half would have been 14 at
the 1996 election its namesake contested. Twelve more merges came from the
same review's other new pass — one birth date, one surname and two spellings
of one given name (VIKTOR/VIKTORAS USPASKICH, EDUARD/EDVARD TRUSEVIČ) — and
21 pairs of that shape are recorded `distinct` because both halves stand in
one election, which nobody does twice.
`scripts/find_identity_merge_candidates.py` is the review that finds all of
them, and until #141 it could not form a single such pair.

The 1996-1998 Seimas archive family (`1996-spalio-20-seimo`,
`1997-kovo-23-seimo-pakartotiniai`, `1997-gruodzio-21-seimo-pakartotiniai`;
`scraper/shared/seimo_archive_1990s.py`) publishes no birth date on any
candidate page, so its records cannot use the full name+birth-date key — a
real, structural gap in this identity key, not a handful of flagged
exceptions. Most of them do carry a birth *year* recovered from the
biography's opening sentence (`anketa.gimimo-metai`), and those group by
name + `~year` — measured over the corpus: 170 of the 234 records without a
birth date. The rest group by name alone. A same-named same-aged person
appearing only within this family still cannot be told apart from a namesake
by this index. The 1997 municipal archive family
(`1997-kovo-23-savivaldybiu-tarybu`,
`1997-birzelio-29-svenciniu-tarybos-pakartotiniai`;
`scraper/shared/savivaldybiu_archive_1997.py`) does publish birth date, under
the corpus's usual `anketa.gimimo-data`, so it needs no special case here.

Identity (issue #96) is carried two ways on top of that join:

- Every person gets a **pid** — `"p"` + blake2s of the natural
  `name|birth` key, 12 hex digits — emitted into the index and used by the
  dashboard as the deep-link hash. For a merged person the pid derives from
  the natural key of the fragment holding the chronologically earliest
  candidacy, so the id survives both a rebuild and a new election (elections
  are only added at the recent end; the corpus's historical sweep is done).
  The builder fails on a pid collision rather than shipping two persons
  under one id.
- `scraper/person_overrides.json` is the checked-in, hand-reviewed record of
  identity decisions the key cannot make on its own — a person who changed
  surname between elections is two natural keys forever, and the corpus
  proves many such pairs are one human (shared birthplace, school, a marital
  status that flips exactly across the split). Each entry lists the natural
  keys of a reviewed pair and a decision: `"merge"` folds the fragments into
  one person (the non-canonical keys land in the entry's `"ak"` so old
  deep links keep resolving); `"distinct"` records that the pair was
  reviewed and is genuinely two people, so
  `scripts/find_identity_merge_candidates.py` stops resurfacing it. A merge
  key that matches nothing (a rescrape changed the name, say) fails the
  build — the override file must never rot silently.

Election names and chronology come from the one registry,
`scraper/elections.json` -- id, first-round date, kind, official Lithuanian
name, short label, and for a by-election, repeat or re-vote the `parent`
general election whose term it fills (issue #122) -- and are copied whole
into the index so the dashboard carries no election list of its own: the
`parent` field is what lets its election filter fold the 2017-2019
seat-fills under `2016 Seimas`. An election directory with no registry entry
is reported by the run and falls back to its raw id in the UI.

Run from the repo root:

    python scripts/build_person_index.py

Reads data/<election-id>/*.json, in several processes (`--jobs`), and
scraper/elections.json, writes the index to dashboard/ as people-version.json,
the files it names and people/<xx>.json (scripts/person_index_files.py has the
split, issue #186) with their `.br` / `.gz` copies, and prints the audit
counts so a run is its own sanity check.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from scraper.shared.apygardos import counties_of as constituency_counties  # noqa: E402
from scraper.shared.apygardos import entry_of as constituency_entry  # noqa: E402
from scraper.shared.apygardos import group_order as constituency_group_order  # noqa: E402
from scraper.shared.apygardos import load_counties as constituency_registry  # noqa: E402
from scraper.shared.apygardos import groups_of as constituency_groups  # noqa: E402
from scraper.shared.corpus_pool import (  # noqa: E402
    add_jobs_option,
    jobs_for,
    pool_map,
    record_chunks,
)
from scraper.shared.deklaracijos import (  # noqa: E402
    INCOME_EMPLOYMENT,
    LITAS_PER_EURO,
    SCOPE_FAMILY,
    SCOPE_OWN,
    deklaruotos_pajamos,
    prints_family_item_2002,
)
from scraper.shared.education import LEVELS as EDUCATION_LEVELS  # noqa: E402
from scraper.shared.education import issilavinimas  # noqa: E402
from scraper.shared.kampanija import campaign_entry, donation_total_eur  # noqa: E402
from scraper.shared.kandidatura import ROLE_COUNCIL, ROLE_MAYOR, kandidatura  # noqa: E402
from scraper.shared.municipalities import counties as municipality_counties  # noqa: E402
from scraper.shared.municipalities import county_by_name  # noqa: E402
from scraper.shared.parties import display_name as party_display_name  # noqa: E402
from scraper.shared.parties import entry as party_entry  # noqa: E402
from scraper.shared.parties import partija  # noqa: E402
from scraper.shared.parties import match as match_party  # noqa: E402
from scraper.shared.provenance import utc_now_iso  # noqa: E402
from scraper.shared.saraso_vietos import FIRST_YEAR as FIRST_LIST_ORDER_YEAR  # noqa: E402
from scraper.shared.saraso_vietos import LEFT_OUT, REVIEWED_LEFT_OUT, is_replacement, list_seat, mark_lists  # noqa: E402
from scraper.shared.source_errors import SOURCE_ERRORS  # noqa: E402
from scraper.shared.tautybe import tautybe  # noqa: E402

import field_coverage  # noqa: E402
from build_web_portraits import PORTRAITS_DIR, apply_portrait_flags  # noqa: E402
from person_index_files import INDEX_DIR, LIST_NAME, person_order, person_pid, write_index  # noqa: E402

MUNICIPAL_2002 = "2002-gruodzio-22-savivaldybiu-tarybu"

DATA_ROOT = Path("data")
OUTPUT_PATH = INDEX_DIR / LIST_NAME

REGISTRY_PATH = Path("scraper/elections.json")
OVERRIDES_PATH = Path("scraper/person_overrides.json")
CONCEPT_MAP_PATH = Path("docs/concept-map.json")

#: The employment concepts folded into each candidacy's search string ("wp"),
#: resolved through docs/concept-map.json rather than a path list of this
#: file's own -- the eras split them (einamos-pareigos is the 2020-on
#: question, pagrindine-darboviete everything before), and the map, not this
#: builder, is where that split is recorded. First concept that answers wins.
WORKPLACE_CONCEPTS = ("einamos-pareigos", "pagrindine-darboviete")

#: Lithuanian display labels for scraper/shared/education.py's 13-tier
#: ordinal, in rank order. The slugs are ASCII-folded, so de-slugging them in
#: the page would drop the diacritics ("Aukstasis"); the labels ride in
#: the index instead, and build_index() fails if a tier lacks one.
EDUCATION_LEVEL_LABELS = {
    "pradinis": "Pradinis",
    "pagrindinis": "Pagrindinis",
    "nebaigtas-vidurinis": "Nebaigtas vidurinis",
    "vidurinis": "Vidurinis",
    "profesinis-vidurinis": "Profesinis vidurinis",
    "aukstesnysis": "Aukštesnysis",
    "nebaigtas-aukstasis": "Nebaigtas aukštasis",
    "aukstasis-nedetalizuotas": "Aukštasis (nedetalizuota)",
    "aukstasis-neuniversitetinis": "Aukštasis neuniversitetinis",
    "aukstasis-universitetinis": "Aukštasis universitetinis",
    "aukstasis-bakalauras": "Aukštasis (bakalauras)",
    "aukstasis-magistras": "Aukštasis (magistras)",
    "doktorantura": "Doktorantūra",
}


def load_registry(path: Path = REGISTRY_PATH) -> list[dict]:
    """Read scraper/elections.json, chronologically ordered.

    The file is stored sorted by date, but the order is re-derived here so a
    mis-sorted hand edit cannot quietly change the dashboard's chronology.
    The sort is stable and keyed on the date alone, so elections held on the
    same day -- 2015-06-07 ran a Seimas by-election and two repeat municipal
    votes -- keep the order the file lists them in, there being no other.
    """
    entries = json.loads(path.read_text(encoding="utf-8"))["elections"]
    # A `parent` that names nothing would leave its by-election a top-level
    # row in the dashboard and outside its general's selection -- the very
    # gap issue #122 closes -- so the registry fails to load rather than rot.
    ids = {e["id"] for e in entries}
    for entry in entries:
        parent = entry.get("parent")
        if parent is not None and parent not in ids:
            raise ValueError(f"{path}: {entry['id']} names an unregistered parent {parent!r}")
    return sorted(entries, key=lambda e: e["date"])


def normalize_name(name: str | None) -> str | None:
    if not name:
        return None
    return " ".join(unicodedata.normalize("NFC", name).upper().split())


def birth_date_of(record: dict) -> str | None:
    normalized = record.get("normalized") or {}
    # anketa carries it in the 2016-2019 page eras, biografija from 2020 on.
    for section in ("anketa", "biografija"):
        data = normalized.get(section)
        if isinstance(data, dict) and data.get("gimimo-data"):
            return str(data["gimimo-data"])
    # The 1997 municipal archive family also lands in `anketa.gimimo-data`,
    # so it needs no case of its own. The 1996-1998 Seimas archive family
    # (scraper/shared/seimo_archive_1990s.py) publishes no birth date at all —
    # its records fall through to the birth-year key; see docs/DATASET.md.
    return None


def birth_key_of(record: dict) -> str | None:
    """The birth half of the identity key: ISO date, `~year`, or None.

    The 1996-1998 Seimas archive family publishes no birth date but usually a
    birth year (`anketa.gimimo-metai`, recovered from the biography's opening
    sentence and never promoted to a date). `~1936` keys those records so two
    same-named archive candidates born in different years stay apart — with a
    date they would have. The `~` keeps a year from ever colliding with an
    ISO date and says in the index's `b` that the year is all we have.
    """
    date = birth_date_of(record)
    if date:
        return date
    normalized = record.get("normalized") or {}
    for section in ("anketa", "biografija"):
        data = normalized.get(section)
        if isinstance(data, dict) and data.get("gimimo-metai"):
            return f"~{data['gimimo-metai']}"
    return None


# Elected status resolves through scraper/shared/kandidatura.py, the one
# resolver over the corpus's five kandidatavimas shapes. Its `isrinktas` is
# tri-state -- True, False, or None where no results exist (2000-kovo-19's
# five unpublished municipalities; the 1997 municipal pair was the larger
# gap until issue #92 joined its elected pages) -- and the index carries
# all three: `"w": true`, `"w": false`, or no key. The index used to emit
# `"w"` only when won, which made "lost" and "no results data" the same
# absence, and the dashboard read 7,192 unknown outcomes as losses
# (issue #87).


# The asset/income fields carried into the index so the dashboard can chart
# and rank without fetching 47k records. The first three are the keys every
# election from 2007 on normalizes under. The fourth is the 1996-1997 form's
# combined turtas + piniginės lėšos: that era does not split them, so it
# leaves the first two null and would otherwise contribute no turtas at all.
#
# ORDER MATTERS: the index's "m" array follows this order, and the
# dashboard's MONEY_SERIES and Biggest movers picker index into it.
MONEY_FIELDS = (
    "privalomas-registruoti-turtas",
    "pinigines-lesos",
    "gautos-pajamos",
    "turtas-ir-pinigines-lesos-metu-pabaigoje",
)

#: Which of those the `deklaruotos-pajamos` concept resolves rather than the
#: record answering directly. The 1990s form prints rows 1 and 20 of its income
#: section and row 20 is not always trustworthy -- it fails by rendering 0
#: against a non-zero row 1, so the parser refuses it and `gautos-pajamos` is
#: null on 4,463 of `1997-kovo-23-savivaldybiu-tarybu`'s 6,276 records, and on
#: 165 more across `2000-kovo-19`, `1996-spalio-20-seimo`, `2000-seimo` and the
#: 1997 Švenčionys repeat — 4,628 records in all. Row 1 is published on every
#: one of them, and until issue #98 nothing downstream substituted it, so those
#: candidacies charted as declaring no income at all.
#: The concept returns it with `saltinis` saying what it is; a candidacy
#: resolved that way is flagged `"ds"` so the dashboard can say the figure is
#: employment income and not a total.
INCOME_FIELD_INDEX = MONEY_FIELDS.index("gautos-pajamos")

# The pre-2016 pages declare in litas (`turto-ir-pajamu-deklaracijos.valiuta`
# is "Lt"); everything from 2016 on is in euro. The index converts at the
# irrevocable changeover rate (`LITAS_PER_EURO`, from
# scraper/shared/deklaracijos.py) so that one person's series is comparable
# across the switch, and flags the candidacy so the dashboard can say the
# figure was converted.


def declared_in_litas(record: dict) -> bool:
    declarations = (record.get("normalized") or {}).get("turto-ir-pajamu-deklaracijos")
    return isinstance(declarations, dict) and declarations.get("valiuta") == "Lt"


#: The one money-string rule, shared verbatim with the page's `parseMoney`
#: (dashboard/index.html) and held together by the fixture list in
#: tests/test_dashboard_money_rendering.py. After stripping the euro sign and
#: whitespace (NBSP included), the string must be a plain number with at most
#: one decimal separator, comma or dot. A multi-separator string
#: ("1.234.567,89") is refused rather than guessed at: the two sides used to
#: disagree on exactly those — Python raised and stored None while
#: parseFloat's prefix parse read 1.234 — and no money field in the corpus is
#: a string today, so refusal costs nothing and removes the divergence.
_MONEY_TEXT = re.compile(r"-?\d+(?:[.,]\d+)?")


def parse_money_text(text: str) -> float | None:
    cleaned = re.sub(r"[€\s]", "", text)
    if not _MONEY_TEXT.fullmatch(cleaned):
        return None
    return float(cleaned.replace(",", "."))


def money_of(record: dict) -> list[float | None]:
    declarations = (record.get("normalized") or {}).get("turto-ir-pajamu-deklaracijos")
    divisor = LITAS_PER_EURO if declared_in_litas(record) else 1.0
    income = deklaruotos_pajamos(declarations)
    values: list[float | None] = []
    for index, field in enumerate(MONEY_FIELDS):
        if index == INCOME_FIELD_INDEX:
            raw = income["suma"]
        else:
            raw = declarations.get(field) if isinstance(declarations, dict) else None
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            values.append(round(float(raw) / divisor, 2))
        elif isinstance(raw, str):
            parsed = parse_money_text(raw)
            values.append(round(parsed / divisor, 2) if parsed is not None else None)
        else:
            values.append(None)
    return values


def income_is_employment_only(record: dict) -> bool:
    """Whether the charted income is row 1 rather than a declared total."""
    declarations = (record.get("normalized") or {}).get("turto-ir-pajamu-deklaracijos")
    return deklaruotos_pajamos(declarations)["saltinis"] == INCOME_EMPLOYMENT


def contradicted_money(election_id: str, candidate_id: str | None, employment_income: bool) -> list[int]:
    """The indexes into MONEY_FIELDS whose figure another figure of the same
    form contradicts (scraper/shared/source_errors.py). The amount stays as
    printed; this is what lets the page mark it instead of ranking it."""
    error = SOURCE_ERRORS.get((election_id, candidate_id))
    if error is None:
        return []
    figures = list(MONEY_FIELDS)
    if employment_income:
        figures[INCOME_FIELD_INDEX] = "gautos-pajamos-darbo-santykiu"
    return [i for i, field in enumerate(figures) if field in error.fields]


def person_key(name: str | None, birth: str | None) -> str:
    return f"{name or '?'}|{birth or '?'}"


def load_overrides(path: Path = OVERRIDES_PATH) -> dict:
    """Read the hand-reviewed identity decisions, tolerating absence.

    Absence is a valid state (a fresh fork, a synthetic test corpus); a
    present-but-malformed file is not, so no try/except — a JSON error
    should stop the build.
    """
    if not path.exists():
        return {"decisions": []}
    return json.loads(path.read_text(encoding="utf-8"))


def load_concept_map(path: Path = CONCEPT_MAP_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def apply_merges(
    grouped: dict[str, list[dict]], overrides: dict, order: dict[str, int]
) -> tuple[dict[str, list[str]], list[str]]:
    """Fold override-merged fragments together, in place.

    Returns (former keys by canonical key, override keys that matched no
    person). The canonical key is the one whose fragment holds the
    chronologically earliest candidacy, so the merged person's pid does not
    move when a new (necessarily recent) election is scraped. Keys already
    merged away resolve through their canonical key, so a three-way merge
    written as two pair entries still lands in one person.
    """
    canonical_of: dict[str, str] = {}
    former: dict[str, list[str]] = defaultdict(list)
    unmatched: list[str] = []
    for decision in overrides.get("decisions", []):
        keys = [canonical_of.get(k, k) for k in decision["keys"]]
        # Key presence is checked for *every* decision, before the merge
        # guard (issue #141). It used to sit after it, so a `distinct` whose
        # key had gone stale -- a name corrected upstream, a birth date
        # recovered -- failed nothing, although the override file says a key
        # matching no person fails the build. A stale `distinct` is worse
        # than a stale `merge`: it silently stops being a decision at all,
        # and the pair goes back to being an unreviewed finding.
        unmatched.extend(k for k in keys if k not in grouped)
        if decision.get("decision") != "merge":
            continue
        present = sorted({k for k in keys if k in grouped})
        if len(present) < 2:
            continue

        def earliest(key: str) -> int:
            return min(order.get(r["election"], len(order)) for r in grouped[key])

        canonical = min(present, key=lambda k: (earliest(k), k))
        for key in present:
            if key == canonical:
                continue
            grouped[canonical].extend(grouped.pop(key))
            former[canonical].append(key)
            former[canonical].extend(former.pop(key, []))
            canonical_of[key] = canonical
            for alias, target in canonical_of.items():
                if target == key:
                    canonical_of[alias] = canonical
    return former, unmatched


def list_places(record: dict, candidacy: dict, election_id: str, party: str | None) -> dict | None:
    """The person's places on their list, and whose list it was (issue #231).

    None for whoever stood on no list, and before the elections with a final
    order. The list is a coalition where the nominator is its member.
    """
    if election_id < FIRST_LIST_ORDER_YEAR or candidacy["numeris-sarase"] is None:
        return None
    return {
        "party": candidacy["numeris-sarase"],
        "final": candidacy["porinkiminis-numeris"],
        "of": (match_party(candidacy["sarasas"]) if candidacy["sarasas"] else None) or party,
        "seat": list_seat(record),
        "elected": candidacy["isrinktas"] is True,
        "replacement": is_replacement(record),
        "change": None,
    }


def list_fields(places: dict | None, party: str | None) -> dict:
    """A candidacy's keys about the list, of those that have a value."""
    if places is None:
        return {}
    fields = {
        "lp": places["party"],
        "pp": places["final"],
        "lk": places["of"] if places["of"] != party else None,
        "ls": places["change"],
    }
    return {key: value for key, value in fields.items() if value is not None}


def _role_code(offices: list[str]) -> str | None:
    """The index's "r": the offices of a council-and-mayor ballot as a code
    string ("m", "tm"), None for the council-only default."""
    code = "".join("m" if office == ROLE_MAYOR else "t" for office in offices if office in (ROLE_COUNCIL, ROLE_MAYOR))
    return None if code in ("", "t") else code


def scan_records(task: tuple[str, str | None, dict[str, Any], list[Path]]) -> dict[str, Any]:
    """What the index takes from some records of one election.

    `questions` is the election's column of the concept map, name -> path.
    This may run in a worker process, so the result is plain data and nothing
    here looks past the records it was given: `build_index` puts the results
    together in corpus order.
    """
    election_id, kind, questions, paths = task
    workplace_paths = [questions[name] for name in WORKPLACE_CONCEPTS if name in questions]
    fragments: list[tuple[str, dict]] = []
    filled: Counter[str] = Counter()
    campaigns: dict[str, dict] = {}
    nationality_labels: dict[str, str] = {}
    unresolved_nationalities: set[str] = set()
    unresolved_municipalities: set[str] = set()
    newest_parse = ""

    for path in paths:
        record = json.loads(path.read_text(encoding="utf-8"))
        # The corpus's own vintage: the newest record `provenance.parsedAt`
        # (issue #89). ISO-8601 UTC strings compare as timestamps.
        provenance = record.get("provenance")
        if isinstance(provenance, dict):
            parsed_at = provenance.get("parsedAt")
            if isinstance(parsed_at, str) and parsed_at > newest_parse:
                newest_parse = parsed_at
        name = normalize_name(record.get("candidateName"))
        birth = birth_key_of(record)
        # The candidacy itself — office, municipality, elected — resolves
        # through scraper/shared/kandidatura.py, the one resolver over the
        # corpus's five kandidatavimas shapes (issue #93).
        candidacy = kandidatura(record, kind)
        if candidacy["savivaldybe"] and candidacy["savivaldybe-id"] is None:
            # A wording scraper/municipalities.json does not claim
            # (issue #137): it still gets a facet row of its own, so
            # nothing is hidden, and the run reports it so the
            # registry gets the alias rather than the facet a twin.
            unresolved_municipalities.add(candidacy["savivaldybe-raw"])
        workplace = None
        for workplace_path in workplace_paths:
            value = field_coverage.concept_value(record, workplace_path)
            if isinstance(value, str) and value.strip():
                workplace = value.strip()
                break
        for concept_name, concept_path in questions.items():
            if field_coverage.resolve_any(record, concept_path)[1]:
                filled[concept_name] += 1
        # The candidacy's campaign (issue #162): the participant key and
        # its declared donations, shared by every candidacy of a party's
        # list -- so the index carries the campaign once, with its
        # candidacy count, and each candidacy points at it.
        campaign_key, _, _, campaign = campaign_entry(record)
        if campaign_key is not None:
            _add_campaign(campaigns, campaign_key, 1, donation_total_eur(campaign))
        nationality = (
            tautybe(field_coverage.concept_value(record, questions["tautybe"]))
            if "tautybe" in questions
            else None
        )
        nationality_id = None
        if nationality is not None:
            # A spelling no group claims keeps a facet row of its own,
            # keyed by the folded spelling, and fails the build below --
            # like a municipality wording scraper/municipalities.json
            # does not know.
            nationality_id = nationality["id"] or f"?{nationality['label']}"
            nationality_labels[nationality_id] = nationality["label"]
            if nationality["id"] is None:
                unresolved_nationalities.add(nationality["label"])
        scope = (
            field_coverage.concept_value(record, questions["deklaracijos-apimtis"])
            if "deklaracijos-apimtis" in questions
            else None
        )
        # A corpus parsed before the two forms of 2002 were told apart, as
        # every release up to corpus-2026-10-24 is, calls them all the
        # resident's own.
        if election_id == MUNICIPAL_2002 and prints_family_item_2002((record.get("rawData") or {}).get("deklaracija")):
            scope = SCOPE_FAMILY
        party = partija(record, election_id)["partija-id"]
        fragment = {
            "election": election_id,
            "candidateId": record.get("candidateId"),
            "displayName": record.get("candidateName"),
            "birthKey": birth,
            "elected": candidacy["isrinktas"],
            "money": money_of(record),
            "litas": declared_in_litas(record),
            "employmentIncome": income_is_employment_only(record),
            "ownDeclaration": scope == SCOPE_OWN,
            # The canonical nominator (issue #82): the registry id the
            # record's raw nominator string joins to, None on the
            # presidential elections that publish none. The raw string
            # stays in the record file; the id is what groups one
            # party's candidacies across its dash glyphs and renames.
            "party": party,
            "list": list_places(record, candidacy, election_id, party),
            "municipality": candidacy["savivaldybe"],
            # The kind decides the office for every other election, so
            # the offices are only carried where the ballot had two:
            # "m" a mayoral run alone, "tm" council and mayor, with the
            # per-office outcomes beside them (issue #140).
            "roles": _role_code(candidacy["vaidmenys"]) if kind == "savivaldybiu" else None,
            "electedCouncil": candidacy["isrinktas-tarybos-nariu"],
            "electedMayor": candidacy["isrinktas-meru"],
            "workplace": workplace,
            "educationRank": issilavinimas(record, election_id)["rangas"],
            # The electoral result (issue #133): the preference votes
            # on the list, the last-round votes of a single-winner
            # race, and the constituency's one name across the label
            # eras (scraper/shared/apygardos.py), interned like the
            # municipality.
            "preferenceVotes": candidacy["pirmumo-balsai"],
            "constituencyVotes": candidacy["apygardos-balsai"],
            # The facet entry, not the bare name (issue #219): a name reused
            # for a different place is one entry per era, by the map this
            # election ran on -- "Dainavos (iki 2016)" / "(nuo 2020)".
            "constituency": constituency_entry(candidacy["apygarda"], election_id),
            "campaign": campaign_key,
            "nationality": nationality_id,
        }
        fragments.append((person_key(name, birth), fragment))
    return {
        "election": election_id,
        "fragments": fragments,
        "filled": filled,
        "campaigns": campaigns,
        "nationalityLabels": nationality_labels,
        "unresolvedNationalities": unresolved_nationalities,
        "unresolvedMunicipalities": unresolved_municipalities,
        "newestParse": newest_parse,
    }


def _add_campaign(campaigns: dict[str, dict], key: str, candidacies: int, donations: float | None) -> None:
    """Count more candidacies of a campaign. Every record of it states the
    donations again, and the last one to state them is believed."""
    shared = campaigns.setdefault(key, {"donations": None, "candidacies": 0})
    shared["candidacies"] += candidacies
    if donations is not None:
        shared["donations"] = donations


def build_index(
    data_root: Path,
    registry: list[dict] | None = None,
    overrides: dict | None = None,
    concept_map: dict | None = None,
    jobs: int = 1,
) -> dict:
    registry = load_registry() if registry is None else registry
    overrides = load_overrides() if overrides is None else overrides
    concept_map = load_concept_map() if concept_map is None else concept_map
    # An election that lacks one of these did not ask. A map that lacks one has
    # renamed it, and the field would go missing from everybody.
    read_here = {*WORKPLACE_CONCEPTS, "tautybe", "deklaracijos-apimtis"}
    if renamed := read_here - set(concept_map["concepts"]):
        raise ValueError(f"no such concept in the map: {sorted(renamed)}")
    # The concept x election availability matrix the coverage view draws
    # (issue #162): per election, how many records answer each concept its
    # form asks. Counted here because this pass reads every record anyway.
    concept_names = list(concept_map["concepts"])
    concept_filled: Counter[tuple[str, str]] = Counter()
    records_per_election: Counter[str] = Counter()
    campaigns: dict[str, dict] = {}
    nationality_labels: dict[str, str] = {}
    unresolved_nationalities: set[str] = set()
    unresolved_municipalities: set[str] = set()
    kind_of = {e["id"]: e.get("kind") for e in registry}
    people: dict[str, dict] = {}
    grouped: dict[str, list[dict]] = defaultdict(list)
    newest_parse = ""

    seen_elections = {p.name for p in data_root.iterdir() if p.is_dir()}
    tasks = []
    for election_id in sorted(seen_elections):
        questions = {
            name: spec["paths"][election_id]
            for name, spec in concept_map["concepts"].items()
            if election_id in spec["paths"]
        }
        for paths in record_chunks(data_root / election_id):
            tasks.append((election_id, kind_of.get(election_id), questions, paths))

    for scan in pool_map(scan_records, tasks, jobs):
        election_id = scan["election"]
        records_per_election[election_id] += len(scan["fragments"])
        for key, fragment in scan["fragments"]:
            grouped[key].append(fragment)
        for name, count in scan["filled"].items():
            concept_filled[(name, election_id)] += count
        for key, campaign in scan["campaigns"].items():
            _add_campaign(campaigns, key, campaign["candidacies"], campaign["donations"])
        nationality_labels.update(scan["nationalityLabels"])
        unresolved_nationalities |= scan["unresolvedNationalities"]
        unresolved_municipalities |= scan["unresolvedMunicipalities"]
        newest_parse = max(newest_parse, scan["newestParse"])

    candidacies = [fragment for fragments in grouped.values() for fragment in fragments]
    # Who got a list seat because of the voters (issue #231): a question about
    # a whole list, so it waits until every record is in.
    mark_lists(
        ((f["election"], f["municipality"], f["list"]["of"]), f["list"]) for f in candidacies if f["list"]
    )
    left_out = {
        (f["election"], f["candidateId"], f["displayName"])
        for f in candidacies
        if f["list"] and f["list"]["change"] == LEFT_OUT
    }
    total = len(candidacies)
    missing_birth = sum(1 for f in candidacies if f["birthKey"] is None)
    year_only = sum(1 for f in candidacies if f["birthKey"] and f["birthKey"].startswith("~"))
    with_votes = sum(
        1 for f in candidacies if f["preferenceVotes"] is not None or f["constituencyVotes"] is not None
    )
    municipalities = {f["municipality"] for f in candidacies if f["municipality"]}
    constituencies = {f["constituency"] for f in candidacies if f["constituency"]}

    order = {e["id"]: i for i, e in enumerate(registry)}
    former, unmatched_override_keys = apply_merges(grouped, overrides, order)
    pid_of: dict[str, str] = {}
    # Municipality names are interned: the corpus writes ~100k of them, so
    # each candidacy carries an index into the top-level "municipalities"
    # list instead of the string. The names are the registry's official ones
    # (scraper/municipalities.json, issue #137): the 127 published wordings
    # are 62 bodies, and the facet used to list all 127.
    municipality_list = sorted(municipalities)
    municipality_index = {name: i for i, name in enumerate(municipality_list)}
    # Sorted by the plain name, so splitting a name into eras (issue #219)
    # renumbers nothing: its first era takes the name's slot and the later
    # ones are appended, and every other name keeps the "ap" it had.
    eras = constituency_registry().get("eras", {})
    plain_name = {label: name for name, labels in eras.items() for label in labels}
    constituency_list = []
    later_eras = []
    for name in sorted({plain_name.get(entry, entry) for entry in constituencies}):
        present = [label for label in eras.get(name, [name]) if label in constituencies]
        constituency_list.append(present[0])
        later_eras += present[1:]
    constituency_list += later_eras
    constituency_index = {name: i for i, name in enumerate(constituency_list)}
    # Campaigns and nationalities are interned the same way (issue #162). A
    # campaign row carries its donations total and the number of candidacies
    # sharing it, so no consumer can read a party's money as one candidate's;
    # the nationalities are the census's group names, the largest first.
    campaign_list = sorted(campaigns)
    campaign_index = {key: i for i, key in enumerate(campaign_list)}
    nationality_counts: dict[str, int] = defaultdict(int)
    for fragments in grouped.values():
        for fragment in fragments:
            if fragment["nationality"]:
                nationality_counts[fragment["nationality"]] += 1
    nationality_list = sorted(nationality_counts, key=lambda n: (-nationality_counts[n], n))
    nationality_index = {n: i for i, n in enumerate(nationality_list)}

    def best_birth(records: list[dict]) -> str | None:
        # Like the display name, the shown birth follows the latest word:
        # within a merged person the fragments can disagree — the 1996
        # archive's prose-recovered date is a day off VRK's labelled field
        # for Edmund Šot — and the later, labelled publication is the
        # stronger source. A full date beats a bare ~year from any era.
        for wanted in ("date", "year"):
            for r in reversed(records):
                b = r["birthKey"]
                if b and (wanted == "date") != b.startswith("~"):
                    return b
        return None

    for key, records in grouped.items():
        records.sort(key=lambda r: order.get(r["election"], len(order)))
        name = key.rpartition("|")[0]
        pid = person_pid(key)
        if pid in pid_of:
            raise ValueError(
                f"pid collision: {key!r} and {pid_of[pid]!r} both hash to {pid}"
            )
        pid_of[pid] = key
        people[key] = {
            "k": key,
            "pid": pid,
            # The natural keys merged into this person (issue #96) — the
            # dashboard resolves an old deep link through them and folds
            # their names into search, so a maiden-name search still finds
            # the person whose display name is the married one.
            **({"ak": sorted(former[key])} if key in former else {}),
            "n": records[-1]["displayName"] or name,
            "b": best_birth(records),
            # The record file is derivable: data/<id>/<c>-<id>.json.
            # "w" is the tri-state elected flag: true, false, or no key where
            # no results exist — three states the dashboard renders apart.
            # "m" is [privalomas-registruoti-turtas, pinigines-lesos,
            # gautos-pajamos] in euro, nulls where not declared/published;
            # "lt" marks a declaration published in litas and converted, and
            # "ds" an income figure that is the 1990s form's employment row
            # rather than a declared total (the `deklaruotos-pajamos` concept).
            # "me" lists the "m" indexes whose figure is a reviewed typing
            # error of VRK's page, and "vg" marks an asset declaration without
            # the spouse's: from 2008 on the one heading may include them, so
            # an amount before and one after are not a change.
            # "p" is the canonical nominator id, "sv" an index into the
            # top-level municipalities list, "r" the offices on a
            # council-and-mayor ballot -- "m" a mayoral run alone, "tm" both,
            # absent a council run (the kind decides every other office) --
            # with "wt"/"wm", the council seat's and the mayoralty's own
            # outcomes, beside "w" where a dual candidacy makes them differ
            # (issue #140: 448 council winners who lost the mayoralty),
            # "wp" the workplace/position string the search box matches,
            # "ed" the education rank in scraper/shared/education.py's
            # 13-tier ordinal (the top-level educationLevels list), "v" the
            # preference votes, "cv" the last-round votes of a single-winner
            # race and "ap" an index into the top-level constituencies list
            # (issue #133: 29.5 million preference votes reached no consumer),
            # "ck" an index into the top-level campaigns list and "tb" into
            # the nationalities list (issue #162), "lp" and "pp" the places on
            # the party's list and in the final order, "lk" whose list it was
            # where that is not "p", and "ls" what the voters' order did to
            # the person's seat (issue #231, scraper/shared/saraso_vietos.py).
            "e": [
                {
                    "id": r["election"],
                    "c": r["candidateId"],
                    **({"w": r["elected"]} if r["elected"] is not None else {}),
                    **({"m": r["money"]} if any(v is not None for v in r["money"]) else {}),
                    **({"lt": True} if r["litas"] and any(v is not None for v in r["money"]) else {}),
                    **({"ds": True} if r["employmentIncome"] else {}),
                    **(
                        {"me": contradicted}
                        if (contradicted := contradicted_money(r["election"], r["candidateId"], r["employmentIncome"]))
                        else {}
                    ),
                    **({"vg": True} if r["ownDeclaration"] and any(v is not None for v in r["money"]) else {}),
                    **({"p": r["party"]} if r["party"] else {}),
                    **(
                        {"sv": municipality_index[r["municipality"]]}
                        if r["municipality"]
                        else {}
                    ),
                    **({"r": r["roles"]} if r["roles"] else {}),
                    **(
                        {"wt": r["electedCouncil"], "wm": r["electedMayor"]}
                        if r["roles"] == "tm"
                        and isinstance(r["electedCouncil"], bool)
                        and isinstance(r["electedMayor"], bool)
                        else {}
                    ),
                    **({"wp": r["workplace"]} if r["workplace"] else {}),
                    **({"ed": r["educationRank"]} if r["educationRank"] else {}),
                    **({"v": r["preferenceVotes"]} if r["preferenceVotes"] is not None else {}),
                    **({"cv": r["constituencyVotes"]} if r["constituencyVotes"] is not None else {}),
                    **({"ap": constituency_index[r["constituency"]]} if r["constituency"] else {}),
                    **({"ck": campaign_index[r["campaign"]]} if r["campaign"] else {}),
                    **({"tb": nationality_index[r["nationality"]]} if r["nationality"] else {}),
                    **list_fields(r["list"], r["party"]),
                }
                for r in records
            ],
        }

    entries = sorted(people.values(), key=person_order)
    multi = sum(1 for p in entries if len({e["id"] for e in p["e"]}) > 1)
    # Only the elections actually present are carried into the index; the
    # dashboard reads its labels, chronology and term grouping (`parent`)
    # from this list and nothing else. An unregistered directory keeps its
    # raw id as its own label, and is reported so it gets a registry entry
    # rather than shipping as a slug.
    # The registry rows for every party id the index actually uses, so the
    # dashboard can label a candidacy's "p" without carrying scraper/parties.json.
    # "pr" is the entry's `predecessors` (issue #123): the organisations it
    # continues -- the merged parties behind TS-LKD, the committee and the
    # 2011 coalition behind the Vieningas Kaunas party -- which the party
    # facet offers as one lineage row beside the entry's own. The list is
    # the registry's whole; an id a subset build lacks is not offered.
    # A list whose party nominated nobody itself is among them ("lk").
    used_party_ids = sorted({e[key] for p in entries for e in p["e"] for key in ("p", "lk") if key in e})
    parties = {}
    for pid in used_party_ids:
        data = party_entry(pid)
        label = party_display_name(pid)
        parties[pid] = {
            # The display label (issue #189): the shortName, a joint list's
            # member labels ("LLRA-KŠS + Rusų aljansas") or a coalition's
            # quoted brand -- see scraper/shared/parties.display_name.
            "n": label,
            "t": data["type"],
            # The full legal name too where "n" is a short one: the hover
            # text, and what the search box matches ("valstiečių" finds LVŽS).
            **({"f": data["name"]} if label != data["name"] else {}),
            **({"pr": list(data["predecessors"])} if data.get("predecessors") else {}),
            # A coalition's member parties, so a member's facet can also
            # offer the joint lists it ran in -- never merged into it.
            **({"nr": list(data["nariai"])} if data.get("nariai") else {}),
        }

    missing_labels = [t for t in EDUCATION_LEVELS if t not in EDUCATION_LEVEL_LABELS]
    stale_labels = [t for t in EDUCATION_LEVEL_LABELS if t not in EDUCATION_LEVELS]
    if missing_labels or stale_labels:
        raise ValueError(
            f"EDUCATION_LEVEL_LABELS out of step with education.LEVELS: "
            f"missing {missing_labels}, stale {stale_labels}"
        )

    won = sum(1 for p in entries for e in p["e"] if e.get("w") is True)
    lost = sum(1 for p in entries for e in p["e"] if e.get("w") is False)

    return {
        "elections": [e for e in registry if e["id"] in seen_elections],
        "unregisteredElections": sorted(seen_elections - set(order)),
        "unmatchedOverrideKeys": sorted(unmatched_override_keys),
        "unresolvedMunicipalities": sorted(unresolved_municipalities),
        "unreviewedLeftOut": sorted(
            f"{election}: {name}" for election, candidate, name in left_out if (election, candidate) not in REVIEWED_LEFT_OUT
        ),
        "parties": parties,
        "municipalities": municipality_list,
        # Each municipality's county (apskritis), parallel to "municipalities"
        # so "sv" still indexes the names, and the counties in the fixed
        # population order the filter groups by (issue #213). A wording no
        # registry entry claims has no county (null) and is grouped apart.
        "municipalityCounties": [county_by_name().get(name) for name in municipality_list],
        "counties": municipality_counties(),
        # The single-mandate constituencies by name -- one name per district
        # across the four label eras, not one boundary: "ap" indexes here. A
        # name reused for a different place is one entry per era, labelled
        # "Dainavos (iki 2016)" / "Dainavos (nuo 2020)" (issue #219).
        "constituencies": constituency_list,
        # Each constituency's counties, parallel to "constituencies" so "ap"
        # still indexes the names (issue #217): a list, because a district
        # that crossed a county line is filed under each; empty for the
        # district abroad, which the filter groups apart.
        "constituencyCounties": [constituency_counties(name) for name in constituency_list],
        # The filter groups each name is listed in -- a big city's
        # ("Kauno miestas") for the maps whose precincts lie mostly in it,
        # the counties for the rest -- and the groups in display order.
        "constituencyGroups": [constituency_groups(name) for name in constituency_list],
        "constituencyGroupOrder": constituency_group_order(),
        # One row per campaign-finance participant (issue #162): "k" the
        # campaignKey, "d" the declared donations in euro (absent where the
        # campaign publishes none), "n" the candidacies sharing it -- a
        # party's whole list for a party campaign. "ck" indexes here.
        "campaigns": [
            {
                "k": key,
                **({"d": campaigns[key]["donations"]} if campaigns[key]["donations"] is not None else {}),
                "n": campaigns[key]["candidacies"],
            }
            for key in campaign_list
        ],
        # Declared nationality by group (scraper/shared/tautybe.py), the
        # largest first; "tb" indexes here.
        "nationalities": [{"id": n, "label": nationality_labels[n]} for n in nationality_list],
        "unresolvedNationalities": sorted(unresolved_nationalities),
        # What each election's form asks and how much of it is answered
        # (issue #162): per election, the filled count of every concept in
        # docs/concept-map.json's order, null where the form never asks.
        "coverage": {
            "concepts": concept_names,
            "records": dict(records_per_election),
            "filled": {
                election_id: [
                    concept_filled.get((name, election_id), 0)
                    if election_id in concept_map["concepts"][name]["paths"]
                    else None
                    for name in concept_names
                ]
                for election_id in sorted(records_per_election)
            },
        },
        # The 13-tier education ordinal, rank order ("ed" is a 1-based index
        # into it); labels ride here because the slugs are ASCII-folded and
        # would de-slug without their diacritics.
        "educationLevels": [
            {"id": t, "label": EDUCATION_LEVEL_LABELS[t]} for t in EDUCATION_LEVELS
        ],
        "stats": {
            # What this index is a snapshot *of* (issue #89): when it was
            # built, over a corpus whose newest record was parsed when. The
            # page shows these; the parser commit stays in the records.
            "generatedAt": utc_now_iso(),
            "corpusParsedAt": newest_parse or None,
            "records": total,
            "persons": len(entries),
            "personsInMultipleElections": multi,
            "recordsWithoutBirthDate": missing_birth,
            "recordsWithBirthYearOnly": year_only,
            "mergedPersons": len(former),
            "candidaciesWon": won,
            "candidaciesLost": lost,
            "candidaciesWithoutResultsData": total - won - lost,
            "candidaciesWithVotes": with_votes,
            "campaigns": len(campaign_list),
            "candidaciesWithCampaign": sum(c["candidacies"] for c in campaigns.values()),
            "nationalityAnswers": sum(nationality_counts.values()),
        },
        "people": entries,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_jobs_option(parser)
    args = parser.parse_args()

    if not DATA_ROOT.is_dir():
        print(f"No {DATA_ROOT}/ here — run from the repo root.", file=sys.stderr)
        return 1
    index = build_index(DATA_ROOT, jobs=jobs_for(DATA_ROOT, None, args.jobs))

    # The checks come before the write, not after it. With an unregistered
    # election present this printed "wrote dashboard/people.json (28600 KB)"
    # over 114,813 records and *then* exited 1 — so a caller reading the exit
    # code had already shipped the file, and a caller reading stdout had a
    # success line over a rejected build (issue #159).
    problems = index_problems(index)
    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        print(
            f"\nnot written: {INDEX_DIR}/ still holds the previous build",
            file=sys.stderr,
        )
        return 1

    # `ph: 1` on the people whose portraits/<pid>.webp exists, so a page
    # without the portraits requests none (issues #185, #187). After a corpus
    # change, scripts/build_web_portraits.py runs next and re-stamps it.
    apply_portrait_flags(index, PORTRAITS_DIR)

    # Split by what each view of the page reads (issue #186), staged whole and
    # renamed in one go; the version file, which names the rest, lands last.
    written = write_index(index, INDEX_DIR)
    stats = index["stats"]
    print(f"vintage:                  corpus parsed ≤ {stats['corpusParsedAt']}")
    print(f"records:                  {stats['records']}")
    print(f"distinct persons:         {stats['persons']}")
    print(f"in multiple elections:    {stats['personsInMultipleElections']}")
    print(f"records w/o birth date:   {stats['recordsWithoutBirthDate']} (grouped by name alone)")
    print(f"records w/ year only:     {stats['recordsWithBirthYearOnly']} (grouped by name + ~year)")
    print(f"override-merged persons:  {stats['mergedPersons']} ({OVERRIDES_PATH})")
    print(f"nominators used:          {len(index['parties'])} registry entries")
    print(
        f"elected:                  {stats['candidaciesWon']} won, "
        f"{stats['candidaciesLost']} lost, "
        f"{stats['candidaciesWithoutResultsData']} without results data"
    )
    print(f"municipalities:           {len(index['municipalities'])} (scraper/municipalities.json bodies)")
    print(f"constituencies:           {len(index['constituencies'])} district names; {stats['candidaciesWithVotes']} candidacies carry a vote figure")
    print(f"campaigns:                {stats['campaigns']} participants over {stats['candidaciesWithCampaign']} candidacies")
    print(f"nationality:              {stats['nationalityAnswers']} answers in {len(index['nationalities'])} groups")
    portraits = index.get("portraits")
    print(
        f"web portraits:            {portraits['n']} people (version {portraits['v']})"
        if portraits
        else f"web portraits:            none in {PORTRAITS_DIR}/ -- run scripts/build_web_portraits.py"
    )
    generals = sum(1 for e in index["elections"] if "parent" not in e)
    print(
        f"elections:                {len(index['elections'])} of {len(load_registry())} registered "
        f"({generals} general, {len(index['elections']) - generals} grouped under a parent)"
    )
    for part, sizes in written["sizes"].items():
        print(
            f"wrote {part + ':':<19} {sizes['raw'] // 1024} KB, "
            + ", ".join(f"{k} {sizes[k] // 1024} KB" for k in ("br", "gz") if k in sizes)
            + (f" ({len(written['people'])} shards)" if part == "people" else f" (v={written[part]})")
        )
    return 0


def index_problems(index: dict) -> list[str]:
    """Every reason not to ship this index, as lines to print.

    Each is a registry the corpus has moved out from under: an election with
    no entry (it would reach the dashboard as a raw slug), a municipality or
    nationality wording no entry claims (it becomes a facet row of its own),
    somebody passed over for a list seat whom nobody has looked up, and an
    override key matching no person (a merge decision that no longer applies
    to anybody).
    """
    lines: list[str] = []
    unregistered = index["unregisteredElections"]
    if unregistered:
        lines.append(
            f"{len(unregistered)} election(s) have no entry in {REGISTRY_PATH} and would"
            "\nrender as raw ids — add them there:"
        )
        lines += [f"  {eid}" for eid in unregistered]
    unresolved = index["unresolvedMunicipalities"]
    if unresolved:
        lines.append(
            f"\n{len(unresolved)} municipality wording(s) no entry of"
            " scraper/municipalities.json claims —\neach would be a facet row of its own"
            " until the registry gets the alias:"
        )
        lines += [f"  {form}" for form in unresolved]
    nationalities = index.get("unresolvedNationalities") or []
    if nationalities:
        lines.append(
            f"\n{len(nationalities)} nationality spelling(s) no group of"
            " scraper/shared/tautybe.py claims —\neach would be a facet row of its own"
            " until the table there gets the spelling:"
        )
        lines += [f"  {form}" for form in nationalities]
    left_out = index.get("unreviewedLeftOut") or []
    if left_out:
        lines.append(
            f"\n{len(left_out)} person(s) finished above the last seat of their list and did not"
            "\nget one. Find out why, and add them to REVIEWED_LEFT_OUT in"
            "\nscraper/shared/saraso_vietos.py:"
        )
        lines += [f"  {line}" for line in left_out]
    stale = index["unmatchedOverrideKeys"]
    if stale:
        lines.append(
            f"\n{len(stale)} override key(s) in {OVERRIDES_PATH} match no person —"
            "\nthe corpus moved under the override file; fix the keys:"
        )
        lines += [f"  {key}" for key in stale]
    return lines


if __name__ == "__main__":
    raise SystemExit(main())
