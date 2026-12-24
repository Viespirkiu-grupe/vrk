"""Find person entries that may be the same human under a different key.

The person index keys identity by name + birth key, so it splits a person
two ways: one whose name changed or is spelled two ways (marriage, or a
Polish or Russian name beside its Lithuanian form), and one whose pages do
not all publish the same birth date. This review finds the plausible splits
without merging anything, in seven passes.

**Same birth key, different name.** Within each birth key, persons sharing a
first name but differing in surname are paired and scored, and persons whose
names are the same tokens in a different order are paired regardless of
first name (the 1997 municipal archive stores a few names surname-first).

**A fragment key against its full-date twin** (issue #141). 222 persons are
keyed by name alone (`NAME|?`) or by birth *year* alone (`NAME|~YYYY`),
because the 1996-1999 Seimas archive family publishes no birth date; 147 of
them have exactly one same-named person with a full birth date (and an
agreeing year, where the fragment has one). Those are the same human, split
by the key, with 154 candidacies on the wrong side — VYTAUTAS LANDSBERGIS|?
beside |1932-10-18, EDUARDAS ŠABLINSKAS|~1957 holding two runs while
|1957-10-19 holds seventeen. The old passes could not form a single one of
those pairs: they bucket on the exact birth string and skip a falsy one, so
the dateless persons were invisible and a `~YYYY` bucket can by construction
never hold a full-date person. Running the script printed `1,370 pairs, 0
strong, 1 given-name, 0 undecided` — which reads as a fully reviewed corpus.

**Same birth date, different given name** (issue #141). The first two passes
pair only inside an exact first-name-token match, so 64 pairs sharing a
birth date and a surname were never scored — VIKTOR beside VIKTORAS
USPASKICH, GŽEGOŽ beside GRZEGORZ SAKSON, EDUARD beside EDVARD TRUSEVIČ.
21 of the 64 appear in the *same election*, which settles them the other
way: nobody stands twice on one ballot, so those are namesakes with the same
birthday (siblings, mostly) and the pass marks them so.

**Names that differ only in diacritics.** `score_pair` compared tokens
byte-wise, so JOLANTA BARTKUNIENĖ and JOLANTA BARTKŪNIENĖ on one birth date
scored `weak`. A name identical after NFD folding is the same name.

**Same birth date, one name spelled two ways.** A name respelled in both
parts shares no token with itself: VALDEMAR TOMAŠEVSKI and WALDEMAR
TOMASZEWSKI, 1965-03-03, never met in a bucket, and one respelled in the
surname alone scored `weak`. The names are compared after `respell` has
folded Polish and Russian spellings into Lithuanian ones, and a pair is
formed within two letters over the whole name.

**Same birth date and given name, one surname in two endings.** The maiden
rule above knew only -YTĖ/-AITĖ/-UTĖ to -IENĖ. The same stem under any two
women's endings is one surname, the modern -Ė and the Russian -A and -AJA
included: JANINA BUCEVIČIŪTĖ and BUCEVIČĖ, VYTAUTĖ SENKOVA and SENKOVIENĖ,
BEATA MALIUŠICKAJA and MALIUŠICKA-STANKEVIČ.

**Same name, two close birth dates.** One digit apart, two neighbouring
digits swapped, or one day apart: JULIUS SABATAUSKAS was born on 1 March 1958
by his 1996 biography and on 1 April by every page after it. One day apart
is how VRK's pages up to 2015 print 1 April of 1981-1984: summer time began
that midnight, so the day has no 00:00 in Lithuania and they say 31 March.
Two digits apart is mostly chance: of the 68 such pairs of one name 23 stood
on one ballot, a third, which is the share among any two candidates born the
same day.

  strong       the two are one person on the evidence in the index alone:
               a *surname* token links them — the shared token closes one of
               the names or carries a female-surname suffix (the
               double-barrelled married name keeps the maiden name:
               RUTKAUSKAITĖ vs RUTKAUSKAITĖ-NORKŪNIENĖ), or the maiden stem
               matches the married form (-YTĖ/-AITĖ/-UTĖ/-ŪTĖ/-IŪTĖ → -IENĖ
               with a shared stem) — or the names are one token multiset in
               two orders, or identical after diacritic folding, or a
               fragment key whose name has exactly one full-date bearer
  given-name   only a shared *middle* token links them (MARIJA, ALGIRDAS) —
               the token sits mid-name in both and has no surname morphology,
               so it is somebody's second given name, not a kept surname;
               review these with actual evidence, they are the scorer's
               known weak spot
  married-form one birth date, one given name, one surname stem under two
               women's endings
  respelled    one birth date, and one name once spelling is folded away, or
               within two letters of it
  near-date    one name, two birth dates that differ by one slip
  weak         only the first name and birth key match, or one of the last
               two with no fact to back it
  same-ballot  the pair stands in one election, so it is two people whatever
               the names and dates say: nobody is on a ballot twice. The
               discriminator that separates VIKTOR/VIKTORAS USPASKICH from
               the 21 same-birthday namesakes

Beside each pair stands what the two halves say of themselves: birthplace,
education, spouse, children, workplace, municipality, party, elections and
wins. `agrees` names the facts they have in common. A name a letter or two
off, or a date one digit off, is not evidence enough on its own, so such a
pair is listed only when a fact other than the party agrees. The measure is
the 288 pairs with one birth date and one given name that share a ballot,
and so are two people for certain: the party agrees on 48 of them, two facts
on 6, three on none.

That makes `agrees` worth reading on the weak pairs too. They come out most
agreements first, and the run counts those with three or more: mostly women
whose surname changed whole at marriage, which no rule about names can see.

A pair whose one surname is literally the other plus hyphenated or appended
tokens is additionally marked `extension` — those needed no judgement in the
issue #96 review, only confirmation.

Decisions do not belong here: an accepted merge or a rejected pair is an
entry in scraper/person_overrides.json (checked in, applied by
scripts/build_person_index.py). This script joins that file back in, so a
reviewed pair prints as decided and only the undecided remainder demands
attention. A merged pair disappears from the person index and therefore from this
report; a `distinct` pair stays but is marked.

Run from the repo root after building the index:

    python scripts/build_person_index.py
    python scripts/find_identity_merge_candidates.py

Writes dashboard/merge-review.csv (gitignored — it is derived output; the
record of decisions is the override file) and prints the counts, then every
undecided pair above `weak` with its evidence. The run takes a few seconds.
"""

from __future__ import annotations

import csv
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from datetime import date
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from scraper.shared.parties import ancestors, entry as party_entry  # noqa: E402

from field_coverage import concept_value  # noqa: E402
from person_index_files import index_exists, load_index  # noqa: E402

DATA_ROOT = Path("data")
INDEX_PATH = Path("dashboard")
REGISTRY_PATH = Path("scraper/elections.json")
CONCEPT_MAP_PATH = Path("docs/concept-map.json")
OUTPUT_PATH = Path("dashboard/merge-review.csv")
OVERRIDES_PATH = Path("scraper/person_overrides.json")

MAIDEN_SUFFIXES = ("YTĖ", "AITĖ", "UTĖ", "ŪTĖ", "IŪTĖ")
#: Suffixes that mark a token as a surname wherever it sits in the name —
#: the married -IENĖ plus the maiden forms. A shared mid-name token without
#: one of these (MARIJA, ALGIRDAS, LILIA) is a second given name, and pairs
#: linked only by one are the review's known false-positive shape.
SURNAME_SUFFIXES = MAIDEN_SUFFIXES + ("IENĖ",)
#: Every ending one woman's surname takes, folded and longest first: married,
#: maiden, the modern -Ė and the Russian -AJA and -A.
FEMALE_ENDINGS = ("IENE", "IUTE", "AITE", "YTE", "UTE", "AJA", "E", "A")

#: Polish letters beside the Lithuanian ones for the same sounds, after
#: `fold`. SZCZ before SZ and CZ, which it holds.
RESPELLINGS = (("SZCZ", "SC"), ("SZ", "S"), ("CZ", "C"), ("RZ", "Z"), ("W", "V"), ("X", "KS"), ("Y", "I"))
#: -SKI, -SKIJ, -SKIS, -SKAS, and a woman's -SKA and -SKAJA: one ending.
SKI_ENDING = re.compile(r"SK(?:IJ|IS|AS|AJA|A|I)$")
#: What Lithuanian adds to a foreign name: VIKTOR-AS, STANKEVIČ-IUS.
LITHUANIAN_ENDING = re.compile(r"(?<=...)(?:IUS|AS|IS|US)$")
#: How many letters two spellings of one name may differ by once respelled.
MAX_RESPELLED_EDITS = 2

#: What a record says of a person that the index does not carry, by the
#: concept in docs/concept-map.json that finds it.
RECORD_FACTS = {
    "birthplace": "gimimo-vieta",
    "education": "issilavinimas",
    "spouse": "sutuoktinio-vardas-pavarde",
    "children": "vaiku-vardai-pavardes",
}
FACTS = (*RECORD_FACTS, "workplace", "municipality", "party")
#: A word this many workplaces share names no employer.
RARE_WORKPLACE_WORD = 40
#: Weak pairs with this many facts in common are counted apart.
MANY_FACTS = 3
#: How many undecided pairs are printed; the CSV has them all.
PRINT_LIMIT = 150


#: A person keyed by name alone, or by birth year alone: the 1996-1999 Seimas
#: archive family publishes no birth date, so `build_person_index` falls back
#: to `NAME|?` and `NAME|~YYYY`. The person index renders the first as a falsy
#: `b` and the second as `~YYYY`.
YEAR_ONLY = re.compile(r"^~(\d{4})$")
FULL_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def fold(text: str) -> str:
    """Upper-case and strip diacritics, for comparing names as names.

    `score_pair` compared tokens byte-wise, so JOLANTA BARTKUNIENĖ and
    JOLANTA BARTKŪNIENĖ on one birth date scored `weak` — a missing macron on
    one page is not a different surname.
    """
    return "".join(
        c for c in unicodedata.normalize("NFD", text.upper()) if not unicodedata.combining(c)
    )


def birth_year(birth: str | None) -> str | None:
    """The year a birth key pins, however coarsely, or None for name-only."""
    if not birth:
        return None
    match = YEAR_ONLY.match(str(birth))
    return match.group(1) if match else str(birth)[:4]


def is_fragment(person: dict) -> bool:
    """Is this person keyed by something less than a birth date?"""
    return not FULL_DATE.match(str(person.get("b") or ""))


def elections_of(person: dict) -> set[str]:
    return {entry["id"] for entry in person.get("e", [])}


def split_name(name: str) -> tuple[str, str]:
    parts = name.split()
    if len(parts) < 2:
        return name, ""
    return parts[0], " ".join(parts[1:])


def maiden_stem(surname: str) -> str | None:
    for suffix in MAIDEN_SUFFIXES:
        if surname.endswith(suffix):
            return surname[: -len(suffix)]
    return None


def tokens_of(surname: str) -> list[str]:
    return [t for t in re.split(r"[-\s]+", surname) if t]


def score_pair(surname_a: str, surname_b: str) -> str:
    if fold(surname_a) == fold(surname_b):
        # The same surname with a diacritic missing on one page.
        return "strong"
    tokens_a, tokens_b = tokens_of(surname_a), tokens_of(surname_b)
    shared = set(tokens_a) & set(tokens_b)
    finals = {tokens_a[-1] if tokens_a else "", tokens_b[-1] if tokens_b else ""}
    if any(t in finals or t.endswith(SURNAME_SUFFIXES) for t in shared):
        return "strong"
    for maiden, married in ((surname_a, surname_b), (surname_b, surname_a)):
        stem = maiden_stem(maiden.split("-")[0])
        if stem and any(
            token.endswith("IENĖ") and token.startswith(stem)
            for token in tokens_of(married)
        ):
            return "strong"
    if shared:
        return "given-name"
    return "weak"


def is_extension(name_a: str, name_b: str) -> bool:
    """One full name is the other plus extra tokens, order preserved.

    Catches the no-judgement shapes of the issue #96 review: the hyphenated
    married addition (MORKŪNAITĖ → MORKŪNAITĖ-MIKULĖNIENĖ), the prefixed
    maiden name (MOGENIENĖ → VYSKUPAITYTĖ-MOGENIENĖ), the space-appended
    surname (VITKAUSKAITĖ → VITKAUSKAITĖ BERNARD) and the middle name
    present on one side only (ANTANAS PETUŠKA → ANTANAS JUOZAS PETUŠKA).
    """
    tokens_a = [t for t in re.split(r"[-\s]+", name_a.upper()) if t]
    tokens_b = [t for t in re.split(r"[-\s]+", name_b.upper()) if t]
    if len(tokens_a) == len(tokens_b):
        return False
    short, long = sorted((tokens_a, tokens_b), key=len)
    it = iter(long)
    return all(token in it for token in short)


def score_given_names(first_a: str, first_b: str, a: dict, b: dict) -> str:
    """Two persons with one birth date and one surname, by their given names.

    The discriminator is the ballot, not the spelling: nobody stands twice in
    one election, so a pair that shares one is two people whatever else
    agrees — which is what separates VIKTOR/VIKTORAS USPASKICH from the 21
    same-birthday namesakes among the 64 pairs this pass forms.
    """
    if elections_of(a) & elections_of(b):
        return "same-ballot"
    folded_a, folded_b = fold(first_a), fold(first_b)
    if folded_a == folded_b:
        return "strong"
    # A Lithuanian inflection of a foreign name — one is the other's stem:
    # VIKTOR/VIKTORAS, VLADIMIR/VLADIMIRAS, JAN/JANAS.
    if folded_a.startswith(folded_b) or folded_b.startswith(folded_a):
        return "strong"
    # A transliteration of one name — one letter apart: EDUARD/EDVARD,
    # WALDEMAR/VALDEMAR, ČESLOVAS/ČESLAVAS, LAIMONAS/LAIMONDAS. Two letters
    # apart is worth a look but not a claim (GŽEGOŽ/GRZEGORZ). The threshold
    # is a distance, not a prefix: a prefix rule misses every substitution in
    # the first four characters, which is where a transliteration differs.
    distance = edit_distance(folded_a, folded_b)
    longest = max(len(folded_a), len(folded_b))
    if distance <= 1:
        return "strong"
    if distance <= 2 and longest and distance / longest <= 0.34:
        return "given-name"
    return "weak"


def edit_distance(a: str, b: str, limit: int = 3) -> int:
    """Levenshtein distance, giving up at `limit` (returns limit then).

    Only the small distances matter here — a name three edits from another is
    a different name — so the row-by-row computation stops early.
    """
    if abs(len(a) - len(b)) > limit:
        return limit
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb))
            )
        if min(current) >= limit:
            return limit
        previous = current
    return min(previous[-1], limit)


#: Youngest anyone may stand for the Seimas or a council. A pair whose
#: full-date half was under this at an election its other half stood in is
#: two people, whatever the names agree on.
CANDIDACY_MIN_AGE_YEARS = 18


def too_young(birth: str, elections: set[str], held_on: dict[str, str]) -> str | None:
    """The election at which `birth` makes a candidate a minor, or None."""
    try:
        born = date.fromisoformat(birth)
    except ValueError:
        return None
    for election in sorted(elections):
        held = held_on.get(election)
        if not held:
            continue
        try:
            polling_day = date.fromisoformat(held)
        except ValueError:
            continue
        if (polling_day - born).days / 365.25 < CANDIDACY_MIN_AGE_YEARS:
            return election
    return None


def fragment_pairs(people: list[dict], pair_row, held_on: dict[str, str]) -> list[dict]:
    """Every fragment key beside the full-date persons who share its name.

    A fragment is `NAME|?` or `NAME|~YYYY` — the 1996-1999 Seimas archive
    family publishes no birth date. `strong` when the name has exactly one
    full-date bearer whose year agrees (or the fragment pins no year) and the
    two never stood in the same election; `same-ballot` when they did;
    `given-name` when the name has several bearers, which is a real
    ambiguity and needs a human.

    `impossible` is the third hard discriminator, beside the ballot: a
    full-date half who was under 18 at an election the fragment stood in is
    somebody else. It caught exactly one of the 147 pairs, and it was the
    same one whose two birthplaces contradicted — VYTAUTAS ASTRAUSKAS, born
    1982-09-11 on his 2019 municipal card and 14 years old at the 1996 Seimas
    election his namesake contested.
    """
    by_name: dict[str, list[dict]] = defaultdict(list)
    for person in people:
        if not is_fragment(person):
            by_name[fold(person["n"])].append(person)
    rows = []
    for fragment in people:
        if not is_fragment(fragment):
            continue
        year = birth_year(fragment.get("b"))
        bearers = [
            candidate
            for candidate in by_name.get(fold(fragment["n"]), [])
            if year is None or birth_year(candidate["b"]) == year
        ]
        for bearer in bearers:
            minor_at = too_young(
                str(bearer["b"]), elections_of(fragment) | elections_of(bearer), held_on
            )
            if elections_of(fragment) & elections_of(bearer):
                score = "same-ballot"
            elif minor_at:
                score = "impossible"
            elif len(bearers) == 1:
                score = "strong"
            else:
                score = "given-name"
            row = pair_row(fragment, bearer, score)
            row["note"] = f"under {CANDIDACY_MIN_AGE_YEARS} at {minor_at}" if minor_at else ""
            rows.append(row)
    return rows


def respell(name: str) -> str:
    """The name with Polish and Russian spellings folded into Lithuanian.

    WALDEMAR TOMASZEWSKI and VALDEMAR TOMAŠEVSKI both give VALDEMAR
    TOMASEVSK, ALINA KOWALEWSKA and KOVALEVSKAJA both ALINA KOVALEVSK. Only
    for comparing two names on one birth date: it throws away too much to
    say anything about two people born on different days.
    """
    folded = fold(name).replace("Ł", "L")
    for foreign, lithuanian in RESPELLINGS:
        folded = folded.replace(foreign, lithuanian)
    words = (re.sub(r"(.)\1", r"\1", word) for word in tokens_of(folded))
    return " ".join(LITHUANIAN_ENDING.sub("", SKI_ENDING.sub("SK", word)) for word in words)


def surname_stems(name: str) -> set[str]:
    """The stem of each surname that carries a woman's ending."""
    stems = set()
    for word in tokens_of(split_name(fold(name))[1]):
        ending = next((e for e in FEMALE_ENDINGS if word.endswith(e)), None)
        if ending and len(word) - len(ending) >= 3:
            stems.add(word[: -len(ending)])
    return stems


def date_slip(a: str, b: str) -> str | None:
    """How two birth dates come to be one, or None if they are two."""
    differing = [i for i in range(len(a)) if a[i] != b[i]]
    if len(differing) == 1:
        return "one digit"
    if len(differing) == 2:
        i, j = differing
        if j == i + 1 and (a[i], a[j]) == (b[j], b[i]):
            return "two digits swapped"
    try:
        days = abs((date.fromisoformat(a) - date.fromisoformat(b)).days)
    except ValueError:
        return None
    return "a day apart" if days == 1 else None


#: A pass yields two persons, whether name and date settle it without another
#: fact, and what to say of the pair.
Pairs = Iterator[tuple[dict, dict, bool, str]]


def same_birth_date(people: list[dict]) -> Iterator[tuple[dict, dict]]:
    by_birth: dict[str, list[dict]] = defaultdict(list)
    for person in people:
        if not is_fragment(person):
            by_birth[person["b"]].append(person)
    for group in by_birth.values():
        yield from combinations(group, 2)


def married_form_pairs(people: list[dict]) -> Pairs:
    """One birth date, one given name, one surname stem in two endings."""
    for a, b in same_birth_date(people):
        if fold(split_name(a["n"])[0]) == fold(split_name(b["n"])[0]) and surname_stems(a["n"]) & surname_stems(b["n"]):
            yield a, b, True, ""


def respelled_pairs(people: list[dict]) -> Pairs:
    """One birth date, and one name in two spellings."""
    respelled = {person["k"]: respell(person["n"]) for person in people}
    for a, b in same_birth_date(people):
        edits = edit_distance(respelled[a["k"]], respelled[b["k"]], MAX_RESPELLED_EDITS + 1)
        if edits <= MAX_RESPELLED_EDITS:
            yield a, b, edits == 0, ""


def near_date_pairs(people: list[dict]) -> Pairs:
    """One name, and two birth dates that differ by one slip."""
    by_name: dict[str, list[dict]] = defaultdict(list)
    for person in people:
        if not is_fragment(person):
            by_name[fold(person["n"])].append(person)
    for group in by_name.values():
        for a, b in combinations(sorted(group, key=lambda person: person["b"]), 2):
            slip = date_slip(a["b"], b["b"])
            if slip:
                yield a, b, False, slip


#: In order: a pair two passes form keeps the first label.
LATER_PASSES = (
    ("married-form", married_form_pairs),
    ("respelled", respelled_pairs),
    ("near-date", near_date_pairs),
)


def later_pairs(
    people: list[dict],
    pair_row: Callable[[dict, dict, str], dict],
    held_on: dict[str, str],
    agrees: Callable[[dict, dict], list[str]],
) -> list[dict]:
    """The pairs of the three passes above, each scored once.

    The two hard facts come first, as everywhere: one ballot, or a minor at
    an election the other half stood in, is two people. After them a pair
    that is only close needs a fact in common to be worth a look, and the
    party is not one: it agrees too often between two people (see above).
    """
    rows = {}
    for label, pairs in LATER_PASSES:
        for a, b, sure, note in pairs(people):
            keys = frozenset((a["k"], b["k"]))
            if keys in rows:
                continue
            elections = elections_of(a) | elections_of(b)
            minor_at = too_young(a["b"], elections, held_on) or too_young(b["b"], elections, held_on)
            if elections_of(a) & elections_of(b):
                score = "same-ballot"
            elif minor_at:
                score, note = "impossible", f"under {CANDIDACY_MIN_AGE_YEARS} at {minor_at}"
            elif sure or set(agrees(a, b)) - {"party"}:
                score = label
            else:
                score = "weak"
            rows[keys] = {**pair_row(a, b, score), "note": note}
    return list(rows.values())


def words_of(text: str) -> list[str]:
    """The words of a published answer, respelled and without punctuation."""
    return respell(" ".join(re.findall(r"\w+", text))).split()


#: What says nothing about which place or school is meant, and what stands
#: beside or instead of the name of a spouse or a child. By the first four
#: letters, taken after `words_of` as the answers' are: a hand-written MOKY
#: never met a mokykla, whose Y is respelled, so any two schools finished in
#: one year were one education.
PLACE_WORDS, FAMILY_WORDS = (
    frozenset(word[:4] for word in words_of(words))
    for words in (
        "Lietuva Respublika LTSR TSRS apskritis rajonas savivaldybė seniūnija miestas mstl. kaimas"
        " universitetas institutas akademija kolegija gimnazija technikumas mokykla m-kla"
        " aukštoji vidurinė vid. profesinė valstybinis fakultetas ir",
        "vaikas sūnus sūnūs sūnų dukra duktė žmona vyras nėra neturiu turiu dvi",
    )
)


def stems_of(text: str, letters: int) -> set[str]:
    """What tells one place or school from another, in any case ending:
    Vilnius, Vilniaus and Vilniuje are VILN."""
    return {word[:4] for word in words_of(text) if len(word) >= letters} - PLACE_WORDS


class Evidence:
    """What two people say of themselves, side by side.

    Workplace, municipality, party and outcome come from the index; the rest
    from the records in data/. Without data/ those facts are blank and the
    review runs on the index alone.
    """

    def __init__(self, index: dict, concepts: dict, data_root: Path = DATA_ROOT):
        self.municipalities = index["municipalities"]
        self.paths = {fact: concepts[concept]["paths"] for fact, concept in RECORD_FACTS.items()}
        self.data_root = data_root
        self.workplace_words = Counter(
            word
            for person in index["people"]
            for candidacy in person["e"]
            for word in self.long_words(candidacy.get("wp"))
        )
        self.known: dict[str, tuple[dict[str, list[str]], dict[str, set]]] = {}

    @staticmethod
    def long_words(text: str | None) -> set[str]:
        return set(re.findall(r"\w{4,}", fold(text or "")))

    def facts(self, person: dict) -> dict[str, list[str]]:
        """Each fact's distinct values, oldest candidacy first."""
        return self._read(person)[0]

    def agrees(self, a: dict, b: dict) -> list[str]:
        """The facts on which the two halves say the same."""
        marks_a, marks_b = self._read(a)[1], self._read(b)[1]
        agreed = []
        for fact in FACTS:
            shared = marks_a[fact] & marks_b[fact]
            if fact == "children":
                # The family's surname is not a child's name, and one common
                # name among several children is a coincidence.
                own = {word for person in (a, b) for word in respell(person["n"]).split()}
                children_a, children_b = marks_a[fact] - own, marks_b[fact] - own
                shared = children_a & children_b
                if len(shared) < min(2, len(children_a), len(children_b)):
                    shared = set()
            if shared:
                agreed.append(fact)
        return agreed

    def _read(self, person: dict) -> tuple[dict[str, list[str]], dict[str, set]]:
        if person["k"] not in self.known:
            values: dict[str, dict[str, None]] = {fact: {} for fact in FACTS}
            marks: dict[str, set] = {fact: set() for fact in FACTS}
            for candidacy in person["e"]:
                for fact, value, mark in self._candidacy(candidacy):
                    values[fact][value] = None
                    marks[fact] |= mark
            self.known[person["k"]] = ({fact: list(seen) for fact, seen in values.items()}, marks)
        return self.known[person["k"]]

    def _candidacy(self, candidacy: dict) -> Iterator[tuple[str, str, set]]:
        """(fact, what the page prints, what of it is compared)."""
        election = candidacy["id"]
        path = self.data_root / election / f"{candidacy['c']}-{election}.json"
        record = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        for fact, paths in self.paths.items():
            value = concept_value(record, paths[election]) if record and election in paths else None
            if not value:
                continue
            if fact == "education":
                yield from self._schools(value)
            elif fact == "birthplace":
                yield fact, str(value), stems_of(str(value), 4)
            else:
                names = [word for word in words_of(str(value)) if word[:4] not in FAMILY_WORDS]
                if fact == "spouse":
                    # The surname that follows is often the candidate's own.
                    names = names[:1]
                yield fact, str(value), {name for name in names if len(name) > 2}
        if candidacy.get("wp"):
            rare = {w for w in self.long_words(candidacy["wp"]) if self.workplace_words[w] <= RARE_WORKPLACE_WORD}
            yield "workplace", candidacy["wp"], rare
        if "sv" in candidacy:
            yield "municipality", self.municipalities[candidacy["sv"]], {candidacy["sv"]}
        if "p" in candidacy:
            entry = party_entry(candidacy["p"])
            same = set() if entry["type"] == "issikelimas" else {candidacy["p"], *ancestors(candidacy["p"])}
            yield "party", entry.get("shortName") or entry["name"], same

    @staticmethod
    def _schools(value: object) -> Iterator[tuple[str, str, set]]:
        if isinstance(value, dict):
            value = value.get("irasai") or value.get("aprasas")
        if isinstance(value, str):
            yield "education", value, set()
            return
        for school in value or []:
            # 2004-ep spells the key its own way (docs/concept-map.json).
            name = school.get("mokymo-istaigos-pavadinimas") or school.get("mokyklos-istaigos-pavadinimas")
            year = school.get("baigimo-metai")
            if name:
                yield "education", f"{name} {year or ''}".strip(), {(year, stem) for stem in stems_of(name, 2) if year}
            elif school.get("issilavinimas"):
                yield "education", school["issilavinimas"], set()


def candidacies_line(person: dict) -> str:
    years = sorted(entry["id"][:4] for entry in person["e"])
    span = years[0] if years[0] == years[-1] else f"{years[0]}-{years[-1]}"
    won = sum(1 for entry in person["e"] if entry.get("w"))
    return f"{len(years)} {'candidacy' if len(years) == 1 else 'candidacies'} {span}, {won} won"


def on_one_ballot(row: dict) -> bool:
    return bool(set(row["elections_a"].split(";")) & set(row["elections_b"].split(";")))


def load_decisions(path: Path = OVERRIDES_PATH) -> dict[frozenset[str], str]:
    if not path.exists():
        return {}
    overrides = json.loads(path.read_text(encoding="utf-8"))
    return {
        frozenset(d["keys"]): d["decision"]
        for d in overrides.get("decisions", [])
    }


def main() -> int:
    if not index_exists(INDEX_PATH):
        print(f"No person index in {INDEX_PATH}/ — build it first.", file=sys.stderr)
        return 1
    index = load_index(INDEX_PATH)
    decisions = load_decisions(OVERRIDES_PATH)
    concepts = json.loads(CONCEPT_MAP_PATH.read_text(encoding="utf-8"))["concepts"]
    evidence = Evidence(index, concepts)

    by_birth: dict[str, list[dict]] = defaultdict(list)
    for person in index["people"]:
        if person.get("b"):
            by_birth[person["b"]].append(person)

    def pair_row(a: dict, b: dict, score: str) -> dict:
        keys = frozenset((a["k"], b["k"]))
        return {
            "score": score,
            "extension": "extension" if is_extension(a["n"], b["n"]) else "",
            "decision": decisions.get(keys, ""),
            "note": "",
            "birth": a.get("b") or "",
            "birth_b": b.get("b") or "",
            "name_a": a["n"],
            "name_b": b["n"],
            "key_a": a["k"],
            "key_b": b["k"],
            "elections_a": ";".join(e["id"] for e in a["e"]),
            "elections_b": ";".join(e["id"] for e in b["e"]),
            "won_a": ";".join(e["id"] for e in a["e"] if e.get("w")),
            "won_b": ";".join(e["id"] for e in b["e"] if e.get("w")),
            "agrees": ";".join(evidence.agrees(a, b)),
            **{
                f"{fact}_{side}": " / ".join(evidence.facts(person)[fact])
                for fact in FACTS
                for side, person in (("a", a), ("b", b))
            },
        }

    pairs = []
    for birth, persons in by_birth.items():
        if len(persons) < 2:
            continue
        by_first: dict[str, list[dict]] = defaultdict(list)
        for person in persons:
            first, surname = split_name(person["n"].upper())
            by_first[first].append({"person": person, "surname": surname})
        seen: set[frozenset[str]] = set()
        for first, group in by_first.items():
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    a, b = group[i], group[j]
                    if a["surname"] == b["surname"]:
                        continue
                    seen.add(frozenset((a["person"]["k"], b["person"]["k"])))
                    pairs.append(
                        pair_row(
                            a["person"],
                            b["person"],
                            score_pair(a["surname"], b["surname"]),
                        )
                    )
        # Same tokens in a different order — the surname-first archive names.
        # These share no leading first name, so the loop above never sees
        # them.
        by_tokens: dict[frozenset[str], list[dict]] = defaultdict(list)
        for person in persons:
            by_tokens[frozenset(person["n"].upper().split())].append(person)
        for group in by_tokens.values():
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    a, b = group[i], group[j]
                    if frozenset((a["k"], b["k"])) in seen:
                        continue
                    pairs.append(pair_row(a, b, "strong"))

        # Same birth date, same surname, different given name (issue #141).
        # The two loops above pair only inside an exact first-name match, so
        # VIKTOR beside VIKTORAS USPASKICH was never formed.
        for i in range(len(persons)):
            for j in range(i + 1, len(persons)):
                a, b = persons[i], persons[j]
                if frozenset((a["k"], b["k"])) in seen:
                    continue
                first_a, surname_a = split_name(a["n"].upper())
                first_b, surname_b = split_name(b["n"].upper())
                if fold(surname_a) != fold(surname_b) or first_a == first_b:
                    continue
                seen.add(frozenset((a["k"], b["k"])))
                pairs.append(pair_row(a, b, score_given_names(first_a, first_b, a, b)))

    # A fragment key against the one full-date bearer of its name (#141).
    held_on = {
        entry["id"]: entry["date"]
        for entry in json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))["elections"]
    }
    pairs.extend(fragment_pairs(index["people"], pair_row, held_on))

    # The surname and word-order passes look at the names alone.
    for p in pairs:
        if p["score"] in ("strong", "given-name") and on_one_ballot(p):
            p["score"] = "same-ballot"

    # The later passes look again at what the ones above left weak, and leave
    # every other score alone.
    by_keys = {frozenset((p["key_a"], p["key_b"])): p for p in pairs}
    for p in later_pairs(index["people"], pair_row, held_on, evidence.agrees):
        keys = frozenset((p["key_a"], p["key_b"]))
        if keys not in by_keys or by_keys[keys]["score"] == "weak":
            by_keys[keys] = p
    pairs = list(by_keys.values())

    rank = {
        name: i
        for i, name in enumerate(
            ("strong", "given-name", "married-form", "respelled", "near-date", "same-ballot", "impossible", "weak")
        )
    }

    def facts_agreeing(p: dict) -> int:
        return len(p["agrees"].split(";")) if p["agrees"] else 0

    pairs.sort(
        key=lambda p: (rank[p["score"]], -facts_agreeing(p) if p["score"] == "weak" else 0, p["birth"], p["name_a"])
    )
    with OUTPUT_PATH.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(pairs[0]) if pairs else ["score"])
        writer.writeheader()
        writer.writerows(pairs)

    strong = [p for p in pairs if p["score"] == "strong"]
    given = [p for p in pairs if p["score"] == "given-name"]
    same_ballot = [p for p in pairs if p["score"] == "same-ballot"]
    impossible = [p for p in pairs if p["score"] == "impossible"]
    weak = [p for p in pairs if p["score"] == "weak"]
    likely = [
        p
        for p in weak
        if facts_agreeing(p) >= MANY_FACTS
        and not p["decision"]
        and not on_one_ballot(p)
    ]
    undecided = [p for p in strong + given if not p["decision"]]
    later = {label: [p for p in pairs if p["score"] == label] for label, _ in LATER_PASSES}

    # What the passes could *not* look at. Printed because "0 undecided" read
    # as "the corpus is reviewed" while 147 pairs the passes cannot form sat
    # in the person index (issue #141), and the same silence would come back the
    # moment a new key shape appears.
    fragments = [p for p in index["people"] if is_fragment(p)]
    paired_keys = {k for p in pairs for k in (p["key_a"], p["key_b"])}
    unpaired = [p for p in fragments if p["k"] not in paired_keys]

    print(f"pairs formed: {len(pairs)}")
    print(f"  strong (one person on the index's own evidence): {len(strong)}")
    print(f"  given-name only (review with evidence):          {len(given)}")
    print(f"  married-form (one surname stem, two endings):    {len(later['married-form'])}")
    print(f"  respelled (one name in two spellings):           {len(later['respelled'])}")
    print(f"  near-date (one name, dates a slip apart):        {len(later['near-date'])}")
    print(f"  same-ballot (two people; nobody stands twice):   {len(same_ballot)}")
    print(f"  impossible (a minor at an election it stood in): {len(impossible)}")
    for p in impossible:
        print(f"      {p['name_a']} <-> {p['name_b']}: {p['note']}")
    print(f"  weak:                                            {len(weak)}")
    print(
        f"      of which {len(likely)} undecided agree on {MANY_FACTS} facts or more, mostly women under two"
        " surnames; the CSV has them first among the weak"
    )
    print(f"decided in {OVERRIDES_PATH}: {sum(1 for p in pairs if p['decision'])}")
    print(f"undecided strong/given-name: {len(undecided)}")
    for label, rows in later.items():
        rows = [p for p in rows if not p["decision"]]
        print(f"undecided {label}: {len(rows)}")
        undecided += rows
    people_by_key = {person["k"]: person for person in index["people"]}
    for p in undecided[:PRINT_LIMIT]:
        births = " / ".join(dict.fromkeys(b or "?" for b in (p["birth"], p["birth_b"])))
        print(f"  [{p['score']}] {births:11} {p['name_a']}  <->  {p['name_b']}")
        print(f"      agrees: {p['agrees'].replace(';', ', ') or 'nothing'}")
        for key in (p["key_a"], p["key_b"]):
            person = people_by_key[key]
            # The latest word on each fact; the CSV has all of them.
            said = [f"{fact}: {values[-1][:80]}" for fact, values in evidence.facts(person).items() if values]
            print(f"      {person['pid']}  {candidacies_line(person)}; {'; '.join(said)}")
    if len(undecided) > PRINT_LIMIT:
        print(f"  ... and {len(undecided) - PRINT_LIMIT} more, in {OUTPUT_PATH}")
    print(
        f"fragment keys (NAME|? or NAME|~YYYY): {len(fragments)},"
        f" of which {len(unpaired)} have no same-named full-date person for this"
        " review to pair them with — nothing here says whether those are"
        " whole people or halves of one."
    )
    print(f"wrote {OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
