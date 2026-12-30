"""Elected status for the 2012-2015 page family, derived from VRK's results trees.

The pre-2016 candidate pages mark no winner anywhere — no ``(V)`` suffix, no
blue anchor, no elected note — so electedness for that family lives only in
the static results trees VRK published next to them
(``statiniai/puslapiai/<year>_<type>_rinkimai/output_lt/``). This module
walks those trees, resolves every winner to the VRK candidate id the
corpus keys on, and writes one ``sitemaps/<election-id>.results.json`` per
election that the parse stage joins on. Four page families:

- **Seimas members list** (2012): ``rinkimu_diena/isrinkti_seimo_nariai_kadencijaik.html``
  rows every elected member with an anketa link (so the id is on the page)
  and the seat type — ``Daugiamandatė`` or a numbered constituency.
- **Seimas constituencies** (2013, both 2015 by-elections; cross-check for
  2012): one page per constituency and round. Round one names the winner
  in prose (``Seimo nariu išrinktas …``) or declares a runoff; round two is
  a separate tree whose constituency ids and ``rezultatai_sm_kand<ID>``
  row ids are *re-issued* — they do not match the candidate pages — so a
  winner is resolved by name within the constituency's own field. A round
  two page that states no verdict is read by the statutory rule: the
  candidate with more votes in the two-candidate runoff.
- **European Parliament** (2014): ``rezultatai/rezultatai.html`` lists the
  eleven elected members with anketa links. (``ep_nariai.html`` next to it
  is the *current* composition, with replacements; it is not used.)
- **Presidential** (2014): the final-results page states
  ``Respublikos Prezidente išrinkta …``; resolved by name within the field
  of seven.
- **Municipal councils and mayors** (2015 general, the three repeat
  elections): the municipality results page gives each list's mandate
  count and links the list's post-preference ranking page, whose rows link
  every candidate's anketa (id on the page) and mark the mayor-elect with
  ``išrinktas(-a) meru(-e)``. The council seats are the list's top-M ranks,
  skipping the mayor-elect, whose seat is the mayoral one. The mayor is
  the verdict of the round-one page or, after a runoff, of the round-two
  page (a separate tree with re-issued ids), resolved by name within the
  municipality's mayoral field. VRK's ``savivaldybiu_tarybu_sudetis``
  composition pages are deliberately *not* the source — they are a
  snapshot taken a year later, with replacements seated — but they are
  fetched and used as a cross-check: every derived winner should appear
  there unless the page's early-termination table explains the absence.
- **Municipal councils, 2007** (the oldest tree, no ``output_lt`` level):
  ``balsu_uz_partijas_skaiciavimas/rinkimu_apygardos.html`` indexes the
  municipality pages (``rapgpl_<ID>``), each of which gives the lists'
  mandate counts and links a "Mandatus gavę kandidatai" page
  (``kand_mand_rapyg<ID>``) that rows every winner with an anketa link —
  the id is on the page and no ranking arithmetic is needed. The list
  mandate total on the results page and the ``Mandatų skaičius`` of the
  composition page (``lt/savivaldybes/rapg_<ID>``, a 2010 snapshot) are
  the cross-checks.

The elections from 2016 on need no elected status from the results pages: the
candidate page says it. Their results files add votes only and say so with
``votesOnly`` (issue #232; the last section of this module).

Every derivation carries its source URL and method, and every builder
reports reconciliation stats; a result set with unresolved winners or a
seat-count mismatch is a finding, not a shippable file.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
import json
from pathlib import Path
import re
import time
from typing import Any, NamedTuple
import unicodedata
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup, Tag

from scraper.shared.files import write_json
from scraper.shared.http import fetch_text

VRK_BASE = "https://www.vrk.lt/"
STATIC_BASE = "https://www.vrk.lt/statiniai/puslapiai/"


def tree_root(tree: str) -> str:
    """The URL under which a results tree's pages live. Every tree from 2008
    on keeps them under ``<tree>/output_lt/``; the 2007 by-election tree has
    no output_lt level, which its module says by passing the name with a
    trailing slash ("2007_seimo_rinkimai/")."""
    if tree.endswith("/"):
        return f"{STATIC_BASE}{tree.rstrip('/')}"
    return f"{STATIC_BASE}{tree}/output_lt"
FETCH_PAUSE_SECONDS = 0.3

ANKETA_ID_PATTERN = re.compile(r"Kandidato(\d+)Anketa\.html")
RESULT_DISTRICT_PATTERN = re.compile(r"apygardos_rezultatai(\d+)\.html$")
SEIMO_DISTRICT_PATTERN = re.compile(r"rezultatai_vienmanate_apygarda(\d+)aktyvumasdesc(\d)turas\.html$")
LIST_RANKING_PATTERN = re.compile(r"apygardos(\d+)_partijos(\d+)_pirmumo_balsai\.html$")
COMPOSITION_PATTERN = re.compile(r"rapg_(\d+)\.html$")
# A self-nominated individual's own results row (2011, the one municipal
# general election in which individuals stood for the council on their own,
# listed on the ballot among the lists).
SELF_NOMINATED_RESULT_PATTERN = re.compile(r"savkand(\d+)_gauti_balsai_apygardoje\d+\.html$")
MAYOR_ELECT_MARKER = "išrinktas(-a) meru(-e)"

# The 2016-2025 results files give votes only (see "Votes only" below); the
# only elected signal of those years is the profile's prose note ("Išrinktas pagal
# sąrašą", "Išrinkta vienmandatėje Zanavykų (Nr.64) apygardoje II ture",
# "Išrinktas Kupiškio rajono (Nr.23) savivaldybėje II ture", "Išrinktas II
# ture"). Measured across the corpus, the notes name the complete winner
# set — 141 of 141 Seimas seats in 2016, 2020 and 2024, 11 of 11 EP seats
# in 2019 and 2024 — so a record without one is a real non-winner, not a
# gap, and `isrinktas` may say `false`. Each prose form determines the
# seat; first match wins.
ELECTED_NOTE_SEAT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bvienmandatėje\b"), "vienmandate"),
    (re.compile(r"\bpagal\b.+\bsąrašą\b"), "daugiamandate"),
    (re.compile(r"\bsavivaldybėje\b"), "meras"),
    (re.compile(r"^Išrinkt(?:as|a) I{1,2} ture$"), "prezidentas"),
)


def candidacy_from_elected_note(
    pastaba: Any,
    election_id: str | None = None,
    candidate_source_url: str | None = None,
) -> dict[str, Any]:
    """A minimal `kandidatavimas` block — `isrinktas` and `isrinktasKaip` —
    derived from `profilis.pastaba` for the elections whose pages carry
    elected status only as that prose (docs/OUTPUT_SCHEMA.md). A note the
    seat table does not recognise still counts the winner, with the seat
    left unknown rather than guessed.

    Given the election and the candidate's page, the block also takes the
    candidate's votes from the election's votes-only results file (issue
    #232). The note alone decides `isrinktas`; the file never does."""
    candidacy: dict[str, Any] = {"isrinktas": False}
    note = normalize_space(str(pastaba or ""))
    if note.startswith("Išrink"):
        seat = next((seat for pattern, seat in ELECTED_NOTE_SEAT_PATTERNS if pattern.search(note)), None)
        candidacy = {"isrinktas": True, "isrinktasKaip": seat}
    if election_id is not None:
        apply_votes(candidacy, votes_for_candidate(election_id, candidate_source_url))
    return candidacy


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_space(value: str) -> str:
    return " ".join(value.split())


def normalize_person_name(value: str) -> str:
    """Name key for matching a results page against the sitemap: NFC,
    upper-cased, whitespace-collapsed, diacritics kept (both sides are VRK's
    own spelling of the same person)."""
    text = unicodedata.normalize("NFC", value or "")
    text = text.replace("\xa0", " ")
    text = re.sub(r"\s*-\s*", "-", text)
    return " ".join(text.upper().split())


def resolve_url(href: str, base: str) -> str:
    if href.startswith("http://") or href.startswith("https://"):
        return href.replace("http://www.vrk.lt/", "https://www.vrk.lt/", 1)
    return urljoin(base, href)


# ---------------------------------------------------------------------------
# Fetch / cache
# ---------------------------------------------------------------------------


#: The results folder of one round since 2016: `rinkimai/<vr>/<round>/<rt_id>/`.
ROUND_FOLDER_PATTERN = re.compile(r"/rinkimai/(\d+)/(\d+)/(\d+)/rezultatai/(.+)$")


def page_path(results_dir: Path, url: str) -> Path:
    """One file per fetched results page, named by its path under output_lt.

    The trees from 2016 on name the same file the same way in every round, so
    there the round's folder leads the name: both rounds share one directory.
    """
    round_folder = ROUND_FOLDER_PATTERN.search(url)
    if round_folder is not None:
        folder = "_".join(round_folder.groups()[:3])
        return results_dir / f"{folder}__{round_folder.group(4).replace('/', '__')}"
    tail = url.split("/output_lt/", 1)[-1] if "/output_lt/" in url else "/".join(url.rsplit("/", 2)[-2:])
    tail = tail.replace("../", "").replace("/", "__")
    return results_dir / tail


#: Beside a cached page tree, `<page>.404` records that VRK answered 404 for
#: the page: the five 2000 municipalities whose results were never
#: published, the round-two folder a tree does not have. Without it a 404
#: was the one answer the cache could not hold, and an offline rebuild asked
#: vrk.lt for it on every run (issue #145).
NOT_FOUND_MARKER_SUFFIX = ".404"


def _not_found(url: str) -> requests.HTTPError:
    response = requests.Response()
    response.status_code = 404
    response.url = url
    return requests.HTTPError(f"404 Client Error (cached): {url}", response=response)


def fetch_page(results_dir: Path, url: str) -> str:
    """Fetch a results page once; later calls read the saved copy -- or the
    saved absence: a page VRK answered 404 for raises the same 404 from its
    marker file without a request."""
    path = page_path(results_dir, url)
    if path.exists():
        return path.read_text(encoding="utf-8")
    marker = path.with_name(path.name + NOT_FOUND_MARKER_SUFFIX)
    if marker.exists():
        raise _not_found(url)
    try:
        html = fetch_text(url)
    except requests.HTTPError as exc:
        response = getattr(exc, "response", None)
        if response is not None and response.status_code == 404:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(url + "\n", encoding="utf-8")
        raise
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    time.sleep(FETCH_PAUSE_SECONDS)
    return html


def fetch_optional_page(results_dir: Path, url: str) -> str | None:
    """A page family the tree may not publish: the saved copy or the page,
    None when VRK answers 404, and anything else propagates.

    The optional families -- a round-two folder, a first-round members list,
    a composition index, a list's preference page -- used to be fetched under
    a catch-all handler that returned an empty result, so a dropped
    connection, a 5xx or a timeout read exactly like "this tree does not
    publish that page": the builder returned normally, wrote a well-formed
    results file with an empty `elected` map, and every candidate parsed
    against it became `isrinktas: false` (issue #134). Only a 404 means
    absent.
    """
    try:
        return fetch_page(results_dir, url)
    except requests.HTTPError as exc:
        response = getattr(exc, "response", None)
        if response is not None and response.status_code == 404:
            return None
        raise


def page_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(["script", "style"]):
        tag.decompose()
    return normalize_space(soup.get_text(" ", strip=True))


def find_links(html: str, base_url: str, pattern: re.Pattern[str]) -> list[tuple[str, str, re.Match[str]]]:
    """(absolute url, anchor text, match) for every anchor whose href matches."""
    soup = BeautifulSoup(html, "lxml")
    seen: set[str] = set()
    links: list[tuple[str, str, re.Match[str]]] = []
    for anchor in soup.find_all("a", href=True):
        href = normalize_space(anchor["href"])
        match = pattern.search(href)
        if match is None:
            continue
        url = resolve_url(href, base_url)
        if url in seen:
            continue
        seen.add(url)
        links.append((url, normalize_space(anchor.get_text(" ", strip=True)), match))
    return links


# ---------------------------------------------------------------------------
# Sitemap lookups
# ---------------------------------------------------------------------------


def load_sitemap_entries(sitemap_path: Path) -> list[dict[str, Any]]:
    payload = json.loads(sitemap_path.read_text(encoding="utf-8"))
    entries = payload.get("entries") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        raise ValueError(f"No sitemap entries in {sitemap_path}")
    normalized: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        entry = dict(entry)
        if not entry.get("vrkCandidateId"):
            match = ANKETA_ID_PATTERN.search(str(entry.get("url", "")))
            entry["vrkCandidateId"] = match.group(1) if match else None
        normalized.append(entry)
    return normalized


def resolve_name(
    name: str,
    candidates: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """The one sitemap entry whose name matches; None when zero or several do."""
    key = normalize_person_name(name)
    hits = [entry for entry in candidates if normalize_person_name(entry.get("candidateName", "")) == key]
    if len(hits) == 1:
        return hits[0]
    return None


# ---------------------------------------------------------------------------
# Seimas constituencies (rounds)
# ---------------------------------------------------------------------------

SEIMO_WINNER_PATTERN = re.compile(
    r"Seimo nari[ua]\s+išrinkt(?:as|a)\s+(.+?)(?:\.\s|\s+Pastaba|\s+Rūšiuoti|$)"
)
RUNOFF_PATTERN = re.compile(r"reikalingas pakartotinis balsavimas", re.IGNORECASE)
DISTRICT_ROW_PATTERN = re.compile(r"rezultatai_(?:sm|prezidento)_kand\d+")


def seimo_district_pages(results_dir: Path, tree: str, round_number: int) -> list[dict[str, Any]]:
    """The constituency pages of one round: url, constituency id, label."""
    folder = "rezultatai_vienmand_apygardose" + ("" if round_number == 1 else "2")
    index_url = f"{tree_root(tree)}/{folder}/rezultatai_vienmand_apygardose{round_number}turas.html"
    index_html = fetch_optional_page(results_dir, index_url)
    if index_html is None:
        if round_number == 1:
            return []
        # The 2007 by-election tree keeps its round-two index and pages in
        # the round-one folder.
        index_url = f"{tree_root(tree)}/rezultatai_vienmand_apygardose/rezultatai_vienmand_apygardose{round_number}turas.html"
        index_html = fetch_optional_page(results_dir, index_url)
        if index_html is None:
            return []
    pages: list[dict[str, Any]] = []
    for url, label, match in find_links(index_html, index_url, SEIMO_DISTRICT_PATTERN):
        pages.append({"url": url, "resultDistrictId": match.group(1), "label": label, "round": round_number})
    return pages


def _int_cell(value: str) -> int | None:
    digits = re.sub(r"[^\d]", "", value or "")
    return int(digits) if digits else None


def _percent_cell(value: str) -> float | None:
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*%", value or "")
    return float(match.group(1).replace(",", ".")) if match else None


def _set_places(rows: list[dict[str, Any]]) -> None:
    """Standard competition ranking on the totals: ties share a place."""
    totals = sorted((row["votes"] for row in rows if row["votes"] is not None), reverse=True)
    for row in rows:
        row["vieta"] = (totals.index(row["votes"]) + 1) if row["votes"] is not None else None


#: A candidate's own results page, linked from their row of a single-winner
#: race: mayors (2015), presidents (2009, 2014), Seimas districts (2004, 2005).
#: Its number is a results id, issued anew for every round.
RACE_ROW_PATTERN = re.compile(r"(?:rezultatai_(?:sav|prezidento)_kand|rezv_kand_apg_l_)\d+")


def parse_race_table(html: str) -> dict[str, Any]:
    """The candidates of a single-winner race and the printed total.

    A row is `name [| nominator] | apylinkėse | paštu | iš viso | % nuo
    galiojančių | % nuo dalyvavusių`, so the counts are the three cells from
    the first number on. `total` is the "Iš viso" row under the candidates:
    the valid ballots."""
    rows: list[dict[str, Any]] = []
    total = None
    table = None
    for anchor in BeautifulSoup(html, "lxml").find_all("a", href=RACE_ROW_PATTERN):
        tr = anchor.find_parent("tr")
        if tr is None or (table is not None and tr.find_parent("table") is not table):
            continue
        table = tr.find_parent("table")
        cells = _row_texts(tr)
        first = _first_count(cells)
        rows.append(
            {
                "name": normalize_space(anchor.get_text(" ", strip=True)),
                "votesPrecinct": int(cells[first]),
                "votesPostal": int(cells[first + 1]),
                "votes": int(cells[first + 2]),
                "percentValid": _percent_cell(cells[first + 3]),
            }
        )
    if table is not None:
        for tr in table.find_all("tr"):
            cells = _row_texts(tr)
            if cells and cells[0].lower().startswith("iš viso") and cells[1:4] and all(c.isdigit() for c in cells[1:4]):
                total = int(cells[3])
                break
    _set_places(rows)
    return {"rows": rows, "total": total}


def _row_texts(tr: Tag) -> list[str]:
    return [normalize_space(cell.get_text(" ", strip=True)) for cell in tr.find_all(["td", "th"])]


def _first_count(cells: list[str]) -> int:
    """The index of the first of the three vote counts of a results row. The
    first cell is a name or a list number, never a count."""
    for index in range(1, len(cells) - 2):
        if all(cell.isdigit() for cell in cells[index : index + 3]):
            return index
    raise ValueError(f"no vote counts in the results row {cells}")


def _round_entry(row: dict[str, Any], round_number: int, url: str) -> dict[str, Any]:
    """One round of a race as `details.votes[<id>].vienmandate` holds it."""
    return {
        "turas": round_number,
        "balsadezese": row["votesPrecinct"],
        "pastu": row["votesPostal"],
        "isViso": row["votes"],
        "procentai": row["percentValid"],
        "vieta": row["vieta"],
        "saltinis": url,
    }


def collect_race_votes(
    votes: dict[str, dict[str, Any]],
    race: dict[str, Any],
    field: list[dict[str, Any]],
    round_number: int,
    url: str,
) -> dict[str, list[Any]]:
    """Join one round of one race onto `votes` by name within its own field:
    the ids on these rows are the results tree's, not the candidates'.
    Returns the rows that joined nobody and, where the candidates' votes do
    not add up to the printed total, that disagreement."""
    unresolved: list[Any] = []
    for row in race["rows"]:
        hit = resolve_name(row["name"], field)
        if hit is None or not hit.get("vrkCandidateId"):
            unresolved.append({"name": row["name"], "round": round_number, "sourceUrl": url})
            continue
        votes.setdefault(hit["vrkCandidateId"], {}).setdefault("vienmandate", []).append(
            _round_entry(row, round_number, url)
        )
    found = sum(row["votes"] for row in race["rows"])
    mismatches = [] if found == race["total"] else [{"expected": race["total"], "found": found, "sourceUrl": url}]
    return {"unresolved": unresolved, "mismatches": mismatches}


def votes_lookup(details: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """`details.votes` of a results file, with each list's own votes on its
    candidates where the file holds them once per list (`listTotals`)."""
    votes = details.get("votes") or {}
    totals = details.get("listTotals")
    if totals:
        for row in votes.values():
            if row.get("listId"):
                row["sarasoBalsai"] = totals["lists"][row["listId"]]
                row["sarasoRezultatuSaltinis"] = totals["sourceUrl"]
    return votes


#: `details.votes[<id>]` keys that go into the record as they are.
_VOTE_FIELDS = (
    "porinkiminisNumerisSarase",
    "pirmumoBalsai",
    "reitingoBalai",
    "pirmumoBalsuSaltinis",
)
_LIST_VOTE_FIELDS = ("sarasoBalsai", "sarasoRezultatuSaltinis")
_ROUND_FIELDS = ("balsadezese", "pastu", "isViso", "procentai", "vieta", "saltinis")


def apply_votes(candidacy: dict[str, Any], votes: dict[str, Any] | None) -> None:
    """The candidate's vote counts, under the field names of the 2000-2004
    records (issue #99): `pirmumoBalsai` with its post-election list number,
    and `vienmandatesBalsai` (round one) / `vienmandatesBalsai2` (the runoff)
    for a constituency, a mayor or a president. The list's own total goes into
    the block that names the list, `tarybosNarys` or `daugiamandate`, and
    beside the rest where the record has neither (issue #232)."""
    if not votes:
        return
    list_block = next(
        (candidacy[key] for key in ("tarybosNarys", "daugiamandate") if isinstance(candidacy.get(key), dict)),
        candidacy,
    )
    for fields, target in ((_VOTE_FIELDS, candidacy), (_LIST_VOTE_FIELDS, list_block)):
        for key in fields:
            if votes.get(key) is not None:
                target[key] = votes[key]
    for row in votes.get("vienmandate") or []:
        key = "vienmandatesBalsai2" if row.get("turas") == 2 else "vienmandatesBalsai"
        candidacy[key] = {field: row.get(field) for field in _ROUND_FIELDS}


def parse_seimo_district_page(html: str) -> dict[str, Any]:
    """Verdict and candidate rows of one constituency/round page.

    A row is `name | apylinkėse | paštu | iš viso | % nuo galiojančių | % nuo
    dalyvavusių` on every vintage of the page; the counts and the first
    percentage are kept per candidate (issue #99), with `vieta` computed from
    the totals rather than trusted to the page's sort order — the retained
    copies are the "aktyvumasdesc" sort variant."""
    text = page_text(html)
    verdict = None
    runoff = bool(RUNOFF_PATTERN.search(text))
    match = SEIMO_WINNER_PATTERN.search(text)
    if match:
        verdict = normalize_space(match.group(1)).rstrip(".")
    rows: list[dict[str, Any]] = []
    soup = BeautifulSoup(html, "lxml")
    seen_rows: set[int] = set()
    for anchor in soup.find_all("a", href=True):
        # The candidate row pages are "rezultatai_sm_kand<ID>…" from 2012
        # on; the 2009 and 2011 by-election trees reuse the presidential
        # template's "rezultatai_prezidento_kand<ID>…" stem for them; the
        # 2007 and 2008 trees link each row straight to the candidate's
        # anketa — which also puts VRK's candidate id on the row.
        anketa_match = ANKETA_ID_PATTERN.search(anchor["href"])
        if not (DISTRICT_ROW_PATTERN.search(anchor["href"]) or anketa_match):
            continue
        tr = anchor.find_parent("tr")
        if tr is not None:
            if id(tr) in seen_rows:
                continue
            seen_rows.add(id(tr))
        cells = [normalize_space(td.get_text(" ", strip=True)) for td in tr.find_all("td")] if tr else []
        rows.append(
            {
                "vrkCandidateId": anketa_match.group(1) if anketa_match else None,
                "name": normalize_space(anchor.get_text(" ", strip=True)),
                "votesPrecinct": _int_cell(cells[1]) if len(cells) > 1 else None,
                "votesPostal": _int_cell(cells[2]) if len(cells) > 2 else None,
                "votes": _int_cell(cells[3]) if len(cells) > 3 else None,
                "percentValid": _percent_cell(cells[4]) if len(cells) > 4 else None,
            }
        )
    _set_places(rows)
    # Constituency heading: "Biržų - Kupiškio rinkimų apygarda" / "Nr. 48" appear in the page text.
    number_match = re.search(r"apygard[ao]s? Nr\.?\s*(\d+)|Nr\.\s*(\d+)", text)
    number = None
    if number_match:
        number = int(number_match.group(1) or number_match.group(2))
    return {"verdictName": verdict, "runoff": runoff, "rows": rows, "number": number, "text": text}


FIRST_ROUND_ELECTED_PAGE = "rezultatai_vienmand_apygardose/isrinkti_seimo_nariai.html"


def first_round_elected_by_label(results_dir: Path, tree: str) -> dict[str, dict[str, Any]]:
    """The tree's first-round elected-members page, keyed by constituency
    label ("56. Vilniaus - Šalčininkų"). The 2008 and 2009 trees publish it
    (a constituency decided outright in round one gets no verdict sentence
    on its own page and no round-two page); the 2011 and 2013 trees do not,
    and a missing page is simply an empty map."""
    url = f"{tree_root(tree)}/{FIRST_ROUND_ELECTED_PAGE}"
    html = fetch_optional_page(results_dir, url)
    if html is None:
        return {}
    by_label: dict[str, dict[str, Any]] = {}
    for member in parse_elected_members_page(html, url):
        label = member["cells"][1] if len(member["cells"]) > 1 else ""
        if label:
            by_label[label] = {**member, "sourceUrl": url}
    return by_label


def seimo_constituency_winners(results_dir: Path, tree: str) -> list[dict[str, Any]]:
    """One record per constituency: the winner's name, the deciding round and
    how it was read (verdict sentence or runoff plurality), plus every round's
    candidate rows under `rounds` — the per-candidate votes issue #99 joins
    onto the records."""
    winners: list[dict[str, Any]] = []
    round_one = seimo_district_pages(results_dir, tree, 1)
    round_two = seimo_district_pages(results_dir, tree, 2)
    # Round-two pages are matched to round-one constituencies by label
    # (e.g. "48. Biržų - Kupiškio"); their ids are re-issued.
    round_two_by_label = {page["label"]: page for page in round_two}
    first_round_elected = first_round_elected_by_label(results_dir, tree)
    for page in round_one:
        parsed = parse_seimo_district_page(fetch_page(results_dir, page["url"]))
        second = round_two_by_label.get(page["label"])
        if second is None and len(round_two) == 1 and len(round_one) == 1:
            second = round_two[0]
        parsed_two = (
            parse_seimo_district_page(fetch_page(results_dir, second["url"]))
            if second is not None
            else None
        )
        rounds = [{"round": 1, "sourceUrl": page["url"], "rows": parsed["rows"]}]
        if parsed_two is not None:
            rounds.append({"round": 2, "sourceUrl": second["url"], "rows": parsed_two["rows"]})
        record: dict[str, Any] = {
            "constituencyLabel": page["label"],
            "constituencyNumber": parsed["number"],
            "resultDistrictId": page["resultDistrictId"],
            "field": [row["name"] for row in parsed["rows"]],
            "rounds": rounds,
            "winnerName": None,
            "round": None,
            "method": None,
            "sourceUrl": None,
        }
        if parsed["verdictName"]:
            record.update(winnerName=parsed["verdictName"], round=1, method="verdict", sourceUrl=page["url"])
        elif page["label"] in first_round_elected:
            member = first_round_elected[page["label"]]
            record.update(winnerName=member["name"], round=1, method="first-round-list", sourceUrl=member["sourceUrl"])
        elif parsed_two is not None:
            if parsed_two["verdictName"]:
                record.update(winnerName=parsed_two["verdictName"], round=2, method="verdict", sourceUrl=second["url"])
            else:
                ranked = [row for row in parsed_two["rows"] if row["votes"] is not None]
                ranked.sort(key=lambda row: -row["votes"])
                if len(ranked) >= 2 and ranked[0]["votes"] > ranked[1]["votes"]:
                    record.update(
                        winnerName=ranked[0]["name"], round=2, method="runoff-plurality", sourceUrl=second["url"]
                    )
        winners.append(record)
    return winners


# ---------------------------------------------------------------------------
# Elected-member lists (2012 Seimas, 2014 EP)
# ---------------------------------------------------------------------------


def parse_elected_members_page(html: str, base_url: str) -> list[dict[str, Any]]:
    """Rows of an elected-members page: anketa id, name, the other cells."""
    soup = BeautifulSoup(html, "lxml")
    members: list[dict[str, Any]] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        match = ANKETA_ID_PATTERN.search(anchor["href"])
        if match is None:
            continue
        vrk_id = match.group(1)
        if vrk_id in seen:
            continue
        seen.add(vrk_id)
        tr = anchor.find_parent("tr")
        cells = [normalize_space(td.get_text(" ", strip=True)) for td in tr.find_all("td")] if tr else []
        members.append(
            {
                "vrkCandidateId": vrk_id,
                "name": normalize_space(anchor.get_text(" ", strip=True)),
                "cells": cells,
                "anketaUrl": resolve_url(anchor["href"], base_url),
            }
        )
    return members


# ---------------------------------------------------------------------------
# Votes (issue #99): preference pages and district rows
# ---------------------------------------------------------------------------


def parse_preference_page(html: str, url: str) -> list[dict[str, Any]]:
    """One `partijos_pirmumo_balsai<listId>.html` page: the list in its
    post-election order — post-election number, name (an anketa link, so
    VRK's candidate id is on the row), pre-election number, preference votes
    and rating points. The 2008 and 2012 trees print the same five columns."""
    soup = BeautifulSoup(html, "lxml")
    rows: list[dict[str, Any]] = []
    seen_rows: set[int] = set()
    for anchor in soup.find_all("a", href=True):
        match = ANKETA_ID_PATTERN.search(anchor["href"])
        if match is None:
            continue
        tr = anchor.find_parent("tr")
        if tr is None or id(tr) in seen_rows:
            continue
        seen_rows.add(id(tr))
        cells = [normalize_space(td.get_text(" ", strip=True)) for td in tr.find_all("td")]
        if len(cells) < 4:
            continue
        rows.append(
            {
                "vrkCandidateId": match.group(1),
                "name": normalize_space(anchor.get_text(" ", strip=True)),
                "porinkiminisNumerisSarase": _int_cell(cells[0]),
                "numerisSarase": _int_cell(cells[2]),
                "pirmumoBalsai": _int_cell(cells[3]),
                "reitingoBalai": _int_cell(cells[4]) if len(cells) > 4 else None,
            }
        )
    return rows


LIST_TOTALS_PAGE = "rezultatai_daugiamand_apygardose/rezultatai_daugiamand_apygardose1turas.html"
PREFERENCE_PAGE_PATTERN = re.compile(r"partijos_pirmumo_balsai(\d+)\.html$")


def parse_list_totals_page(html: str) -> dict[str, Any]:
    """The nationwide list table of a Seimas or EP election (2008-2014):
    every list's votes by its id, and the printed total."""
    lists: dict[str, int] = {}
    total = None
    table = None
    for anchor in BeautifulSoup(html, "lxml").find_all("a", href=PREFERENCE_PAGE_PATTERN):
        tr = anchor.find_parent("tr")
        table = table or tr.find_parent("table")
        cells = _row_texts(tr)
        lists[PREFERENCE_PAGE_PATTERN.search(anchor["href"]).group(1)] = int(cells[_first_count(cells) + 2])
    for tr in table.find_all("tr") if table is not None else []:
        cells = _row_texts(tr)
        if cells and cells[0].lower().startswith("iš viso"):
            total = int(cells[_first_count(cells) + 2])
            break
    return {"lists": lists, "total": total}


def collect_list_votes(
    results_dir: Path, tree: str, entries: list[dict[str, Any]]
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Every list candidate's preference votes and final place, keyed by VRK
    candidate id: one ranking page per list named in the sitemap (none on a
    by-election). The lists' own votes are in the stats' `listTotals`, which
    `votes_lookup` puts on each candidate by `listId`."""
    votes: dict[str, dict[str, Any]] = {}
    list_ids = sorted(
        {
            str((entry.get("daugiamandateCandidacy") or {}).get("sarasoId") or "").split("-")[0]
            for entry in entries
        }
        - {""}
    )
    missing: list[str] = []
    mismatches: list[dict[str, Any]] = []
    totals: dict[str, Any] = {"lists": {}, "total": None}
    totals_url = f"{tree_root(tree)}/{LIST_TOTALS_PAGE}"
    if list_ids:
        totals = parse_list_totals_page(fetch_page(results_dir, totals_url))
        found = sum(totals["lists"].values())
        if found != totals["total"]:
            mismatches.append({"expected": totals["total"], "found": found, "sourceUrl": totals_url})
    for list_id in list_ids:
        url = f"{tree_root(tree)}/rezultatai_daugiamand_apygardose/partijos_pirmumo_balsai{list_id}.html"
        html = fetch_optional_page(results_dir, url)
        if html is None:
            missing.append(url)
            continue
        for row in parse_preference_page(html, url):
            entry = votes.setdefault(row["vrkCandidateId"], {})
            entry["porinkiminisNumerisSarase"] = row["porinkiminisNumerisSarase"]
            entry["pirmumoBalsai"] = row["pirmumoBalsai"]
            if row["reitingoBalai"] is not None:
                entry["reitingoBalai"] = row["reitingoBalai"]
            entry["pirmumoBalsuSaltinis"] = url
            entry["listId"] = list_id
    return votes, {
        # Once per list, not on every candidate: with the page's address on
        # 1,577 rows the 2008 file was too big for git to carry.
        "listTotals": {"sourceUrl": totals_url, "lists": totals["lists"]} if list_ids else None,
        "preferencePages": len(list_ids) - len(missing),
        "preferencePagesMissing": missing,
        "voteSumMismatches": mismatches,
    }


def collect_seimo_votes(
    results_dir: Path,
    tree: str,
    entries: list[dict[str, Any]],
    winners: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Every candidate's votes, keyed by VRK candidate id (issue #99).

    Preference votes come from one `partijos_pirmumo_balsai<listId>.html`
    page per list (`collect_list_votes`) — the list ids are on the sitemap's
    own candidacies (the 2012 form carries a `-1` suffix the page name drops)
    and the rows carry anketa links, so that join is by id. District votes ride the constituency
    pages `seimo_constituency_winners` already walked: a row with an anketa
    link (2007-2008) joins by id, one without (the 2012-on `sm_kand` row
    pages, whose ids are re-issued) resolves by name within the
    constituency's own candidates, and a row resolving to neither is a
    counted finding, not a silent drop.
    """
    votes, list_stats = collect_list_votes(results_dir, tree, entries)

    unresolved_rows: list[dict[str, Any]] = []
    for record in winners:
        field = [
            entry
            for entry in entries
            if entry.get("vienmandateCandidacy")
            and (
                record["constituencyNumber"] is None
                or (entry.get("vienmandateCandidacy") or {}).get("apygardosNumeris")
                == record["constituencyNumber"]
            )
        ]
        # The single-constituency by-elections' sitemaps carry no per-entry
        # constituency block at all (2015 Žirmūnai, Varėna-Eišiškės); the
        # whole sitemap is that one constituency's field.
        if not field:
            field = entries
        for round_info in record.get("rounds", []):
            for row in round_info["rows"]:
                vrk_id = row.get("vrkCandidateId")
                if vrk_id is None:
                    hit = resolve_name(row["name"], field)
                    vrk_id = hit.get("vrkCandidateId") if hit else None
                if not vrk_id:
                    unresolved_rows.append(
                        {
                            "name": row["name"],
                            "constituency": record["constituencyLabel"],
                            "sourceUrl": round_info["sourceUrl"],
                        }
                    )
                    continue
                votes.setdefault(vrk_id, {}).setdefault("vienmandate", []).append(
                    _round_entry(row, round_info["round"], round_info["sourceUrl"])
                )

    in_sitemap = {entry["vrkCandidateId"] for entry in entries if entry.get("vrkCandidateId")}
    stats = {
        **list_stats,
        "candidatesWithVotes": len(votes),
        "votesNotInSitemap": len(set(votes) - in_sitemap),
        "voteRowsUnresolved": unresolved_rows,
    }
    return votes, stats


# ---------------------------------------------------------------------------
# Municipal councils and mayors
# ---------------------------------------------------------------------------

# "Meru išrinktas …" / "Mere išrinkta …" — the noun inflects with the winner.
MAYOR_WINNER_PATTERN = re.compile(r"Mer[ue] išrinkt(?:as|a)\s+(.+?)(?:\.\s|\.$|\s+Kandidatas|$)")


def municipal_index_pages(results_dir: Path, tree: str, round_number: int) -> list[dict[str, Any]]:
    if round_number == 1:
        index_url = f"{tree_root(tree)}/rezultatai_daugiamand_apygardose/rezultatai_daugiamand_apygardose1turas.html"
    else:
        index_url = f"{tree_root(tree)}/rezultatai_vienmand_apygardose2/rezultatai_vienmand_apygardose2turas.html"
    index_html = fetch_optional_page(results_dir, index_url)
    if index_html is None:
        return []
    pages: list[dict[str, Any]] = []
    for url, label, match in find_links(index_html, index_url, RESULT_DISTRICT_PATTERN):
        pages.append({"url": url, "resultDistrictId": match.group(1), "label": label, "round": round_number})
    return pages


def _row_mandates(cells: list[str]) -> int | None:
    # The mandate count is the row's last cell on every vintage of the page:
    # Rinkimų Nr. | list | "pirm." | apylinkėse | paštu | iš viso | % [| % su
    # pirmumo] | Mandatų skaičius — 2015 has the extra percentage, 2011 not.
    if not cells:
        return None
    last = cells[-1].replace(" ", "")
    return int(last) if last.isdigit() else None


def parse_municipality_results_page(html: str, url: str) -> dict[str, Any]:
    """Per-list mandate counts with ranking-page links, the self-nominated
    individuals' rows, the mayoral field and verdict, of one municipality's
    round-one results page."""
    soup = BeautifulSoup(html, "lxml")
    text = page_text(html)
    lists: list[dict[str, Any]] = []
    individuals: list[dict[str, Any]] = []
    results_table = None
    for anchor in soup.find_all("a", href=True):
        match = LIST_RANKING_PATTERN.search(anchor["href"])
        if match is None:
            continue
        tr = anchor.find_parent("tr")
        if tr is None:
            continue
        if results_table is None:
            results_table = tr.find_parent("table")
        cells = [normalize_space(td.get_text(" ", strip=True)) for td in tr.find_all("td")]
        lists.append(
            {
                "listName": cells[1] if len(cells) > 1 else normalize_space(anchor.get_text(" ", strip=True)),
                "listId": match.group(2),
                "rankingUrl": resolve_url(anchor["href"], url),
                "mandates": _row_mandates(cells),
                "votes": int(cells[_first_count(cells) + 2]),
            }
        )
    for anchor in soup.find_all("a", href=True):
        match = SELF_NOMINATED_RESULT_PATTERN.search(anchor["href"])
        if match is None:
            continue
        tr = anchor.find_parent("tr")
        if tr is None:
            continue
        cells = [normalize_space(td.get_text(" ", strip=True)) for td in tr.find_all("td")]
        first = _first_count(cells)
        individuals.append(
            {
                "vrkCandidateId": match.group(1),
                "name": normalize_space(anchor.get_text(" ", strip=True)),
                "mandates": _row_mandates(cells),
                "votesPrecinct": int(cells[first]),
                "votesPostal": int(cells[first + 1]),
                "votes": int(cells[first + 2]),
            }
        )
    mayoral_field: list[str] = []
    for anchor in soup.find_all("a", href=True):
        if "rezultatai_sav_kand" in anchor["href"]:
            mayoral_field.append(normalize_space(anchor.get_text(" ", strip=True)))
    verdict = None
    match = MAYOR_WINNER_PATTERN.search(text)
    if match:
        verdict = normalize_space(match.group(1)).rstrip(".")
    # The seats the page distributes: the results table's own "Iš viso" row,
    # whose last cell is the mandate column's total (individuals' seats
    # included, in 2011). The table is the one the ranking links live in.
    mandates_total = None
    votes_total = None
    if results_table is not None:
        for tr in results_table.find_all("tr"):
            cells = _row_texts(tr)
            if cells and cells[0].lower().startswith("iš viso"):
                mandates_total = _row_mandates([cell for cell in cells if cell])
                votes_total = int(cells[_first_count(cells) + 2])
                break
    if mandates_total is None:
        total_match = re.search(r"Iš viso:?\s*(?:\d[\d\s]*\s+){3}[\d,]+%\s+[\d,]+%\s+(\d+)", text)
        mandates_total = int(total_match.group(1)) if total_match else None
    return {
        "lists": lists,
        "individuals": individuals,
        "mayoralField": list(dict.fromkeys(mayoral_field)),
        "mayorVerdictName": verdict,
        "listMandatesTotal": mandates_total,
        "votesTotal": votes_total,
        "mayoralRace": parse_race_table(html),
    }


def parse_list_ranking_page(html: str, url: str) -> list[dict[str, Any]]:
    """Post-preference ranking rows: rank, anketa id, name, mayor-elect marker,
    and the preference votes the ranking was computed from (issue #99).

    A candidate whose votes VRK voided after the election (six in 2015) is
    printed last with "-" for a rank and 0 votes. The votes were cast, so the
    0 is not a count: they are None (issue #232)."""
    soup = BeautifulSoup(html, "lxml")
    rows: list[dict[str, Any]] = []
    for anchor in soup.find_all("a", href=True):
        match = ANKETA_ID_PATTERN.search(anchor["href"])
        if match is None:
            continue
        tr = anchor.find_parent("tr")
        if tr is None:
            continue
        cells = tr.find_all("td")
        rank_text = normalize_space(cells[0].get_text(" ", strip=True)) if cells else ""
        # rank | name (+ mayor-elect marker) | pre-election position | preference votes
        pre_text = normalize_space(cells[2].get_text(" ", strip=True)) if len(cells) > 2 else ""
        votes_text = normalize_space(cells[3].get_text(" ", strip=True)) if len(cells) > 3 else ""
        name_cell_text = normalize_space(anchor.parent.get_text(" ", strip=True)) if anchor.parent else ""
        rank = int(rank_text) if rank_text.isdigit() else None
        rows.append(
            {
                "rank": rank,
                "preElectionPosition": int(pre_text) if pre_text.isdigit() else None,
                "preferenceVotes": _int_cell(votes_text) if rank is not None else None,
                "vrkCandidateId": match.group(1),
                "name": normalize_space(anchor.get_text(" ", strip=True)),
                "mayorElect": MAYOR_ELECT_MARKER in name_cell_text,
            }
        )
    rows.sort(key=lambda row: (row["rank"] is None, row["rank"] or 0))
    return rows


def parse_composition_page(html: str) -> dict[str, Any]:
    """The council composition snapshot: mandates, members with recognition
    dates, and the early-termination table (names only)."""
    soup = BeautifulSoup(html, "lxml")
    text = page_text(html)
    # "Mandatų skaičius, įskaitant merą: 25" once mayors were elected
    # directly (2015); "Mandatų skaičius: 51" before that (2011).
    mandates_match = re.search(r"Mandatų skaičius(?:, įskaitant merą)?:\s*(\d+)", text)
    members: list[dict[str, Any]] = []
    for anchor in soup.find_all("a", href=True):
        match = ANKETA_ID_PATTERN.search(anchor["href"])
        if match is None:
            continue
        tr = anchor.find_parent("tr")
        cells = [normalize_space(td.get_text(" ", strip=True)) for td in tr.find_all("td")] if tr else []
        date = next((cell for cell in cells if re.fullmatch(r"\d{4}-\d{2}-\d{2}", cell)), None)
        members.append(
            {
                "vrkCandidateId": match.group(1),
                "name": normalize_space(anchor.get_text(" ", strip=True)),
                "recognized": date,
                "mayor": "(MERAS)" in (cells[1] if len(cells) > 1 else "") or "(MERĖ)" in (cells[1] if len(cells) > 1 else ""),
            }
        )
    return {
        "mandates": int(mandates_match.group(1)) if mandates_match else None,
        "members": members,
    }


def municipal_winners(
    results_dir: Path,
    tree: str,
    composition_tree: str | None = None,
) -> dict[str, Any]:
    """Per municipality: the mayor-elect (name, round, method) and the
    elected council members (ids, from the list rankings), with the
    composition-page cross-check when that tree is given."""
    round_one = municipal_index_pages(results_dir, tree, 1)
    round_two = municipal_index_pages(results_dir, tree, 2)
    round_two_by_label = {page["label"]: page for page in round_two}

    composition_by_label: dict[str, str] = {}
    if composition_tree:
        index_url = f"{tree_root(composition_tree)}/savivaldybiu_tarybu_sudetis/savivaldybes.html"
        index_html = fetch_optional_page(results_dir, index_url)
        if index_html is not None:
            for url, label, _ in find_links(index_html, index_url, COMPOSITION_PATTERN):
                composition_by_label[label] = url

    municipalities: list[dict[str, Any]] = []
    for page in round_one:
        html = fetch_page(results_dir, page["url"])
        parsed = parse_municipality_results_page(html, page["url"])
        record: dict[str, Any] = {
            "label": page["label"],
            "resultDistrictId": page["resultDistrictId"],
            "sourceUrl": page["url"],
            "mayoralField": parsed["mayoralField"],
            "mayor": None,
            "lists": [],
            "individuals": parsed["individuals"],
            "council": [],
            "listMandatesTotal": parsed["listMandatesTotal"],
            "votesTotal": parsed["votesTotal"],
            "mayoralRounds": [],
        }
        if parsed["mayoralRace"]["rows"]:
            record["mayoralRounds"].append({"round": 1, "sourceUrl": page["url"], "race": parsed["mayoralRace"]})
        if parsed["mayorVerdictName"]:
            record["mayor"] = {"name": parsed["mayorVerdictName"], "round": 1, "method": "verdict", "sourceUrl": page["url"]}
        else:
            second = round_two_by_label.get(page["label"])
            if second is not None:
                second_html = fetch_page(results_dir, second["url"])
                second_parsed = parse_municipality_results_page(second_html, second["url"])
                record["mayoralRounds"].append(
                    {"round": 2, "sourceUrl": second["url"], "race": second_parsed["mayoralRace"]}
                )
                if second_parsed["mayorVerdictName"]:
                    record["mayor"] = {
                        "name": second_parsed["mayorVerdictName"],
                        "round": 2,
                        "method": "verdict",
                        "sourceUrl": second["url"],
                    }
                    record["mayoralField"] = list(dict.fromkeys(record["mayoralField"] + second_parsed["mayoralField"]))
        mayor_elect_ids: list[str] = []
        for list_info in parsed["lists"]:
            ranking = parse_list_ranking_page(fetch_page(results_dir, list_info["rankingUrl"]), list_info["rankingUrl"])
            mandates = list_info["mandates"] or 0
            elected_rows: list[dict[str, Any]] = []
            for row in ranking:
                if row["mayorElect"]:
                    mayor_elect_ids.append(row["vrkCandidateId"])
                    continue
                if len(elected_rows) < mandates:
                    elected_rows.append(row)
            record["lists"].append(
                {
                    "listName": list_info["listName"],
                    "listId": list_info["listId"],
                    "mandates": mandates,
                    "votes": list_info["votes"],
                    "rankingUrl": list_info["rankingUrl"],
                    "rankedCandidates": len(ranking),
                    "electedIds": [row["vrkCandidateId"] for row in elected_rows],
                    "electedShort": max(0, mandates - len(elected_rows)),
                    # Every ranked candidate's row, winners and losers alike —
                    # the preference votes issue #99 joins onto the records.
                    "rankingRows": ranking,
                }
            )
            record["council"].extend(
                {
                    "vrkCandidateId": row["vrkCandidateId"],
                    "name": row["name"],
                    "listName": list_info["listName"],
                    "rank": row["rank"],
                    "preElectionPosition": row["preElectionPosition"],
                    "sourceUrl": list_info["rankingUrl"],
                }
                for row in elected_rows
            )
        # A self-nominated individual wins a seat on the mandate column of
        # the results table itself — there is no ranking page to walk.
        record["council"].extend(
            {
                "vrkCandidateId": individual["vrkCandidateId"],
                "name": individual["name"],
                "listName": None,
                "rank": None,
                "preElectionPosition": None,
                "selfNominated": True,
                "sourceUrl": page["url"],
            }
            for individual in parsed["individuals"]
            if individual["mandates"]
        )
        record["mayorElectIdsFromRankings"] = mayor_elect_ids
        if composition_by_label.get(page["label"]):
            comp = parse_composition_page(fetch_page(results_dir, composition_by_label[page["label"]]))
            record["composition"] = {
                "sourceUrl": composition_by_label[page["label"]],
                "mandates": comp["mandates"],
                "memberIds": [member["vrkCandidateId"] for member in comp["members"]],
                "memberNames": [member["name"] for member in comp["members"]],
                "mayorIds": [member["vrkCandidateId"] for member in comp["members"] if member["mayor"]],
            }
        municipalities.append(record)
    return {"municipalities": municipalities, "roundOnePages": len(round_one), "roundTwoPages": len(round_two)}


# ---------------------------------------------------------------------------
# Results file
# ---------------------------------------------------------------------------


#: The results-file key a builder sets when it read the pages and found that
#: nobody was elected -- every constituency `neįvyko`, as in the 1998-1999
#: Seimas by-elections and the 2003 new elections. Without it an empty
#: `elected` map is not a result at all (see `write_results`).
NOBODY_ELECTED_KEY = "nobodyElected"

#: `write_results`' statement that a file holds votes and no elected status:
#: the elections from 2016 on, whose candidate pages name the winners.
VOTES_ONLY_KEY = "votesOnly"


def write_results(
    output_path: Path,
    election_id: str,
    elected: dict[str, dict[str, Any]],
    stats: dict[str, Any],
    sources: list[str],
    details: dict[str, Any] | None = None,
    *,
    nobody_elected: bool = False,
    votes_only: bool = False,
) -> Path:
    """Write the results file the parse stage joins `isrinktas` from.

    An empty `elected` map is refused unless the builder says, in so many
    words, that nobody was elected. A file with an empty map turns every
    candidate parsed against it into `isrinktas: false`, so a build that
    found no winner because a page did not parse, or a fetch was swallowed,
    must not leave one behind (issue #134): the four elections in which
    nobody *was* elected carry `nobodyElected: true`, and
    `load_results_lookup` treats an empty map without it as no results.

    `votes_only` is the third case (issue #232): the file says nothing about
    who was elected, and carries `votesOnly: true` with `details.votes`. It
    must hold votes, and it can hold no winner.
    """
    if votes_only:
        if elected or nobody_elected:
            raise ValueError(f"{election_id}: a votes-only file says nothing about who was elected")
        if not (details or {}).get("votes"):
            raise ValueError(f"{election_id}: no votes read; refusing to write an empty votes-only file")
    elif not elected and not nobody_elected:
        raise ValueError(
            f"{election_id}: no winner resolved and the builder did not say nobody was"
            " elected; refusing to write a results file that would mark every"
            " candidate isrinktas: false"
        )
    if elected and nobody_elected:
        raise ValueError(f"{election_id}: {len(elected)} winner(s) resolved, yet nobody_elected was set")
    payload: dict[str, Any] = {
        "electionId": election_id,
        "generatedAt": utc_now_iso(),
        "sources": sources,
        "stats": stats,
        "elected": elected,
    }
    if nobody_elected:
        payload[NOBODY_ELECTED_KEY] = True
    if votes_only:
        payload[VOTES_ONLY_KEY] = True
    if details:
        payload["details"] = details
    write_json(output_path, payload)
    return output_path


def load_results_lookup(results_path: Path | None) -> dict[str, dict[str, Any]] | None:
    """The elected map of a results file, or None when there are no results
    to join -- the parse stage then leaves `isrinktas` unknown rather than
    false.

    "No results" is a file that is absent, and also a file whose `elected`
    map is empty without the builder's `nobodyElected` statement: an empty
    join used to read as "everyone lost", which is worse than no file at all
    (issue #134). The four elections in which nobody was elected carry the
    key, and their candidates stay a known `false`. A `votesOnly` file is
    "no results" here as well: `load_votes` reads it.
    """
    if results_path is None or not results_path.exists():
        return None
    payload = json.loads(results_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return None
    if payload.get(VOTES_ONLY_KEY):
        return None
    elected = payload.get("elected")
    if not isinstance(elected, dict):
        return None
    if not elected and not payload.get(NOBODY_ELECTED_KEY):
        return None
    return elected


def count_stats(elected: dict[str, dict[str, Any]]) -> dict[str, int]:
    return dict(Counter(entry.get("seat", "?") for entry in elected.values()))


# ---------------------------------------------------------------------------
# Builders, one per page family
# ---------------------------------------------------------------------------


def _winner_entry(seat: str, source_url: str, method: str, **extra: Any) -> dict[str, Any]:
    entry = {"seat": seat, "method": method, "sourceUrl": source_url}
    entry.update(extra)
    return entry


def build_seimo_constituency_results(
    election_id: str,
    tree: str,
    sitemap_path: Path,
    results_dir: Path,
    output_path: Path,
) -> tuple[Path, dict[str, Any]]:
    """Seimo elections decided constituency by constituency (2013, the 2015
    by-elections): one winner per constituency, resolved by name within the
    constituency's candidates."""
    entries = load_sitemap_entries(sitemap_path)
    winners = seimo_constituency_winners(results_dir, tree)
    votes, vote_stats = collect_seimo_votes(results_dir, tree, entries, winners)
    elected: dict[str, dict[str, Any]] = {}
    unresolved: list[dict[str, Any]] = []
    for record in winners:
        if not record["winnerName"]:
            unresolved.append({"constituency": record["constituencyLabel"], "reason": "no-verdict"})
            continue
        # The constituency's own field first (the sitemap carries the
        # constituency number for multi-constituency elections), then the
        # whole election when it has a single constituency.
        field = [
            entry
            for entry in entries
            if record["constituencyNumber"] is None
            or (entry.get("vienmandateCandidacy") or {}).get("apygardosNumeris") in (None, record["constituencyNumber"])
        ]
        hit = resolve_name(record["winnerName"], field)
        if hit is None or not hit.get("vrkCandidateId"):
            unresolved.append(
                {"constituency": record["constituencyLabel"], "winnerName": record["winnerName"], "reason": "name-not-resolved"}
            )
            continue
        elected[hit["vrkCandidateId"]] = _winner_entry(
            "vienmandate",
            record["sourceUrl"],
            record["method"],
            round=record["round"],
            constituency=record["constituencyLabel"],
        )
    stats = {
        "constituencies": len(winners),
        "winnersResolved": len(elected),
        "unresolved": len(unresolved),
        "decidedInRoundTwo": sum(1 for record in winners if record["round"] == 2),
        "byRunoffPlurality": sum(1 for record in winners if record["method"] == "runoff-plurality"),
        "candidatesWithVotes": vote_stats["candidatesWithVotes"],
        "voteRowsUnresolved": len(vote_stats["voteRowsUnresolved"]),
    }
    sources = [record["sourceUrl"] for record in winners if record["sourceUrl"]]
    details = {
        "unresolved": unresolved,
        # The per-candidate rows live under `votes`; repeating them inside
        # every constituency record would double the file.
        "constituencies": [
            {key: value for key, value in record.items() if key != "rounds"} for record in winners
        ],
        "votes": votes,
        "voteRowsUnresolved": vote_stats["voteRowsUnresolved"],
    }
    write_results(output_path, election_id, elected, stats, sources, details)
    return output_path, stats


def build_seimo_members_results(
    election_id: str,
    tree: str,
    sitemap_path: Path,
    results_dir: Path,
    output_path: Path,
    members_page: str = "rinkimu_diena/isrinkti_seimo_nariai_kadencijaik.html",
) -> tuple[Path, dict[str, Any]]:
    """A Seimo general election with VRK's elected-members page (2012): ids
    come from the page's anketa links; the seat type from its constituency
    column. The constituency pages are walked too, as the cross-check that
    every constituency winner on the list is the one the constituency page
    names."""
    entries = load_sitemap_entries(sitemap_path)
    by_id = {entry["vrkCandidateId"]: entry for entry in entries if entry.get("vrkCandidateId")}
    url = f"{tree_root(tree)}/{members_page}"
    members = parse_elected_members_page(fetch_page(results_dir, url), url)
    elected: dict[str, dict[str, Any]] = {}
    not_in_sitemap: list[dict[str, Any]] = []
    for member in members:
        seat_cell = member["cells"][1] if len(member["cells"]) > 1 else ""
        seat = "daugiamandate" if seat_cell.lower().startswith("daugiamandat") else "vienmandate"
        if member["vrkCandidateId"] not in by_id:
            not_in_sitemap.append(member)
            continue
        elected[member["vrkCandidateId"]] = _winner_entry(
            seat, url, "members-list", constituency=None if seat == "daugiamandate" else seat_cell, party=member["cells"][2] if len(member["cells"]) > 2 else None
        )
    # Cross-check against the constituency pages.
    winners = seimo_constituency_winners(results_dir, tree)
    votes, vote_stats = collect_seimo_votes(results_dir, tree, entries, winners)
    agree = disagree = unresolved = 0
    disagreements: list[dict[str, Any]] = []
    for record in winners:
        if not record["winnerName"]:
            unresolved += 1
            continue
        field = [
            entry for entry in entries
            if (entry.get("vienmandateCandidacy") or {}).get("apygardosNumeris") == record["constituencyNumber"]
        ]
        hit = resolve_name(record["winnerName"], field)
        if hit is None:
            unresolved += 1
            disagreements.append({"constituency": record["constituencyLabel"], "winnerName": record["winnerName"], "reason": "name-not-resolved"})
            continue
        if elected.get(hit["vrkCandidateId"], {}).get("seat") == "vienmandate":
            agree += 1
        else:
            disagree += 1
            disagreements.append({"constituency": record["constituencyLabel"], "winnerName": record["winnerName"], "vrkCandidateId": hit["vrkCandidateId"], "reason": "not-on-members-list-as-constituency-winner"})
    stats = {
        "membersListed": len(members),
        "membersInSitemap": len(elected),
        "membersNotInSitemap": len(not_in_sitemap),
        "seats": count_stats(elected),
        "constituencyPages": len(winners),
        "constituencyWinnersAgree": agree,
        "constituencyWinnersDisagree": disagree,
        "constituencyWinnersUnresolved": unresolved,
        "preferencePages": vote_stats["preferencePages"],
        "preferencePagesMissing": len(vote_stats["preferencePagesMissing"]),
        "candidatesWithVotes": vote_stats["candidatesWithVotes"],
        "voteRowsUnresolved": len(vote_stats["voteRowsUnresolved"]),
        "voteSumMismatches": len(vote_stats["voteSumMismatches"]),
    }
    details = {
        "notInSitemap": not_in_sitemap,
        "disagreements": disagreements,
        # The per-candidate rows live under `votes`; repeating them inside
        # every constituency record would double the file.
        "constituencies": [
            {key: value for key, value in record.items() if key != "rounds"} for record in winners
        ],
        "votes": votes,
        "voteRowsUnresolved": vote_stats["voteRowsUnresolved"],
        "listTotals": vote_stats["listTotals"],
        "preferencePagesMissing": vote_stats["preferencePagesMissing"],
        "voteSumMismatches": vote_stats["voteSumMismatches"],
    }
    write_results(output_path, election_id, elected, stats, [url], details)
    return output_path, stats


def build_ep_results(
    election_id: str,
    tree: str,
    sitemap_path: Path,
    results_dir: Path,
    output_path: Path,
    members_page: str = "rezultatai/rezultatai.html",
) -> tuple[Path, dict[str, Any]]:
    entries = load_sitemap_entries(sitemap_path)
    by_id = {entry["vrkCandidateId"]: entry for entry in entries if entry.get("vrkCandidateId")}
    url = f"{tree_root(tree)}/{members_page}"
    members = parse_elected_members_page(fetch_page(results_dir, url), url)
    elected: dict[str, dict[str, Any]] = {}
    not_in_sitemap: list[dict[str, Any]] = []
    for member in members:
        if member["vrkCandidateId"] not in by_id:
            not_in_sitemap.append(member)
            continue
        elected[member["vrkCandidateId"]] = _winner_entry(
            "daugiamandate", url, "members-list", party=member["cells"][1] if len(member["cells"]) > 1 else None
        )
    votes, vote_stats = collect_list_votes(results_dir, tree, entries)
    stats = {
        "membersListed": len(members),
        "membersInSitemap": len(elected),
        "membersNotInSitemap": len(not_in_sitemap),
        "preferencePages": vote_stats["preferencePages"],
        "candidatesWithVotes": len(votes),
        "votesNotInSitemap": len(set(votes) - set(by_id)),
        "voteSumMismatches": len(vote_stats["voteSumMismatches"]),
    }
    details = {
        "notInSitemap": not_in_sitemap,
        "votes": votes,
        **{key: vote_stats[key] for key in ("listTotals", "preferencePagesMissing", "voteSumMismatches")},
    }
    write_results(output_path, election_id, elected, stats, [url, f"{tree_root(tree)}/{LIST_TOTALS_PAGE}"], details)
    return output_path, stats


# The name runs up to and including its upper-cased surname token: 2014's
# page closes the sentence with a period, 2009's runs straight into the next
# heading ("… išrinkta Dalia GRYBAUSKAITĖ Balsavimo rezultatai …"), and the
# collapsed page text keeps no line break between them.
PRESIDENT_WINNER_PATTERN = re.compile(
    r"Respublikos Prezident[eu] išrinkt(?:as|a)\s+((?:\S+\s+)*?[^\s.]*[A-ZĄČĘĖĮŠŲŪŽ]{2,}[^\s.,;]*)"
)


def build_presidential_results(
    election_id: str,
    tree: str,
    sitemap_path: Path,
    results_dir: Path,
    output_path: Path,
    results_page: str = "rinkimu_diena/rezultatai_isankstiniai2.html",
    votes_pages: tuple[str, ...] = (),
) -> tuple[Path, dict[str, Any]]:
    """`votes_pages` are the nationwide vote tables, one per round in order."""
    entries = load_sitemap_entries(sitemap_path)
    url = f"{tree_root(tree)}/{results_page}"
    text = page_text(fetch_page(results_dir, url))
    match = PRESIDENT_WINNER_PATTERN.search(text)
    elected: dict[str, dict[str, Any]] = {}
    winner_name = normalize_space(match.group(1)) if match else None
    hit = resolve_name(winner_name, entries) if winner_name else None
    if hit is not None and hit.get("vrkCandidateId"):
        elected[hit["vrkCandidateId"]] = _winner_entry("prezidentas", url, "verdict", round=2 if "2" in results_page else 1)
    votes: dict[str, dict[str, Any]] = {}
    unresolved_rows: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []
    votes_urls = [f"{tree_root(tree)}/{page}" for page in votes_pages]
    for round_number, votes_url in enumerate(votes_urls, start=1):
        race = parse_race_table(fetch_page(results_dir, votes_url))
        found = collect_race_votes(votes, race, entries, round_number, votes_url)
        unresolved_rows.extend(found["unresolved"])
        mismatches.extend(found["mismatches"])
    stats = {
        "winnerName": winner_name,
        "winnersResolved": len(elected),
        "unresolved": 0 if elected else 1,
        "candidatesWithVotes": len(votes),
        "voteRowsUnresolved": len(unresolved_rows),
        "voteSumMismatches": len(mismatches),
    }
    details = {"votes": votes, "voteRowsUnresolved": unresolved_rows, "voteSumMismatches": mismatches}
    write_results(output_path, election_id, elected, stats, list(dict.fromkeys([url, *votes_urls])), details)
    return output_path, stats


def build_municipal_results(
    election_id: str,
    tree: str,
    sitemap_path: Path,
    results_dir: Path,
    output_path: Path,
    composition_tree: str | None = None,
    municipality_filter: Any = None,
    annulments: dict[str, dict[str, str]] | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Municipal councils and mayors (2015). The mayor is resolved by name
    within the municipality's mayoral candidates in the sitemap; council
    members come with their ids from the ranking pages.

    `annulments` names municipalities whose published results VRK later
    declared void — `{"47. Šilutės rajono": {"scope": "all", "decision":
    "…"}}` with scope ``all`` (council and mayor) or ``mayor``. Their winners
    stay in the file, flagged `annulled`, and the parse stage writes them
    as not elected: the results page did name them, the decision unmade it,
    and the repeat election's own records carry the seats actually won.
    """
    entries = load_sitemap_entries(sitemap_path)
    annulments = annulments or {}
    by_id = {entry["vrkCandidateId"]: entry for entry in entries if entry.get("vrkCandidateId")}
    has_roles = any(entry.get("roles") for entry in entries)
    walked = municipal_winners(results_dir, tree, composition_tree=composition_tree)
    elected: dict[str, dict[str, Any]] = {}
    votes: dict[str, dict[str, Any]] = {}
    vote_rows_unresolved: list[dict[str, Any]] = []
    vote_mismatches: list[dict[str, Any]] = []
    per_municipality: list[dict[str, Any]] = []
    unresolved_mayors: list[dict[str, Any]] = []
    council_not_in_sitemap: list[dict[str, Any]] = []
    seat_mismatches: list[dict[str, Any]] = []
    composition_checked = composition_agree = composition_missing_total = 0
    for muni in walked["municipalities"]:
        if municipality_filter is not None and not municipality_filter(muni["label"]):
            continue
        mayor_id = None
        annulment = annulments.get(muni["label"])
        mayoral_field = [
            entry for entry in entries
            if (not has_roles or "meras" in (entry.get("roles") or []))
            and _municipality_matches(entry.get("municipality"), muni["label"])
        ]
        if muni["mayor"]:
            hit = resolve_name(muni["mayor"]["name"], mayoral_field)
            if hit is None:
                # Fall back to the ranking pages' own marker when it is unique.
                marker_ids = [vrk_id for vrk_id in muni["mayorElectIdsFromRankings"] if vrk_id in by_id]
                if len(set(marker_ids)) == 1:
                    hit = by_id[marker_ids[0]]
            if hit is not None and hit.get("vrkCandidateId"):
                mayor_id = hit["vrkCandidateId"]
                elected[mayor_id] = _winner_entry(
                    "meras", muni["mayor"]["sourceUrl"], muni["mayor"]["method"], round=muni["mayor"]["round"], municipality=muni["label"]
                )
                if annulment:
                    elected[mayor_id]["annulled"] = annulment["decision"]
            else:
                unresolved_mayors.append({"municipality": muni["label"], "mayorName": muni["mayor"]["name"]})
        council_ids: list[str] = []
        council_candidates = [
            entry for entry in entries
            if "tarybos-narys" in (entry.get("roles") or []) and _municipality_matches(entry.get("municipality"), muni["label"])
        ]
        for member in muni["council"]:
            vrk_id = member["vrkCandidateId"]
            resolved_by = "id"
            if vrk_id not in by_id:
                # A candidate who also stood for mayor holds two VRK ids; the
                # listings (and so the sitemap) use one, the ranking pages the
                # other. Resolve by name within the municipality's council
                # candidates, on the same list.
                same_list = [
                    entry for entry in council_candidates
                    if normalize_person_name((entry.get("councilCandidacy") or {}).get("partyList") or "")
                    == normalize_person_name(member["listName"])
                ]
                same_position = [
                    entry for entry in same_list
                    if (entry.get("councilCandidacy") or {}).get("listPosition") == member.get("preElectionPosition")
                ]
                hit = (
                    resolve_name(member["name"], same_position)
                    or resolve_name(member["name"], same_list)
                    or resolve_name(member["name"], council_candidates)
                )
                if hit is None or not hit.get("vrkCandidateId"):
                    council_not_in_sitemap.append({"municipality": muni["label"], **member})
                    continue
                vrk_id = hit["vrkCandidateId"]
                resolved_by = "name-and-list"
            council_ids.append(vrk_id)
            existing = elected.get(vrk_id)
            if existing and existing["seat"] == "meras":
                # Cannot happen by construction (the mayor-elect is skipped
                # in the rankings) but keep the mayoral seat if it did.
                continue
            if member.get("selfNominated"):
                entry = _winner_entry(
                    "tarybos-narys", member["sourceUrl"], "self-nominated", municipality=muni["label"]
                )
            else:
                entry = _winner_entry(
                    "tarybos-narys", member["sourceUrl"], "list-ranking", municipality=muni["label"], listName=member["listName"], rank=member["rank"]
                )
            if resolved_by != "id":
                entry["resolvedBy"] = resolved_by
                entry["vrkCandidateIdOnResultsPage"] = member["vrkCandidateId"]
            if annulment and annulment.get("scope") == "all":
                entry["annulled"] = annulment["decision"]
            elected[vrk_id] = entry
        # Preference votes for the whole field, winners and losers alike
        # (issue #99): every ranking row carries an anketa id, so the join is
        # by id; a dual mayor-and-council candidate's ranking id can be their
        # *other* VRK id, resolved the same way the council seats are.
        for list_info in muni["lists"]:
            for row in list_info.get("rankingRows", []):
                vrk_id = row["vrkCandidateId"]
                if vrk_id not in by_id:
                    same_list = [
                        entry for entry in council_candidates
                        if normalize_person_name((entry.get("councilCandidacy") or {}).get("partyList") or "")
                        == normalize_person_name(list_info["listName"])
                    ]
                    same_position = [
                        entry for entry in same_list
                        if (entry.get("councilCandidacy") or {}).get("listPosition") == row.get("preElectionPosition")
                    ]
                    hit = (
                        resolve_name(row["name"], same_position)
                        or resolve_name(row["name"], same_list)
                        or resolve_name(row["name"], council_candidates)
                    )
                    if hit is None or not hit.get("vrkCandidateId"):
                        vote_rows_unresolved.append(
                            {"municipality": muni["label"], "listName": list_info["listName"], **{k: row[k] for k in ("name", "rank", "vrkCandidateId")}}
                        )
                        continue
                    vrk_id = hit["vrkCandidateId"]
                votes.setdefault(vrk_id, {}).update(
                    porinkiminisNumerisSarase=row["rank"],
                    pirmumoBalsai=row.get("preferenceVotes"),
                    pirmumoBalsuSaltinis=list_info["rankingUrl"],
                    sarasoBalsai=list_info["votes"],
                    sarasoRezultatuSaltinis=muni["sourceUrl"],
                )
        # A self-nominated individual (2011) stood on the ballot beside the
        # lists: a whole vote, not a preference. They have no place, as they
        # competed with lists; the page's share is of all who voted, so the
        # share of valid ballots is computed.
        for individual in muni["individuals"]:
            if individual["vrkCandidateId"] not in by_id:
                vote_rows_unresolved.append(
                    {"municipality": muni["label"], **{k: individual[k] for k in ("name", "vrkCandidateId")}}
                )
                continue
            share = round(100 * individual["votes"] / muni["votesTotal"], 2)
            votes.setdefault(individual["vrkCandidateId"], {})["vienmandate"] = [
                _round_entry({**individual, "percentValid": share, "vieta": None}, 1, muni["sourceUrl"])
            ]
        ballots = sum(row["votes"] for row in [*muni["lists"], *muni["individuals"]])
        if muni["votesTotal"] is not None and ballots != muni["votesTotal"]:
            vote_mismatches.append({"expected": muni["votesTotal"], "found": ballots, "sourceUrl": muni["sourceUrl"]})
        for mayoral_round in muni["mayoralRounds"]:
            found = collect_race_votes(
                votes, mayoral_round["race"], mayoral_field, mayoral_round["round"], mayoral_round["sourceUrl"]
            )
            vote_rows_unresolved.extend({"municipality": muni["label"], **row} for row in found["unresolved"])
            vote_mismatches.extend(found["mismatches"])
        derived_total = len(council_ids) + (1 if mayor_id else 0)
        # The mayor's seat is on top of the list mandates only where a mayor
        # was elected at all — the page then carries a mayoral field. 2011
        # elected none, and its mandate total is the whole council.
        mayoral_seat = 1 if (muni["mayor"] or muni["mayoralField"]) else 0
        expected_total = (muni["listMandatesTotal"] + mayoral_seat) if muni["listMandatesTotal"] is not None else None
        short_lists = [lst for lst in muni["lists"] if lst["electedShort"]]
        muni_stats = {
            "municipality": muni["label"],
            "mayorResolved": mayor_id is not None,
            "mayorRound": (muni["mayor"] or {}).get("round"),
            "councilElected": len(council_ids),
            "listMandatesTotal": muni["listMandatesTotal"],
            "derivedTotal": derived_total,
            "expectedTotal": expected_total,
            "listsShort": [(lst["listName"], lst["electedShort"]) for lst in short_lists],
        }
        if expected_total is not None and derived_total != expected_total:
            seat_mismatches.append(muni_stats)
        comp = muni.get("composition")
        if comp and comp["memberIds"]:
            # The composition page links both the seated members and the
            # early-terminated ones by anketa id; a derived winner must be in
            # one of the two, under either of the ids a dual candidate holds.
            composition_checked += 1
            derived_ids: list[tuple[str, ...]] = []
            for vrk_id in council_ids:
                entry = elected.get(vrk_id) or {}
                derived_ids.append(tuple(x for x in (vrk_id, entry.get("vrkCandidateIdOnResultsPage")) if x))
            if mayor_id:
                derived_ids.append(tuple(x for x in (mayor_id, *muni["mayorElectIdsFromRankings"]) if x))
            comp_ids = set(comp["memberIds"])
            # The composition page can link a person under yet another VRK
            # id (Telšiai's mayor holds three), so a name match — surname
            # first there, given name first in the sitemap — backs the ids.
            comp_names = {_name_tokens(name) for name in comp["memberNames"]}
            missing = set()
            for ids in derived_ids:
                if any(x in comp_ids for x in ids):
                    continue
                entry_name = (by_id.get(ids[0]) or {}).get("candidateName", "")
                if _name_tokens(entry_name) in comp_names:
                    continue
                missing.add(ids[0])
            muni_stats["compositionMandates"] = comp["mandates"]
            muni_stats["compositionMembers"] = len(comp["memberIds"])
            muni_stats["derivedNotInComposition"] = len(missing)
            composition_missing_total += len(missing)
            if not missing:
                composition_agree += 1
        per_municipality.append(muni_stats)
    stats = {
        "municipalities": len(per_municipality),
        "roundTwoPages": walked["roundTwoPages"],
        "mayorsResolved": sum(1 for m in per_municipality if m["mayorResolved"]),
        "mayorsUnresolved": len(unresolved_mayors),
        "mayorsDecidedInRoundTwo": sum(1 for m in per_municipality if m["mayorRound"] == 2),
        "councilMembers": sum(m["councilElected"] for m in per_municipality),
        "councilNotInSitemap": len(council_not_in_sitemap),
        "councilResolvedByNameAndList": sum(1 for e in elected.values() if e.get("resolvedBy") == "name-and-list"),
        "councilSelfNominated": sum(1 for e in elected.values() if e.get("method") == "self-nominated"),
        "seatCountMismatches": len(seat_mismatches),
        "compositionPagesChecked": composition_checked,
        "compositionFullyContainsDerived": composition_agree,
        "derivedNotInComposition": composition_missing_total,
        "seats": count_stats(elected),
        "annulledWinners": sum(1 for e in elected.values() if e.get("annulled")),
        "candidatesWithVotes": len(votes),
        "voteRowsUnresolved": len(vote_rows_unresolved),
        "voteSumMismatches": len(vote_mismatches),
    }
    details = {
        "annulments": annulments,
        "perMunicipality": per_municipality,
        "unresolvedMayors": unresolved_mayors,
        "councilNotInSitemap": council_not_in_sitemap,
        "seatCountMismatches": seat_mismatches,
        "votes": votes,
        "voteRowsUnresolved": vote_rows_unresolved,
        "voteSumMismatches": vote_mismatches,
    }
    sources = [muni["sourceUrl"] for muni in walked["municipalities"]]
    write_results(output_path, election_id, elected, stats, sources, details)
    return output_path, stats


# ---------------------------------------------------------------------------
# Municipal councils, 2007: the mandates page
# ---------------------------------------------------------------------------

MUNICIPAL_2007_INDEX_PAGE = "balsu_uz_partijas_skaiciavimas/rinkimu_apygardos.html"
MUNICIPAL_2007_COMPOSITION_INDEX_PAGE = "lt/savivaldybes.html"
MUNICIPAL_2007_DISTRICT_PATTERN = re.compile(r"rapgpl_(\d+)\.html$")
MUNICIPAL_2007_LIST_PATTERN = re.compile(r"rapg_kand(\d+)_(\d+)\.html$")
MANDATES_PAGE_PATTERN = re.compile(r"kand_mand_rapyg(\d+)\.html$")


def parse_municipality_results_page_2007(html: str, url: str) -> dict[str, Any]:
    """The lists' mandate counts, the table's "Iš viso" total and the
    mandates-page link of one 2007 municipality results page."""
    soup = BeautifulSoup(html, "lxml")
    lists: list[dict[str, Any]] = []
    results_table = None
    for anchor in soup.find_all("a", href=True):
        match = MUNICIPAL_2007_LIST_PATTERN.search(anchor["href"])
        if match is None:
            continue
        tr = anchor.find_parent("tr")
        if tr is None:
            continue
        if results_table is None:
            results_table = tr.find_parent("table")
        cells = [normalize_space(td.get_text(" ", strip=True)) for td in tr.find_all("td")]
        lists.append(
            {
                "listNumber": _int_cell(cells[0]),
                "listName": normalize_space(anchor.get_text(" ", strip=True)),
                "listId": match.group(2),
                "rankingUrl": resolve_url(anchor["href"], url),
                "mandates": _row_mandates(cells),
                "votes": int(cells[_first_count(cells) + 2]),
            }
        )
    mandates_total = None
    if results_table is not None:
        # The 2007 total row is <th> cells, the first of them blank.
        for tr in results_table.find_all("tr"):
            cells = [normalize_space(cell.get_text(" ", strip=True)) for cell in tr.find_all(["td", "th"])]
            cells = [cell for cell in cells if cell]
            if cells and cells[0].lower().startswith("iš viso"):
                mandates_total = _row_mandates(cells)
                break
    mandates_page = None
    for page_url, _, _ in find_links(html, url, MANDATES_PAGE_PATTERN):
        mandates_page = page_url
        break
    return {"lists": lists, "listMandatesTotal": mandates_total, "mandatesPageUrl": mandates_page}


def parse_mandates_page_2007(html: str) -> list[dict[str, Any]]:
    """The winners of one municipality: surname-first name, list, and
    post-election number on the list, each with VRK's candidate id from
    the anketa link."""
    soup = BeautifulSoup(html, "lxml")
    winners: list[dict[str, Any]] = []
    for anchor in soup.find_all("a", href=True):
        match = ANKETA_ID_PATTERN.search(anchor["href"])
        if match is None:
            continue
        tr = anchor.find_parent("tr")
        cells = [normalize_space(td.get_text(" ", strip=True)) for td in tr.find_all("td")] if tr else []
        rank = cells[-1] if cells else ""
        winners.append(
            {
                "vrkCandidateId": match.group(1),
                "name": normalize_space(anchor.get_text(" ", strip=True)),
                "listName": cells[1] if len(cells) > 2 else None,
                "rank": int(rank) if rank.isdigit() else None,
            }
        )
    return winners


def parse_list_page_2007(html: str) -> list[dict[str, Any]]:
    """One list of one 2007 municipality in its final order: final place,
    surname-first name with the anketa link, preference votes, place on the
    ballot."""
    rows: list[dict[str, Any]] = []
    for anchor in BeautifulSoup(html, "lxml").find_all("a", href=ANKETA_ID_PATTERN):
        cells = _row_texts(anchor.find_parent("tr"))
        rows.append(
            {
                "vrkCandidateId": ANKETA_ID_PATTERN.search(anchor["href"]).group(1),
                "name": normalize_space(anchor.get_text(" ", strip=True)),
                "rank": _int_cell(cells[0]),
                "preferenceVotes": _int_cell(cells[2]),
                "listPosition": _int_cell(cells[3]),
            }
        )
    return rows


def build_municipal_mandates_results(
    election_id: str,
    tree: str,
    sitemap_path: Path,
    results_dir: Path,
    output_path: Path,
) -> tuple[Path, dict[str, Any]]:
    """Municipal councils from VRK's per-municipality "Mandatus gavę
    kandidatai" pages (2007). Every winner is on the page with an anketa
    link, so the join is by id; the results table's mandate total and the
    composition page's mandate count are the cross-checks."""
    entries = load_sitemap_entries(sitemap_path)
    by_id = {entry["vrkCandidateId"]: entry for entry in entries if entry.get("vrkCandidateId")}
    index_url = f"{tree_root(tree)}/{MUNICIPAL_2007_INDEX_PAGE}"
    index_html = fetch_page(results_dir, index_url)
    composition_index_url = f"{tree_root(tree)}/{MUNICIPAL_2007_COMPOSITION_INDEX_PAGE}"
    composition_by_id: dict[str, str] = {}
    composition_index_html = fetch_optional_page(results_dir, composition_index_url)
    if composition_index_html is not None:
        for url, _, match in find_links(composition_index_html, composition_index_url, COMPOSITION_PATTERN):
            composition_by_id[match.group(1)] = url

    elected: dict[str, dict[str, Any]] = {}
    per_municipality: list[dict[str, Any]] = []
    council_not_in_sitemap: list[dict[str, Any]] = []
    seat_mismatches: list[dict[str, Any]] = []
    municipality_mismatches: list[dict[str, Any]] = []
    sources: list[str] = []
    votes: dict[str, dict[str, Any]] = {}
    lists_without_candidates: list[dict[str, Any]] = []
    list_page_mismatches: list[dict[str, Any]] = []
    by_municipality: dict[Any, list[dict[str, Any]]] = {}
    for entry in entries:
        by_municipality.setdefault(entry.get("municipality"), []).append(entry)
    for page_url, label, match in find_links(index_html, index_url, MUNICIPAL_2007_DISTRICT_PATTERN):
        district_id = match.group(1)
        parsed = parse_municipality_results_page_2007(fetch_page(results_dir, page_url), page_url)
        winners: list[dict[str, Any]] = []
        if parsed["mandatesPageUrl"]:
            winners = parse_mandates_page_2007(fetch_page(results_dir, parsed["mandatesPageUrl"]))
            sources.append(parsed["mandatesPageUrl"])
        resolved = 0
        for winner in winners:
            vrk_id = winner["vrkCandidateId"]
            entry = by_id.get(vrk_id)
            if entry is None:
                council_not_in_sitemap.append({"municipality": label, **winner})
                continue
            # The id is VRK's own, so the join is exact; the municipality
            # the sitemap places the candidate in should still be this one.
            if not _municipality_matches(entry.get("municipality"), label):
                municipality_mismatches.append({"municipality": label, "sitemapMunicipality": entry.get("municipality"), **winner})
            resolved += 1
            elected[vrk_id] = _winner_entry(
                "tarybos-narys",
                parsed["mandatesPageUrl"],
                "mandates-page",
                municipality=label,
                listName=winner["listName"],
                rank=winner["rank"],
            )
        # Each list's own votes, by the municipality and the list's number.
        in_municipality = [
            entry
            for name, group in by_municipality.items()
            if _municipality_matches(name, label)
            for entry in group
        ]
        for list_info in parsed["lists"]:
            on_list = [
                entry["vrkCandidateId"]
                for entry in in_municipality
                if (entry.get("councilCandidacy") or {}).get("listNumber") == list_info["listNumber"]
            ]
            if not on_list:
                lists_without_candidates.append({"municipality": label, **list_info})
            for vrk_id in on_list:
                votes.setdefault(vrk_id, {}).update(
                    sarasoBalsai=list_info["votes"], sarasoRezultatuSaltinis=page_url
                )
            on_page = set()
            for row in parse_list_page_2007(fetch_page(results_dir, list_info["rankingUrl"])):
                on_page.add(row["vrkCandidateId"])
                votes.setdefault(row["vrkCandidateId"], {}).update(
                    porinkiminisNumerisSarase=row["rank"],
                    pirmumoBalsai=row["preferenceVotes"],
                    pirmumoBalsuSaltinis=list_info["rankingUrl"],
                )
            if on_page != set(on_list):
                list_page_mismatches.append(
                    {"municipality": label, "listName": list_info["listName"], "sourceUrl": list_info["rankingUrl"],
                     "onlyOnPage": sorted(on_page - set(on_list)), "onlyInSitemap": sorted(set(on_list) - on_page)}
                )
        list_mandates_sum = sum(lst["mandates"] or 0 for lst in parsed["lists"])
        muni_stats: dict[str, Any] = {
            "municipality": label,
            "resultDistrictId": district_id,
            "winnersOnPage": len(winners),
            "councilElected": resolved,
            "listMandatesTotal": parsed["listMandatesTotal"],
            "listMandatesSum": list_mandates_sum,
            "lists": len(parsed["lists"]),
        }
        if parsed["listMandatesTotal"] is None or len(winners) != parsed["listMandatesTotal"] or list_mandates_sum != parsed["listMandatesTotal"]:
            seat_mismatches.append(muni_stats)
        composition_url = composition_by_id.get(district_id)
        if composition_url:
            comp = parse_composition_page(fetch_page(results_dir, composition_url))
            muni_stats["compositionMandates"] = comp["mandates"]
            muni_stats["compositionMembers"] = len(comp["members"])
            # The 2010 snapshot seats replacements; the winners it still
            # lists are a floor, its mandate count the whole council.
            muni_stats["winnersStillSeated"] = sum(1 for w in winners if w["vrkCandidateId"] in {m["vrkCandidateId"] for m in comp["members"]})
        per_municipality.append(muni_stats)
    stats = {
        "municipalities": len(per_municipality),
        "councilMembers": len(elected),
        "winnersOnPages": sum(m["winnersOnPage"] for m in per_municipality),
        "councilNotInSitemap": len(council_not_in_sitemap),
        "municipalityMismatches": len(municipality_mismatches),
        "seatCountMismatches": len(seat_mismatches),
        "compositionPagesChecked": sum(1 for m in per_municipality if "compositionMandates" in m),
        "compositionMandateMismatches": sum(
            1 for m in per_municipality if "compositionMandates" in m and m["compositionMandates"] != m["listMandatesTotal"]
        ),
        "seats": count_stats(elected),
        "candidatesWithVotes": sum(1 for v in votes.values() if v.get("pirmumoBalsai") is not None),
        "candidatesWithListVotes": sum(1 for v in votes.values() if "sarasoBalsai" in v),
        "candidatesWithoutListVotes": len(set(by_id) - set(votes)),
        "listsWithoutCandidates": len(lists_without_candidates),
        "listPageMismatches": len(list_page_mismatches),
    }
    details = {
        "votes": votes,
        "listsWithoutCandidates": lists_without_candidates,
        "listPageMismatches": list_page_mismatches,
        "perMunicipality": per_municipality,
        "councilNotInSitemap": council_not_in_sitemap,
        "municipalityMismatches": municipality_mismatches,
        "seatCountMismatches": seat_mismatches,
    }
    write_results(output_path, election_id, elected, stats, sources, details)
    return output_path, stats


def _name_tokens(name: str) -> tuple[str, ...]:
    return tuple(sorted(normalize_person_name(re.sub(r"\((?:MERAS|MERĖ)\)", "", name or "")).split()))


def _municipality_matches(sitemap_municipality: Any, results_label: str) -> bool:
    """'Akmenės rajono savivaldybė' (sitemap) vs '1. Akmenės rajono' (results)."""
    if not sitemap_municipality:
        return True
    left = normalize_person_name(re.sub(r"^\d+\.\s*", "", results_label))
    right = normalize_person_name(str(sitemap_municipality))
    return left in right or right in left


# ---------------------------------------------------------------------------
# Votes only: the elections from 2016 on (issue #232)
# ---------------------------------------------------------------------------
#
# The candidate pages of these years name the winners, so the results trees
# add votes and nothing else. Every row is keyed by the same `rkndId` the
# candidate's page is, so nothing is joined by name.
#
# One round of one election is one folder, `rinkimai/<vr>/<round>/<rt_id>/
# rezultatai/`. The files read from it:
#
# - `rezultataiVienmVrt.json`: the races of the round (`rpg_id`) with their
#   valid ballots (`galiojanciu`) and precincts counted. A row without an
#   `rpg_id` is the total.
# - `mobRezultVrt.json`: every candidate's votes, `tipas` "V" for a
#   single-winner race and "D" for a list. Several first rounds have no "V"
#   rows, and there each race has a file of its own.
# - `rezultataiDaugmVrt.json`: the lists' totals, and `lt/rezultatai(Ep)Daugm
#   PartPirmVrt_rorgId-<list>.html`: one list's preference votes.
# - In the council elections of 2019 and 2023, one page per municipality with
#   its lists' totals and the mayors' first round (the JSON has neither by
#   municipality), and `lt/rezultataiSavPartPirmBalsaiApg_rpgId-<municipality>
#   _rorgId-<list>.html`: one list's preference votes.
#
# `rpg.json` beside them holds the phone numbers and e-mails of the election
# staff and is never fetched.
#
# Three things that look like votes and are not: `proc_taip` is a share of
# everyone who came to vote, not of the valid ballots; "Reitingo balai" are
# points; and a presidential row's `detalizacija` repeats the national total by
# municipality, so only the row itself counts.

RKND_ID_PATTERN = re.compile(r"rkndId-(\d+)")


def rknd_id(url: Any) -> str | None:
    """VRK's candidate id since 2016, from a candidate page's address."""
    match = RKND_ID_PATTERN.search(str(url or ""))
    return match.group(1) if match else None


@lru_cache(maxsize=4)
def _read_votes(path: str, _version: tuple[int, ...]) -> dict[str, dict[str, Any]]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not payload.get(VOTES_ONLY_KEY):
        raise ValueError(f"{path}: not a votes-only results file")
    return payload["details"]["votes"]


def load_votes(results_path: Path) -> dict[str, dict[str, Any]]:
    """The votes of a votes-only results file by `rkndId`; empty without the
    file. Read once per version of the file: every candidate asks. The path is
    opened as given, not resolved: `scripts/fixture_record_hashes.py` notes
    what a parse reads by its path in the checkout."""
    try:
        stat = results_path.stat()
    except FileNotFoundError:
        return {}
    return _read_votes(str(results_path), (stat.st_dev, stat.st_ino, stat.st_mtime_ns))


def votes_for_candidate(election_id: str, candidate_source_url: Any) -> dict[str, Any] | None:
    """One candidate's votes from `sitemaps/<election-id>.results.json`."""
    candidate = rknd_id(candidate_source_url)
    if candidate is None:
        return None
    return load_votes(Path("sitemaps") / f"{election_id}.results.json").get(candidate)


class ResultsRound(NamedTuple):
    """One round's results folder. `race_file` is the stem of the files that
    hold one race each, read where `mobRezultVrt.json` has no "V" rows."""

    number: int
    folder: str
    race_file: str = "rezultataiVienmRpg"

    def url(self, name: str) -> str:
        return f"{STATIC_BASE}rinkimai/{self.folder}/rezultatai/{name}"


class VotesOnlyElection(NamedTuple):
    rounds: tuple[ResultsRound, ...]
    #: Whether the ballot had single-winner races.
    races: bool = True
    #: The stem of one list's preference page; None where there were no lists.
    list_page: str | None = None
    #: The stem of one municipality's page, where councils were elected.
    municipality_page: str | None = None


def _rounds(*folders: str) -> tuple[ResultsRound, ...]:
    return tuple(ResultsRound(int(folder.split("/")[1]), folder) for folder in folders)


_SEIMO_LIST_PAGE = "rezultataiDaugmPartPirmVrt"
_EP_LIST_PAGE = "rezultataiEpDaugmPartPirmVrt"
_COUNCIL_LIST_PAGE = "rezultataiSavPartPirmBalsaiApg"

#: The folders are `rinkimai/rt.json`'s `dir` and `rt_id`. (`rt_no` in the same
#: file is not the folder.)
VOTES_ONLY_ELECTIONS: dict[str, VotesOnlyElection] = {
    "2016-seimo": VotesOnlyElection(
        (
            # `rezultataiVienmRpg<id>.json` in this first-round folder holds
            # the *second* round, and nothing in the file says so.
            ResultsRound(1, "102/1/1304", race_file="mobRezultRpg"),
            ResultsRound(2, "102/2/1306"),
        ),
        list_page=_SEIMO_LIST_PAGE,
    ),
    "2017-balandzio-23-meru": VotesOnlyElection(_rounds("748/1/1350", "748/2/1348")),
    "2017-balandzio-23-seimo-anyksciai-panevezys": VotesOnlyElection(_rounds("748/1/1386", "748/2/1384")),
    "2017-rugsejo-10-marijampoles-mero": VotesOnlyElection(_rounds("784/1/1426", "784/2/1424")),
    "2018-rugsejo-16-seimo-zanavykai": VotesOnlyElection(_rounds("826/1/1466", "826/2/1464")),
    "2019-kovo-3-savivaldybiu-tarybu": VotesOnlyElection(
        _rounds("864/1/1506", "864/2/1504"),
        list_page=_COUNCIL_LIST_PAGE,
        municipality_page="rezultataiTarNariaiMeraiSavivaldybeje",
    ),
    "2019-prezidento": VotesOnlyElection(_rounds("904/1/1546", "904/2/1544")),
    # The EP vote of 2019 was held with the presidential runoff, hence the "2".
    "2019-ep": VotesOnlyElection((ResultsRound(1, "904/2/1548"),), races=False, list_page=_EP_LIST_PAGE),
    "2019-rugsejo-8-seimo": VotesOnlyElection(_rounds("1066/1/1710", "1066/2/1708")),
    "2020-seimo": VotesOnlyElection(_rounds("1104/1/1746", "1104/2/1744"), list_page=_SEIMO_LIST_PAGE),
    "2021-balandzio-11-radviliskio-mero": VotesOnlyElection(_rounds("1144/1/1792", "1144/2/1790")),
    "2021-spalio-10-meru": VotesOnlyElection(_rounds("1184/1/1830", "1184/2/1828")),
    "2023-kovo-5-savivaldybiu-tarybu-ir-meru": VotesOnlyElection(
        _rounds("1304/1/1922", "1304/2/1920"),
        list_page=_COUNCIL_LIST_PAGE,
        municipality_page="rezultataiSavTarNariaiMeraiSavivaldybeje",
    ),
    # Decided in the first round: the second has no folder.
    "2023-geguzes-7-visagino-mero": VotesOnlyElection(_rounds("1344/1/1946")),
    "2023-rugsejo-3-seimo-raseiniai-kedainiai": VotesOnlyElection(_rounds("1384/1/1986", "1384/2/1984")),
    "2023-spalio-8-kupiskio-mero": VotesOnlyElection(_rounds("1426/1/2030", "1426/2/2028")),
    "2024-prezidento": VotesOnlyElection(_rounds("1504/1/2070", "1504/2/2068")),
    "2024-ep": VotesOnlyElection(_rounds("1546/1/2146"), races=False, list_page=_EP_LIST_PAGE),
    "2024-seimo": VotesOnlyElection(_rounds("1544/1/2150", "1544/2/2148"), list_page=_SEIMO_LIST_PAGE),
    "2025-kovo-16-meru": VotesOnlyElection(_rounds("1586/1/2186", "1586/2/2184")),
}


class VoteCollection:
    """What the page readers of one election found, by `rkndId`."""

    def __init__(self, results_dir: Path) -> None:
        self.results_dir = results_dir
        self.votes: dict[str, dict[str, Any]] = {}
        self.sources: list[str] = []
        self.races = 0
        self.lists = 0
        #: Races in which no precinct reported: their zeros are not votes.
        self.not_held: list[dict[str, Any]] = []
        #: Where VRK's own figures disagree with one another. Both are kept as
        #: printed: in four first-round races of 2016 the candidates' votes are
        #: up to 21 off the valid ballots on VRK's HTML pages too.
        self.mismatches: list[dict[str, Any]] = []

    def page(self, url: str) -> str:
        text = fetch_page(self.results_dir, url)
        self.sources.append(url)
        return text

    def data(self, url: str) -> Any:
        return json.loads(self.page(url))["data"]

    def check(self, what: str, expected: Any, found: Any, url: str) -> None:
        if expected != found:
            self.mismatches.append({"what": what, "expected": expected, "found": found, "source": url})

    def add_race(self, round_number: int, rows: list[dict[str, Any]], valid_ballots: int, url: str) -> None:
        """One single-winner race of one round. `rows` carry `id`,
        `balsadezese`, `pastu`, `isViso` and the printed `procentai` or None."""
        self.races += 1
        totals = [row["isViso"] for row in rows]
        self.check("race-votes-vs-valid-ballots", valid_ballots, sum(totals), url)
        for row in rows:
            share = row["procentai"]
            if share is None and valid_ballots:
                share = round(100 * row["isViso"] / valid_ballots, 2)
            candidate = self.votes.setdefault(row["id"], {})
            candidate.setdefault("vienmandate", []).append(
                {
                    "turas": round_number,
                    "balsadezese": row["balsadezese"],
                    "pastu": row["pastu"],
                    "isViso": row["isViso"],
                    "procentai": share,
                    # Competition ranking: a tie shares a place.
                    "vieta": 1 + sum(total > row["isViso"] for total in totals),
                    "saltinis": url,
                }
            )

    def add_list(
        self,
        rows: list[dict[str, Any]],
        printed_sum: int | None,
        list_votes: int,
        url: str,
        list_url: str,
    ) -> None:
        """One list: its candidates' preference votes and its own total."""
        self.lists += 1
        if printed_sum is not None:
            self.check("preference-votes-vs-printed-sum", printed_sum, sum(row["votes"] or 0 for row in rows), url)
        for row in rows:
            if (row["votes"] or 0) > list_votes:
                self.check("preference-votes-over-list-total", list_votes, row["votes"], url)
            self.votes.setdefault(row["id"], {}).update(
                pirmumoBalsai=row["votes"],
                pirmumoBalsuSaltinis=url,
                sarasoBalsai=list_votes,
                sarasoRezultatuSaltinis=list_url,
            )


def _count(value: Any) -> int:
    """A count as the JSON files print it: digits in a string. Anything else
    raises, because a missing count is not a zero."""
    return int(str(value))


def _share(value: Any) -> float | None:
    """`"44.3"`, `".94"`, or None where the file does not print the share."""
    return None if value in (None, "") else float(value)


def _race_of(row: dict[str, Any]) -> str | None:
    """The race (`rpg_id`) of a `mobRezultVrt.json` row. A president's row has
    none: the race is the country, and its `detalizacija` lists municipalities."""
    if row.get("rpg_id"):
        return str(row["rpg_id"])
    parts = row.get("detalizacija") or []
    return str(parts[0]["rpg_id"]) if len(parts) == 1 else None


def _mob_rows(data: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "id": str(row["id"]),
            "race": _race_of(row),
            "balsadezese": _count(row["balsadezeje_taip"]),
            "pastu": _count(row["pastu_taip"]),
            "isViso": _count(row["viso_taip"]),
            "procentai": _share(row.get("proc_galiojanciu_taip")),
        }
        for row in data
        if row.get("tipas") == "V"
    ]


def _race_rows(data: dict[str, Any], race: str) -> list[dict[str, Any]]:
    """`rezultataiVienmRpg<id>.json`; its last row, without an id, is the sum."""
    return [
        {
            "id": str(row["rknd_id"]),
            "race": race,
            "balsadezese": _count(row["balsadezese"]),
            "pastu": _count(row["pastu"]),
            "isViso": _count(row["is_viso"]),
            "procentai": _share(row.get("proc_nuo_gal_biul")),
        }
        for row in data["balsai"]
        if row.get("rknd_id")
    ]


def read_races(collection: VoteCollection, results_round: ResultsRound) -> None:
    """The single-winner races of one round."""
    overview = collection.data(results_round.url("rezultataiVienmVrt.json"))
    ballots = {str(row["rpg_id"]): row for row in overview["biuleteniai"] if row.get("rpg_id")}
    common_url = results_round.url("mobRezultVrt.json")
    rows = [(row, common_url) for row in _mob_rows(collection.data(common_url))]
    if not rows:
        for race in ballots:
            url = results_round.url(f"{results_round.race_file}{race}.json")
            data = collection.data(url)
            found = _mob_rows(data) if isinstance(data, list) else _race_rows(data, race)
            rows += [(row, url) for row in found]
    by_race: dict[str | None, list[tuple[dict[str, Any], str]]] = {}
    for row, url in rows:
        by_race.setdefault(row["race"], []).append((row, url))
    # A president's race is the country: its ballots are the overview's total.
    ballots_of = {None: overview["bendraInfo"]} if None in by_race else ballots
    if set(by_race) != set(ballots_of):
        raise ValueError(
            f"{results_round.folder}: races with votes {sorted(map(str, by_race))}"
            f" are not the races of the round {sorted(map(str, ballots_of))}"
        )
    for race, entries in by_race.items():
        total = ballots_of[race]
        url = entries[0][1]
        valid = _count(total["galiojanciu"])
        if str(total.get("apylinkiu_pateike_sk", "")) == "0" and valid == 0:
            collection.not_held.append(
                {
                    "race": race,
                    "turas": results_round.number,
                    "candidates": sorted(row["id"] for row, _ in entries),
                    "source": url,
                }
            )
            continue
        candidates = [row for row, _ in entries]
        if race and url == common_url and sum(row["isViso"] for row in candidates) != valid:
            # The file of all races was not always written last: in the 2016
            # runoff it gives one winner a vote more than the race's own file,
            # and only the latter adds up to the ballots.
            own_url = results_round.url(f"{results_round.race_file}{race}.json")
            own = _race_rows(collection.data(own_url), race)
            if sum(row["isViso"] for row in own) == valid:
                candidates, url = own, own_url
        collection.add_race(results_round.number, candidates, valid, url)


def parse_preference_votes_page(html: str) -> tuple[list[dict[str, Any]], int | None]:
    """One list's page: (`{id, votes}` per candidate, the printed sum or None).

    A candidate VRK struck off after the vote stands last, without a final
    place and with a 0 that is not a count: their votes were voided (302 of
    them in Raseiniai in 2019). Those votes are None.

    The column is found by its heading, "Pirmumo balsai": the points,
    "Reitingo balai", stand beside it and are usually the same number."""
    for table in BeautifulSoup(html, "lxml").find_all("table", class_="partydata"):
        headings = [normalize_space(cell.get_text(" ", strip=True)) for cell in table.find_all("th")]
        if "Pirmumo balsai" in headings:
            break
    else:
        raise ValueError("no preference-votes table")
    column = headings.index("Pirmumo balsai")
    place = next(i for i, heading in enumerate(headings) if heading.startswith("Porinkiminis"))
    rows: list[dict[str, Any]] = []
    printed_sum = None
    for tr in table.find_all("tr"):
        cells = tr.find_all("td")
        if not cells:
            continue
        texts = [normalize_space(cell.get_text(" ", strip=True)) for cell in cells]
        votes = _count(texts[column].replace(" ", ""))
        anchor = tr.find("a", href=RKND_ID_PATTERN)
        if anchor is not None:
            rows.append({"id": rknd_id(anchor["href"]), "votes": votes if texts[place] else None})
        elif any(text.rstrip(":") == "Iš viso" for text in texts):
            printed_sum = votes
        else:
            raise ValueError(f"a preference-votes row names no candidate: {texts}")
    return rows, printed_sum


def read_lists(collection: VoteCollection, results_round: ResultsRound, list_page: str) -> None:
    """The nationwide lists of a Seimas or EP election."""
    list_url = results_round.url("rezultataiDaugmVrt.json")
    lists = collection.data(list_url)["balsai"]
    total = 0
    for row in lists:
        if not row.get("rorg_id"):
            collection.check("list-votes-vs-printed-sum", _count(row["is_viso"]), total, list_url)
            continue
        list_votes = _count(row["is_viso"])
        total += list_votes
        url = results_round.url(f"lt/{list_page}_rorgId-{row['rorg_id']}.html")
        candidates, printed_sum = parse_preference_votes_page(collection.page(url))
        if not candidates:
            raise ValueError(f"{url}: a list without candidates")
        collection.add_list(candidates, printed_sum, list_votes, url, list_url)


COUNCIL_LIST_LINK_PATTERN = re.compile(rf"{_COUNCIL_LIST_PAGE}_rpgId-(\d+)_rorgId-(\d+)\.html")
MAYOR_LINK_PATTERN = re.compile(r"rezultataiVienmKandRpg_rpgId-\d+_rkndId-(\d+)")
LIST_VOTES_LINE_PATTERN = re.compile(r"Sąrašo gauti balsai:\s*(\d+)")


def parse_municipality_votes_page(html: str) -> dict[str, Any]:
    """One municipality's page of 2019 or 2023: its lists' votes, its mayoral
    candidates' first round, and the sum printed under each table."""
    found: dict[str, Any] = {"lists": {}, "listSum": None, "mayors": [], "mayorSum": None}
    for table in BeautifulSoup(html, "lxml").find_all("table", class_="partydata"):
        kind = None
        for tr in table.find_all("tr"):
            texts = [normalize_space(cell.get_text(" ", strip=True)) for cell in tr.find_all("td")]
            list_link = tr.find("a", href=COUNCIL_LIST_LINK_PATTERN)
            mayor_link = tr.find("a", href=MAYOR_LINK_PATTERN)
            if list_link is not None:
                # number, name, links, in the precincts, by post, in all
                kind = "listSum"
                list_id = COUNCIL_LIST_LINK_PATTERN.search(list_link["href"]).group(2)
                if list_id in found["lists"]:
                    raise ValueError(f"list {list_id} stands twice on the municipality's page")
                found["lists"][list_id] = _count(texts[5])
            elif mayor_link is not None:
                # name, nominator, in the precincts, by post, in all, share of
                # valid ballots, share of voters
                kind = "mayorSum"
                found["mayors"].append(
                    {
                        "id": MAYOR_LINK_PATTERN.search(mayor_link["href"]).group(1),
                        "balsadezese": _count(texts[2]),
                        "pastu": _count(texts[3]),
                        "isViso": _count(texts[4]),
                        "procentai": float(texts[5].replace(",", ".")),
                    }
                )
            elif kind and any(text.rstrip(":") == "Iš viso" for text in texts):
                label = next(i for i, text in enumerate(texts) if text.rstrip(":") == "Iš viso")
                found[kind] = _count(texts[label + 3])
    if not found["lists"] or not found["mayors"]:
        raise ValueError("a municipality's page without lists or without mayoral candidates")
    return found


def read_councils(collection: VoteCollection, election: VotesOnlyElection) -> None:
    """The council lists and the mayors' first round, by municipality."""
    first = election.rounds[0]
    overview_url = first.url("rezultataiVienmVrt.json")
    overview = collection.data(overview_url)
    all_lists = 0
    for ballots in overview["biuleteniai"]:
        municipality = ballots.get("rpg_id")
        if not municipality:
            continue
        page_url = first.url(f"lt/{election.municipality_page}_rpgId-{municipality}.html")
        page = parse_municipality_votes_page(collection.page(page_url))
        collection.check("mayor-votes-vs-printed-sum", page["mayorSum"], sum(row["isViso"] for row in page["mayors"]), page_url)
        collection.add_race(1, page["mayors"], _count(ballots["galiojanciu"]), page_url)
        list_votes = page["lists"]
        collection.check("list-votes-vs-printed-sum", page["listSum"], sum(list_votes.values()), page_url)
        all_lists += sum(list_votes.values())
        for list_id, votes in list_votes.items():
            url = first.url(f"lt/{election.list_page}_rpgId-{municipality}_rorgId-{list_id}.html")
            html = collection.page(url)
            candidates, printed_sum = parse_preference_votes_page(html)
            if not candidates:
                raise ValueError(f"{url}: a list without candidates")
            own_total = LIST_VOTES_LINE_PATTERN.search(page_text(html))
            collection.check("list-votes-vs-its-own-page", votes, _count(own_total.group(1)) if own_total else None, url)
            collection.add_list(candidates, printed_sum, votes, url, page_url)
    # The councils' valid ballots are printed for the whole country only.
    collection.check("list-votes-vs-valid-ballots", _count(overview["bendraInfo"]["galiojanciu_d"]), all_lists, overview_url)
    for results_round in election.rounds[1:]:
        read_races(collection, results_round)


def read_election_votes(collection: VoteCollection, election: VotesOnlyElection) -> None:
    """Every race and list of one election."""
    if election.municipality_page:
        read_councils(collection, election)
        return
    if election.races:
        for results_round in election.rounds:
            read_races(collection, results_round)
    if election.list_page:
        read_lists(collection, election.rounds[0], election.list_page)


def build_votes_only_results(
    election_id: str,
    sitemap_path: Path | None = None,
    results_dir: Path | None = None,
    output_path: Path | None = None,
) -> tuple[Path, dict[str, Any]]:
    """`sitemaps/<election-id>.results.json` for an election from 2016 on:
    votes, their shares and places, and no elected status."""
    sitemap_path = sitemap_path or Path("sitemaps") / f"{election_id}.json"
    results_dir = results_dir or Path("samples/results") / election_id
    output_path = output_path or Path("sitemaps") / f"{election_id}.results.json"
    entries = {rknd_id(entry.get("url")): entry for entry in load_sitemap_entries(sitemap_path)}
    if None in entries:
        raise ValueError(f"{sitemap_path}: an entry's address has no rkndId")

    collection = VoteCollection(results_dir)
    read_election_votes(collection, VOTES_ONLY_ELECTIONS[election_id])

    unknown = sorted(set(collection.votes) - set(entries))
    without = [
        {
            "vrkCandidateId": candidate,
            "candidateId": entry.get("candidateId"),
            **({"note": entry["candidateNote"]} if entry.get("candidateNote") else {}),
        }
        for candidate, entry in entries.items()
        if candidate not in collection.votes
    ]
    stats = {
        "candidates": len(entries),
        "races": collection.races,
        "lists": collection.lists,
        "candidatesWithVotes": len(collection.votes),
        "candidatesWithoutVotes": len(without),
        "votesUnresolved": len(unknown),
        "racesNotHeld": len(collection.not_held),
        "mismatches": len(collection.mismatches),
    }
    details: dict[str, Any] = {
        "votes": dict(sorted(collection.votes.items(), key=lambda item: int(item[0]))),
        "withoutVotes": without,
    }
    for key, value in (
        ("votesUnresolved", unknown),
        ("racesNotHeld", collection.not_held),
        ("mismatches", collection.mismatches),
    ):
        if value:
            details[key] = value
    write_results(output_path, election_id, {}, stats, collection.sources, details, votes_only=True)
    return output_path, stats
