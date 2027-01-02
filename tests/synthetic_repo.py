"""A tiny synthetic repository for the smoke-check tests: a built frontend,
an index, portraits and two records, laid out as scripts/serve_dashboard.py
serves them. tests/check_image.py mounts its corpus half in the site image.
"""

from __future__ import annotations

import json
from pathlib import Path

NAME = "Vardenis PAVARDENIS"
BORN = "1970-01-01"
KEY = f"{NAME.upper()}|{BORN}"
#: What scripts/person_index_files.person_pid makes of that key.
PID = "pdbb18ea3c3e2"
PORTRAIT_VERSION = "abcd1234"
#: The smallest file that passes for a WebP: RIFF, size, WEBP.
WEBP = b"RIFF\x0c\x00\x00\x00WEBPVP8 \x00\x00\x00\x00"


def record(election: str) -> dict:
    return {
        "electionId": election,
        "candidateId": "vardenis-pavardenis",
        "candidateName": NAME,
        "source": {"url": "https://www.vrk.lt/vardenis-pavardenis"},
        "normalized": {"vardas": NAME, "anketa": {"gimimo-data": BORN}},
    }


def _write(path: Path, content: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    (path.write_bytes if isinstance(content, bytes) else path.write_text)(content)


def make_corpus(root: Path, portraits: bool = True) -> Path:
    """What a server mounts, before it has built the index: one person's two
    records, their portrait and the field labels.
    """
    for election in ("2019-prezidento", "2020-seimo"):
        _write(root / f"data/{election}/vardenis-pavardenis-{election}.json", json.dumps(record(election), indent=2))
    _write(root / "dashboard/field-labels.json", json.dumps({"turtas": "Turtas"}))
    if portraits:
        _write(root / f"portraits/{PID}.webp", WEBP)
    return root


def make_repo(root: Path, portraits: bool = True) -> Path:
    """A repository with a built frontend, an index, portraits and two records.

    `portraits=False` leaves the person unflagged and the set unbuilt.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location("person_index_files", Path(__file__).resolve().parents[1] / "scripts" / "person_index_files.py")
    index_files = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(index_files)

    def write(relative: str, content: str | bytes) -> None:
        _write(root / relative, content)

    make_corpus(root, portraits)
    write("docs/concept-map.json", '{"concepts": []}')
    person = {
        "k": KEY,
        "pid": PID,
        "n": NAME,
        "b": BORN,
        "e": [
            {"id": "2019-prezidento", "c": "vardenis-pavardenis"},
            {"id": "2020-seimo", "c": "vardenis-pavardenis"},
        ],
        **({"ph": 1} if portraits else {}),
    }
    index = {
        "elections": [{"id": "2019-prezidento"}, {"id": "2020-seimo"}],
        "parties": {},
        "people": [person],
        **({"portraits": {"v": PORTRAIT_VERSION, "n": 1}} if portraits else {}),
    }
    index_files.write_index(index, root / "dashboard")
    write(
        "frontend/dist/index.html",
        '<!doctype html><html><head><title>Kandidatai</title><link rel="preload" href="/_astro/ubuntu.abc.woff2" as="font" crossorigin>'
        '<link rel="stylesheet" href="/_astro/index.abc.css">'
        '<script type="module" src="/_astro/index.abc.js"></script></head><body>'
        + "<p>Kandidatai</p>" * 40 + "</body></html>",
    )
    write("frontend/dist/404.html", "<!doctype html><title>Puslapis nerastas</title>\n")
    write("frontend/dist/mcp/index.html", "<!doctype html><title>MCP serveris</title>\n")
    write("frontend/dist/_astro/index.abc.js", "console.log('page');\n" * 40)
    write("frontend/dist/_astro/index.abc.css", "body { color: #1b313f; }\n" * 40)
    write("frontend/dist/_astro/ubuntu.abc.woff2", b"wOF2")
    write("frontend/dist/branding/icon.svg", "<svg xmlns='http://www.w3.org/2000/svg'/>")
    return root
