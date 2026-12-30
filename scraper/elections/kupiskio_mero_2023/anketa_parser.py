from __future__ import annotations

import errno
from pathlib import Path
import re
from typing import Any

from bs4 import BeautifulSoup, Tag

from scraper.elections.kupiskio_mero_2023.sitemap import ELECTION_ID
from scraper.elections.ep_2019.anketa_parser import (
    parse_office_heading,
    _parse_profile_table,
    _select_profile_table,
)
from scraper.elections.ep_2024.anketa_parser import (
    _find_photo_src,
    _normalize_privaciu_interesu_data,
    _normalize_turto_ir_pajamu_data,
    _parse_kita_html,
    _parse_privaciu_interesu_html,
    _parse_turto_ir_pajamu_html,
    _records_for_question,
)
from scraper.elections.seimo_2020.anketa_parser import (
    _first_scalar_answer,
    _first_table_rows,
    _parse_biografija_html,
    _split_birth_value,
    _split_list_value,
)
from scraper.shared.anketa_tabs import (
    find_main_content_after_tabnav,
    find_row_by_question_number,
    load_candidate_meta,
    normalize_campaigns,
    normalize_kita_data,
    normalize_missing_values,
    normalize_profile_data,
    normalize_table_records,
    normalize_text_value,
    order_dict_keys,
    parse_anketa_table,
    parse_nested_campaign_samples,
    parse_politines_kampanijos_html,
    parse_tabnav,
    row_answer_text,
)
from scraper.shared.anomalies import build_anomaly_event
from scraper.shared.election_results import candidacy_from_elected_note
from scraper.shared.conviction_details import conviction_entries, conviction_records
from scraper.shared.files import write_candidate_record, write_json

DEFAULT_SAMPLES_ROOT = Path("samples/html/2023-spalio-8-kupiskio-mero")
DEFAULT_OUTPUT_ROOT = Path("data/2023-spalio-8-kupiskio-mero")

# The 2023 anketa numbers some questions with a space before the dot
# ("10 . Ar einate ..."), which the shared strict question-number regex does not
# accept. This tolerant pattern repairs those rows after the table is parsed.
LOOSE_QUESTION_NUMBER_PATTERN = re.compile(r"^\s*(\d+(?:\.\d+)*)\s*\.")


# ---------------------------------------------------------------------------
# Anketa
# ---------------------------------------------------------------------------


def _repair_question_numbers(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for row in rows:
        if row.get("questionNumber"):
            continue
        match = LOOSE_QUESTION_NUMBER_PATTERN.match(str(row.get("prompt", "")))
        if match:
            row["questionNumber"] = match.group(1)
    return rows


def _normalize_anketa_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def _answer(question_number: str) -> str | None:
        return normalize_text_value(
            row_answer_text(find_row_by_question_number(rows, question_number))
        )

    return {
        "adresas": _answer("6"),
        "einamos-pareigos": _answer("7"),
        # Unlike the 2024 elections, Q8 asks for a single membership
        # ("Narystė politinėje partijoje, politiniame komitete, asociacijoje")
        # and is answered inline, so the text is kept alongside the record list
        # that the shared shape expects.
        "narystes-politinese-organizacijose": {
            "tekstas": _answer("8"),
            "irasai": normalize_table_records(_records_for_question(rows, "8")),
        },
        "pareiskimai": {
            # Q9-Q14 follow Rinkimų kodekso 76 str., as in the 2024 modules, so
            # the keys are kept identical. There are no further questions: the
            # EP free-movement and presidential eligibility questions have no
            # municipal counterpart.
            "ar-kitos-valstybes-institucijos-narys": _answer("9"),
            "ar-eina-nesuderinamas-pareigas": _answer("10"),
            "ar-bendradarbiavote-su-ssrs-tarnybomis": _answer("11"),
            "ar-nebaigta-teismo-paskirta-bausme": _answer("12"),
            "ar-buvote-pripazintas-kaltu": _answer("13"),
            "ar-veika-dekriminalizuota": _answer("13.5"),
            "ar-buvote-pripazintas-kaltu-uzsienyje": _answer("13.6"),
            "ar-buvote-pripazintas-kaltu-del-politinio-persekiojimo": _answer("13.7"),
            "ar-neteko-mandato-uz-pazeidimus": _answer("14"),
        },
        # 13.1-13.4 appear only when Q13 is answered "Taip".
        "teistumo-detales": {
            # One entry per conviction; empty list when Q13 has no block. The
            # always-null 13.4 free-text aprasas (the table carries the data)
            # is retired with the old null-field skeleton.
            "irasai": conviction_entries(
                _answer("13.1"),
                _answer("13.2"),
                _answer("13.3"),
                conviction_records(rows, "13.4"),
            ),
        },
        # 14.1 appears only when Q14 is answered "Taip".
        "mandato-netekimo-detales": _answer("14.1"),
    }


def parse_anketa_html(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "lxml")

    tabnav = soup.select_one("ul#tabnav")
    profile_table = _select_profile_table(soup, tabnav)
    anketa_table = tabnav.find_next("table") if tabnav is not None else None

    profile = _parse_profile_table(profile_table)
    profile["officeHeading"] = parse_office_heading(soup)
    if not profile.get("photoSrc"):
        profile["photoSrc"] = _find_photo_src(soup)
    tabs = parse_tabnav(tabnav)
    anketa = parse_anketa_table(anketa_table)
    anketa["rows"] = _repair_question_numbers(anketa["rows"])
    anketa["normalized"] = _normalize_anketa_rows(anketa["rows"])

    return {
        "profile": profile,
        "tabs": tabs,
        "anketa": anketa,
        "diagnostics": {
            "tabnavFound": tabnav is not None,
            "profileTableFound": profile_table is not None,
            "anketaTableFound": anketa_table is not None,
        },
    }


# ---------------------------------------------------------------------------
# Biografija
# ---------------------------------------------------------------------------


def _normalize_biografija_data(payload: dict[str, Any]) -> dict[str, Any]:
    rows = payload.get("rows") if isinstance(payload.get("rows"), list) else []
    by_question: dict[str, list[Any]] = {}

    for row in rows:
        if not isinstance(row, dict):
            continue

        question_number = normalize_text_value(row.get("questionNumber"))
        if not question_number:
            continue

        by_question.setdefault(question_number, []).append(row.get("answer"))

    birth_date, birth_place = _split_birth_value(_first_scalar_answer(by_question.get("1", [])))

    # The biography questionnaire keeps the 2020 Seimo numbering (nationality is
    # Q2, so education/work are shifted by one against the 2024 modules).
    return {
        "gimimo-data": birth_date,
        "gimimo-vieta": birth_place,
        "tautybe": _first_scalar_answer(by_question.get("2", [])),
        "issilavinimas": {
            "irasai": normalize_table_records(_first_table_rows(by_question.get("3", []))),
        },
        "mokslo-laipsnis": _first_scalar_answer(by_question.get("3.1", [])),
        "pedagoginis-vardas": _first_scalar_answer(by_question.get("3.2", [])),
        "uzsienio-kalbos": _split_list_value(_first_scalar_answer(by_question.get("4", []))),
        "darbo-patirtis": {
            "irasai": normalize_table_records(_first_table_rows(by_question.get("5", []))),
        },
        "visuomenine-veikla": _first_scalar_answer(by_question.get("6", [])),
        "pomegiai": _first_scalar_answer(by_question.get("7", [])),
        "seimine-padetis": _first_scalar_answer(by_question.get("8", [])),
    }


# ---------------------------------------------------------------------------
# Subpage layout shim
# ---------------------------------------------------------------------------


def _flatten_tab_body(html: str) -> str:
    # The 2024 subpage parsers walk the siblings that follow <ul id="tabnav">.
    # On these pages the tab body is wrapped in its own <div>, so those parsers
    # see either nothing at all or a single opaque <div> instead of the section
    # tables. Re-emit the page as an empty tabnav followed by the body contents.
    soup = BeautifulSoup(html, "lxml")
    tabnav = soup.select_one("ul#tabnav")
    if tabnav is None:
        return html
    if any(
        isinstance(sibling, Tag) and sibling.name == "table"
        for sibling in tabnav.next_siblings
    ):
        return html

    content = find_main_content_after_tabnav(soup)
    if content is None:
        return html

    return '<ul id="tabnav"></ul>' + content.decode_contents()


def _parse_turto_ir_pajamu_page(html: str) -> dict[str, Any]:
    return _parse_turto_ir_pajamu_html(_flatten_tab_body(html))


def _parse_privaciu_interesu_page(html: str) -> dict[str, Any]:
    return _parse_privaciu_interesu_html(_flatten_tab_body(html))


def _parse_kita_page(html: str) -> dict[str, Any]:
    return _parse_kita_html(_flatten_tab_body(html))


# ---------------------------------------------------------------------------
# Optional subpages
# ---------------------------------------------------------------------------


def _parse_optional_subpages(
    candidate_dir: Path,
    candidate_id: str,
    candidate_source_url: str | None,
    anomalies: list[dict[str, Any]],
) -> dict[str, Any]:
    pages: dict[str, Any] = {}
    parser_map: dict[str, Any] = {
        "biografija": ("biografija.html", _parse_biografija_html),
        "privaciuInteresuDeklaracija": ("privaciu-interesu-deklaracijos.html", _parse_privaciu_interesu_page),
        "turtoIrPajamuDeklaracijos": ("turto-ir-pajamu-deklaracijos.html", _parse_turto_ir_pajamu_page),
        "kita": ("kita.html", _parse_kita_page),
        "politinesKampanijosDalyvioDuomenys": (
            "politines-kampanijos-dalyvio-duomenys.html",
            parse_politines_kampanijos_html,
        ),
    }

    for key, (filename, parser) in parser_map.items():
        path = candidate_dir / filename
        if not path.exists():
            continue
        html = path.read_text(encoding="utf-8")
        try:
            parsed_data = parser(html)
        except Exception as exc:
            anomalies.append(
                build_anomaly_event(
                    event_type="SubpageParseError",
                    severity="error",
                    stage="parse",
                    election_id=ELECTION_ID,
                    candidate_id=candidate_id,
                    source_url=candidate_source_url,
                    detail={
                        "subpage": key,
                        "sourcePath": str(path),
                        "error": str(exc),
                    },
                )
            )
            continue

        pages[key] = {"data": parsed_data}

    return pages


# ---------------------------------------------------------------------------
# Top-level parse
# ---------------------------------------------------------------------------


def parse_anketa_sample(
    candidate_id: str,
    samples_root: Path = DEFAULT_SAMPLES_ROOT,
    output_root: Path = DEFAULT_OUTPUT_ROOT,
) -> tuple[Path, dict[str, Any]]:
    candidate_dir = samples_root / candidate_id
    anketa_path = candidate_dir / "anketa.html"
    if not anketa_path.exists():
        raise FileNotFoundError(errno.ENOENT, "Missing anketa sample", str(anketa_path))

    html = anketa_path.read_text(encoding="utf-8")
    parsed = parse_anketa_html(html)
    meta = load_candidate_meta(candidate_dir)
    candidate_meta = meta.get("candidate", {}) if isinstance(meta, dict) else {}
    candidate_source_url = candidate_meta.get("url") if isinstance(candidate_meta, dict) else None

    anomalies: list[dict[str, Any]] = []
    diagnostics = parsed.get("diagnostics", {})
    if not diagnostics.get("tabnavFound", False):
        anomalies.append(
            build_anomaly_event(
                event_type="TabnavSelectorNotFound",
                severity="critical",
                stage="parse",
                election_id=ELECTION_ID,
                candidate_id=candidate_id,
                source_url=candidate_source_url,
            )
        )
    if not diagnostics.get("profileTableFound", False):
        anomalies.append(
            build_anomaly_event(
                event_type="ProfileTableMissing",
                severity="error",
                stage="parse",
                election_id=ELECTION_ID,
                candidate_id=candidate_id,
                source_url=candidate_source_url,
            )
        )
    if not diagnostics.get("anketaTableFound", False):
        anomalies.append(
            build_anomaly_event(
                event_type="AnketaTableNotFound",
                severity="critical",
                stage="parse",
                election_id=ELECTION_ID,
                candidate_id=candidate_id,
                source_url=candidate_source_url,
            )
        )

    anketa_stats = parsed["anketa"]["stats"]
    if anketa_stats["rowCount"] == 0:
        anomalies.append(
            build_anomaly_event(
                event_type="AnketaTableEmpty",
                severity="error",
                stage="parse",
                election_id=ELECTION_ID,
                candidate_id=candidate_id,
                source_url=candidate_source_url,
            )
        )

    subpages = _parse_optional_subpages(
        candidate_dir=candidate_dir,
        candidate_id=candidate_id,
        candidate_source_url=candidate_source_url,
        anomalies=anomalies,
    )
    root_campaign_data = subpages.get("politinesKampanijosDalyvioDuomenys", {}).get("data")
    try:
        nested_campaigns = parse_nested_campaign_samples(
            meta if isinstance(meta, dict) else None,
            root_campaign_data if isinstance(root_campaign_data, dict) else None,
            candidate_dir=candidate_dir,
            election_id=ELECTION_ID,
            candidate_id=candidate_id,
            source_url=candidate_source_url,
            anomalies=anomalies,
        )
    except Exception as exc:
        anomalies.append(
            build_anomaly_event(
                event_type="CampaignDataStructureDrift",
                severity="error",
                stage="parse",
                election_id=ELECTION_ID,
                candidate_id=candidate_id,
                source_url=candidate_source_url,
                detail={"error": str(exc)},
            )
        )
        nested_campaigns = []

    candidate_name = ""
    if isinstance(candidate_meta, dict):
        candidate_name = str(candidate_meta.get("candidateName", "")).strip()
    if not candidate_name:
        candidate_name = parsed["profile"].get("candidateDisplayName", "")

    raw_data: dict[str, Any] = {
        "profile": parsed["profile"],
        "anketa": {
            "rows": parsed["anketa"]["rows"],
        },
    }

    normalized: dict[str, Any] = {
        "profilis": normalize_profile_data(parsed["profile"]),
        "anketa": parsed["anketa"]["normalized"],
    }

    for key, payload in subpages.items():
        if not isinstance(payload, dict):
            continue
        data = payload.get("data")
        if data is None:
            continue
        if key != "politinesKampanijosDalyvioDuomenys":
            raw_data[key] = data
        if key == "biografija" and isinstance(data, dict):
            normalized["biografija"] = _normalize_biografija_data(data)
        if key == "privaciuInteresuDeklaracija" and isinstance(data, dict):
            normalized["privaciu-interesu-deklaracija"] = _normalize_privaciu_interesu_data(data)
        if key == "turtoIrPajamuDeklaracijos" and isinstance(data, dict):
            normalized["turto-ir-pajamu-deklaracijos"] = _normalize_turto_ir_pajamu_data(data)
        if key == "kita" and isinstance(data, dict):
            normalized["kita"] = normalize_kita_data(data)

    if nested_campaigns:
        campaign_key = "politinesKampanijosDalyvioDuomenys"
        section_description = ""
        if isinstance(root_campaign_data, dict):
            section_description = str(root_campaign_data.get("sectionDescription", ""))

        raw_data[campaign_key] = {
            "sectionDescription": section_description,
            "campaigns": nested_campaigns,
        }
        normalized["politines-kampanijos-dalyvio-duomenys"] = normalize_campaigns(raw_data[campaign_key])
    elif isinstance(root_campaign_data, dict):
        campaign_key = "politinesKampanijosDalyvioDuomenys"
        raw_data[campaign_key] = root_campaign_data

    raw_data = order_dict_keys(
        raw_data,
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
    normalized = order_dict_keys(
        normalized,
        [
            "profilis",
            "anketa",
            "biografija",
            "turto-ir-pajamu-deklaracijos",
            "privaciu-interesu-deklaracija",
            "politines-kampanijos-dalyvio-duomenys",
            "kita",
        ],
    )

    output_payload = {
        "electionId": ELECTION_ID,
        "candidateId": candidate_id,
        "candidateName": candidate_name,
        # Elected status exists on these pages only as the profile's prose
        # note; the derived flag pair keeps it queryable (issue #100).
        "kandidatavimas": candidacy_from_elected_note(
            normalized["profilis"].get("pastaba"), ELECTION_ID, candidate_source_url
        ),
        "source": {
            "candidateSourceUrl": candidate_source_url,
        },
        "rawData": raw_data,
        "normalized": normalize_missing_values(normalized),
    }

    output_path = output_root / f"{candidate_id}-{ELECTION_ID}.json"
    write_candidate_record(output_path, output_payload, source_path=anketa_path)

    stats = {
        "candidateId": candidate_id,
        "candidateName": candidate_name,
        "outputPath": str(output_path),
        "rowCount": anketa_stats["rowCount"],
        "answeredRowCount": anketa_stats["answeredRowCount"],
        "anomalies": anomalies,
    }
    return output_path, stats


def parse_anketa_samples(
    candidate_ids: list[str] | None,
    samples_root: Path = DEFAULT_SAMPLES_ROOT,
    output_root: Path = DEFAULT_OUTPUT_ROOT,
) -> list[dict[str, Any]]:
    if candidate_ids:
        target_ids = candidate_ids
    else:
        target_ids = []
        for child in sorted(samples_root.iterdir()):
            if not child.is_dir():
                continue
            if (child / "anketa.html").exists():
                target_ids.append(child.name)

    results: list[dict[str, Any]] = []
    for candidate_id in target_ids:
        _, stats = parse_anketa_sample(
            candidate_id=candidate_id,
            samples_root=samples_root,
            output_root=output_root,
        )
        results.append(stats)

    return results
