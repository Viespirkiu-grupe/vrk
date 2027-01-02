"""Check that a running vrk site answers like one (issue #188).

    python3 scripts/smoke_check.py https://vrk.viespirkiai.org
    python3 scripts/smoke_check.py http://127.0.0.1:8791

Usable against any base URL: production, or `scripts/serve_dashboard.py`
locally. It needs Python 3.8+ and nothing else, so it runs on the server as
it is.

What it asks, each a pass or a failure:

- `/` is 200 HTML with the security headers, and the `/_astro/` files it
  links are 200 and `immutable` -- the page without its bundle is #183's
  failure, which a status check on `/` alone does not see. Its fonts are
  `font/woff2`, a type the server has to know by itself in a slim container.
- `/people-version.json` is 200 `no-cache` JSON naming the index's build and
  the hash of every other file; each `/people-<part>.json?v=<hash>` is 200,
  compressed when asked, `immutable` (the server checks `v` against the file
  it holds, so a mismatch here means the version file and the files disagree),
  parses, and carries that build.
- `/people/<xx>.json?v=<hash>` holds the first person of the list who has a
  portrait, whole.
- One record (that person's newest candidacy) is 200 and parses; `--record`
  names another.
- That person's portrait, `/portraits/<pid>.webp?v=<version>`, is 200
  `image/webp` and `immutable`.
- Their page, `/asmuo/<slug>-<pid>`, and `/suvestine` answer with the page,
  and theirs has their name in its title.
- `/field-labels.json` and `/docs/concept-map.json` are 200 JSON.
- `/mcp`, the address for AI assistants, finds that person too, and shows a
  browser its own page.
- `/dashboard/`, `/scripts/`, `/.git/` and a mistyped asset are 404.

Exit 0 when every check passes, 1 otherwise; each check prints one line.
"""

from __future__ import annotations

import argparse
import gzip
import html
import json
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, List, Optional

IMMUTABLE = "immutable"
NO_CACHE = "no-cache"
SECURITY_HEADERS = ("content-security-policy", "x-content-type-options", "referrer-policy")
MUST_404 = ("/dashboard/", "/scripts/", "/.git/", "/.git/config", "/_astro/no-such-asset.js", "/data/")
#: A person's address with an id nobody has.
NOBODY = "/asmuo/p000000000000"


class Response:
    def __init__(self, status: int, headers: Dict[str, str], body: bytes) -> None:
        self.status = status
        self.headers = headers
        self.body = body

    def header(self, name: str) -> str:
        return self.headers.get(name.lower(), "")

    def text(self) -> str:
        return self.decoded().decode("utf-8", "replace")

    def decoded(self) -> bytes:
        encoding = self.header("content-encoding")
        if encoding == "gzip":
            return gzip.decompress(self.body)
        if encoding in ("", "identity"):
            return self.body
        raise ValueError(f"cannot decode Content-Encoding {encoding!r}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: ANN002, ANN003, ANN201
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def fetch(base: str, path: str, gzip_ok: bool = False, timeout: float = 30.0, message: Optional[dict] = None, accept: str = "") -> Response:
    """A GET, or a POST of `message` as JSON."""
    request = urllib.request.Request(base.rstrip("/") + path, headers={"User-Agent": "vrk-smoke-check/1"})
    request.add_header("Accept-Encoding", "gzip" if gzip_ok else "identity")
    if accept:
        request.add_header("Accept", accept)
    if message is not None:
        request.data = json.dumps(message).encode()
        request.add_header("Content-Type", "application/json")
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            return Response(response.status, {k.lower(): v for k, v in response.headers.items()}, response.read())
    except urllib.error.HTTPError as error:
        return Response(error.code, {k.lower(): v for k, v in error.headers.items()}, error.read() or b"")


def name_slug(name: str) -> str:
    """routes.js `nameSlug`: "Birutė VĖSAITĖ" -> "birute-vesaite"."""
    text = unicodedata.normalize("NFD", name or "")
    text = "".join(ch for ch in text if not ("̀" <= ch <= "ͯ")).lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def person_path(person: dict) -> str:
    slug = name_slug(person.get("n", ""))
    return "/asmuo/" + (slug + "-" if slug else "") + urllib.parse.quote(person["pid"], safe="")


def record_path(candidacy: dict) -> str:
    """records.js `recordFile`."""
    return f"/data/{candidacy['id']}/{candidacy['c']}-{candidacy['id']}.json"


class Checker:
    def __init__(self, base: str) -> None:
        self.base = base
        self.failures: List[str] = []

    def check(self, label: str, ok: bool, detail: str = "") -> bool:
        print(f"{'ok  ' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail else ""), flush=True)
        if not ok:
            self.failures.append(label)
        return ok

    def get(self, path: str, gzip_ok: bool = False, accept: str = "") -> Optional[Response]:
        try:
            return fetch(self.base, path, gzip_ok, accept=accept)
        except (urllib.error.URLError, OSError, ValueError) as error:
            self.check(f"GET {path}", False, str(error))
            return None

    def expect(self, path: str, status: int = 200, content_type: str = "", cache: str = "", gzip_ok: bool = False, accept: str = "") -> Optional[Response]:
        response = self.get(path, gzip_ok, accept)
        if response is None:
            return None
        problems = []
        if response.status != status:
            problems.append(f"status {response.status}, expected {status}")
        if status == 200 and content_type and not response.header("content-type").startswith(content_type):
            problems.append(f"Content-Type {response.header('content-type')!r}, expected {content_type}")
        if status == 200 and cache and cache not in response.header("cache-control"):
            problems.append(f"Cache-Control {response.header('cache-control')!r}, expected {cache}")
        self.check(f"GET {path} -> {status}" + (f" {content_type}" if content_type else ""), not problems, "; ".join(problems))
        # A wrong header is reported, and the body is still checked.
        return response if response.status == status else None

    def json(self, path: str, response: Optional[Response]) -> Optional[object]:
        if response is None:
            return None
        try:
            value = json.loads(response.decoded())
        except (ValueError, OSError) as error:
            self.check(f"{path} parses as JSON", False, str(error))
            return None
        return value


def mcp_problem(base: str, person: dict) -> str:
    """Why `/mcp` does not find this person, or "" if it does."""
    call = {"name": "get_kandidatas", "arguments": {"id": person["pid"]}}
    try:
        response = fetch(base, "/mcp", message={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call})
        if response.status != 200:
            return f"status {response.status}, expected 200"
        result = json.loads(response.decoded())["result"]
        text = result["content"][0]["text"]
        return text if result["isError"] else "" if json.loads(text)["vardas"] == person["n"] else "it found somebody else"
    except (OSError, ValueError, LookupError, TypeError) as error:
        return repr(error)


#: The index files by the name people-version.json gives them.
PARTS = {
    "tables": "people-tables.json",
    "list": "people-list.json",
    "workplaces": "people-workplaces.json",
    "figures": "people-figures.json",
    "order": "people-list-order.json",
}


def misaligned(parts: Dict[str, dict]) -> str:
    """How the files that run over all candidacies disagree, or "" if they do not."""
    listing = parts["list"]
    rows = sum(listing.get("len") or [])
    lengths = {
        "ei": len(listing.get("ei") or []),
        "wp": len(parts["workplaces"].get("wp") or []),
        "m": len((parts["figures"].get("m") or [[]])[0]),
        "lp": len(parts["order"].get("lp") or []),
    }
    wrong = [f"{name} has {length}" for name, length in lengths.items() if length != rows]
    return f"{rows} candidacies, but " + ", ".join(wrong) if wrong else ""


def first_person(c: Checker, version: dict, tables: dict) -> Optional[dict]:
    """The first person of the list with a portrait, from their own file."""
    hashes = version.get("people") or {}
    files: Dict[str, Optional[object]] = {}
    found = None
    for pid, *_ in (tables.get("first") or [])[:20]:
        name = pid[1:3]
        path = f"/people/{name}.json?v={hashes.get(name, '')}"
        if name not in files:
            files[name] = c.json(path, c.expect(path, 200, "application/json", IMMUTABLE, gzip_ok=True))
        shard = files[name]
        person = (shard.get("people") or {}).get(pid) if isinstance(shard, dict) else None
        if not c.check(f"{path} holds {pid}", bool(person and person.get("e"))):
            return found
        if person.get("ph"):
            return person
        found = found or person
    return found


def run(base: str, record: Optional[str] = None) -> int:
    c = Checker(base)
    print(f"smoke check: {base}")

    page = c.expect("/", 200, "text/html", NO_CACHE)
    if page is not None:
        missing = [h for h in SECURITY_HEADERS if not page.header(h)]
        c.check("security headers on /", not missing, "missing " + ", ".join(missing) if missing else "")
        assets = sorted(set(re.findall(r'(?:src|href)="(/_astro/[^"]+)"', page.text())))
        c.check("/ links its /_astro/ bundle", bool(assets), "" if assets else "no /_astro/ script or stylesheet in the HTML")
        for asset in assets:
            c.expect(asset, 200, "font/woff2" if asset.endswith(".woff2") else "", IMMUTABLE)

    version = c.json("/people-version.json", c.expect("/people-version.json", 200, "application/json", NO_CACHE, gzip_ok=True))
    parts: Dict[str, dict] = {}
    if isinstance(version, dict):
        for part, name in PARTS.items():
            path = f"/{name}?v={urllib.parse.quote(str(version.get(part, '')))}"
            response = c.expect(path, 200, "application/json", IMMUTABLE, gzip_ok=True)
            if response is not None:
                c.check(f"{path} is compressed when asked", response.header("content-encoding") in ("gzip", "br", "zstd"), response.header("content-encoding") or "sent uncompressed")
            value = c.json(path, response)
            if isinstance(value, dict):
                parts[part] = value
                c.check(f"{path} is build {version.get('build')}", value.get("build") == version.get("build"), f"it says {value.get('build')!r}")
    person = None
    if len(parts) == len(PARTS):
        people = parts["list"].get("len") or []
        c.check("the index lists people", bool(people), f"{len(people)} people")
        problem = misaligned(parts)
        c.check("the index files align", not problem, problem)
        person = first_person(c, version, parts["tables"])
    for path in ("/field-labels.json", "/docs/concept-map.json"):
        c.json(path, c.expect(path, 200, "application/json", NO_CACHE, gzip_ok=True))

    path = record or (record_path(person["e"][-1]) if person else None)
    if path:
        value = c.json(path, c.expect(path, 200, "application/json", NO_CACHE, gzip_ok=True))
        if value is not None:
            election = path.split("/")[2] if path.count("/") >= 3 else ""
            c.check(f"{path} is the record it names", isinstance(value, dict) and value.get("electionId") == election)
    if person is not None and person.get("ph"):
        portraits = (parts["tables"].get("portraits") or {}).get("v") or ""
        c.check("the index has the portraits' version", bool(portraits), portraits or "without it no cache keeps them")
        path = f"/portraits/{urllib.parse.quote(person['pid'], safe='')}.webp" + (f"?v={urllib.parse.quote(portraits)}" if portraits else "")
        portrait = c.expect(path, 200, "image/webp", IMMUTABLE if portraits else NO_CACHE)
        if portrait is not None:
            c.check(f"{path} is a WebP", portrait.body[:4] == b"RIFF" and portrait.body[8:12] == b"WEBP")
    elif person is not None:
        c.check("the index flags portraits (ph)", False, "no person has ph: 1; were the portraits built?")
    if person is not None:
        for path in (person_path(person), "/suvestine"):
            routed = c.expect(path, 200, "text/html", NO_CACHE)
            if routed is not None and page is not None:
                # The heads differ: each address has its own.
                c.check(f"{path} answers with the page", routed.text().partition("</head>")[2] == page.text().partition("</head>")[2])
                if path == person_path(person):
                    c.check(f"{path} is titled {person['n']}", f"<title>{html.escape(person['n'])} – " in routed.text())
        problem = mcp_problem(base, person)
        c.check(f"POST /mcp finds {person['pid']}", not problem, problem)

    about = c.expect("/mcp", 200, "text/html", NO_CACHE)
    if about is not None and page is not None:
        c.check("/mcp has a page of its own", about.text() != page.text())

    for path in MUST_404:
        c.expect(path, 404)
    for path in ("/no-such-page", NOBODY):
        missing = c.expect(path, 404, accept="text/html")
        if missing is not None:
            c.check(f"{path} says so on a page of the site", "Puslapis nerastas" in missing.text())

    if c.failures:
        print(f"\n{len(c.failures)} check(s) failed against {base}", file=sys.stderr)
        return 1
    print(f"\nall checks passed against {base}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base_url", help="e.g. https://vrk.viespirkiai.org or http://127.0.0.1:8791")
    parser.add_argument("--record", help="record URL path to probe, e.g. /data/2019-prezidento/gitanas-nauseda-2019-prezidento.json")
    args = parser.parse_args(argv)
    return run(args.base_url, args.record)


if __name__ == "__main__":
    raise SystemExit(main())
