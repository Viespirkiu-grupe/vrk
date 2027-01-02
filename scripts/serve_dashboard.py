"""Serve the static Astro browser and its existing corpus URLs on loopback.

Build first with `cd frontend && npm ci && npm run build`, then run this script
from any directory. The site root `/` is frontend/dist (issue #184); the index
(`/people-version.json`, the five files it names and `/people/<xx>.json`) and
`/field-labels.json` are served beside the page from where the builders write
them, `dashboard/`. Besides those, only data/, portraits/ and docs/concept-map.json are reachable. The
page's own routes (`/asmuo/<pid>`, `/suvestine`, …; see `ROUTE_PATHS`) answer
with the built index.html, which routes on the client. Every other URL
resolves inside the build, so no source directory, repository file or listing
is served. One that names nothing, or a person whose id nobody has, is a 404
with a page of the site for a browser (issue #259).

The server sends a precompressed `.br` or `.gz` copy where the builder left
one beside the file and the client accepts it, else gzips on the fly into an
mtime-keyed LRU; it keeps ETag/Last-Modified,
loopback Host validation and response hardening from issue #160. Build assets
are separate from the root dist/ directory used by data releases.

It listens on 127.0.0.1:8791 and answers loopback Host names only. In a
container behind a proxy (docs/DEPLOY.md) `--bind 0.0.0.0` and
`--allow-host vrk.viespirkiai.org`, or `VRK_BIND`, `VRK_PORT` and a
comma-separated `VRK_ALLOW_HOSTS`, open it to that name; the loopback names
stay allowed beside it, for a health check from inside the container.

`POST /mcp` answers AI assistants from the same files (issue #223,
scripts/mcp_server.py). It is the only request that may have a body. A GET of
the same address is a page about it for people, frontend/src/pages/mcp.astro.

Caching (issue #186): Astro's content-hashed `/_astro/*` files are
`immutable` for a year, and so is a web portrait asked for with its set's
version (`/portraits/<pid>.webp?v=…`, issue #187), and so is an index file
asked for with `?v=` equal to the hash of what is on disk now; everything else
(HTML, the version file, records, the concept map, and an index file asked for
with any other `v`) is `no-cache`, kept but revalidated on every load.
docs/DASHBOARD.md has the rules, and docs/DEPLOY.md the Cloudflare cache rules
production needs beside them.

The page is sent with a `Link: …; rel=preload` header naming the index files
its URL will read, so the browser asks for them together with the script
rather than after running it (`preloads`).

A person's and an election's page carry their own title, description and
address in the head, for link previews and for crawlers that run no script
(issue #258, `page_head`).
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import html
import json
import os
import re
import sys
import threading
from collections import OrderedDict
from email.utils import formatdate
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import BinaryIO
from urllib.parse import parse_qs, unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mcp_server  # noqa: E402
from smoke_check import person_path  # noqa: E402

DEFAULT_PORT = 8791
DEFAULT_BIND = "127.0.0.1"

#: Worth compressing. Portraits are WebP and stay as they are.
COMPRESSIBLE_SUFFIXES = {".json", ".html", ".tsv", ".csv", ".js", ".css", ".svg", ".txt", ".md"}

#: Repository directories served under their own name: the records the page
#: opens per person and the web portraits (issue #187).
SERVED_ROOTS = ("data", "portraits")

#: Single repository files served at their own path. Of docs/ the page reads
#: only the concept map it resolves its comparison rows against.
SERVED_FILES = ("docs/concept-map.json",)

#: The generated person index and field labels. Every builder and release
#: script writes them to `dashboard/` (gitignored for the index), so they stay
#: there on disk and are served at the root, beside the page that fetches them
#: (issue #184).
INDEX_DIR = "dashboard"
VERSION_FILE = "people-version.json"

#: The index files the page asks for with `?v=<content hash>`, the hash
#: people-version.json names (scripts/person_index_files.py), by the name it
#: gives them. Such a URL is immutable only while `v` is the hash of the file
#: on disk: a request that lands mid-deploy, with the old version file's hash
#: and the new file's bytes, must not be pinned at the edge for a year under
#: the old name.
VERSIONED_FILES = {
    "tables": "people-tables.json",
    "list": "people-list.json",
    "workplaces": "people-workplaces.json",
    "figures": "people-figures.json",
    "order": "people-list-order.json",
}
INDEX_FILES = (VERSION_FILE, *VERSIONED_FILES.values(), "field-labels.json")

#: One of the 256 files of whole people, versioned the same way, except that
#: the version file names only the first digits of each hash.
SHARD = re.compile(r"people/[0-9a-f]{2}\.json")
SHARD_VERSION_DIGITS = 8

#: Copies a builder wrote beside a file, most preferred first, by the
#: Accept-Encoding token that admits them.
PRECOMPRESSED = (("br", ".br"), ("gzip", ".gz"))

#: The Astro output. Every URL not listed above resolves inside it, which is
#: what keeps the rest of the repository (frontend/, scripts/, .git/, …) out
#: of reach: `/scripts/x.py` asks for frontend/dist/scripts/x.py and 404s.
BUILD_DIR = os.path.join("frontend", "dist")

#: The page's client-side routes (issue #184): each view has its own URL, so
#: a shared link opens straight into it. The server answers them with the
#: page itself and the page's router picks the view. Exact paths, with or
#: without a trailing slash, and two prefixes that carry a key: a person's
#: `<slug>-<pid>` and a comparison's `<pid>,<pid>,…`. Nothing else falls
#: back, so a mistyped asset URL is still a 404 rather than an HTML page.
#: frontend/src/lib/routes.js is the other half and must list the same.
ROUTE_PATHS = ("/suvestine", "/iskelejai", "/apreptis", "/pokyciai", "/partiju-keitimai")
ROUTE_PREFIXES = ("/asmuo/", "/palyginti/")


def is_route(url_path: str) -> bool:
    """Is this URL one of the page's own routes, answered with index.html?"""
    path = url_path.split("#", 1)[0].split("?", 1)[0]
    return path.rstrip("/") in ROUTE_PATHS or any(
        path.startswith(prefix) and "/" not in path[len(prefix) :].rstrip("/")
        for prefix in ROUTE_PREFIXES
    )


#: The page for an address the site does not have (issue #259), sent with
#: status 404 to whoever asks for HTML; frontend/src/pages/404.astro.
NOT_FOUND_PAGE = os.path.join(BUILD_DIR, "404.html")

#: The pid a person's address ends in, as frontend/src/lib/pid.js reads it.
PERSON_PID = re.compile(r"/asmuo/(?:[^/]*-)?(p([0-9a-f]{2})[0-9a-f]{10})/?")


def named_person(url_path: str, root: Path) -> dict | None:
    """The person whose address this is, or {} if nobody has or ever had the id.

    An id a merge has replaced still opens its person. None without an index
    to tell by, and for an address that ends in no id (an old name or key,
    which the page looks up): then the page is sent and says what it finds.
    """
    named = PERSON_PID.fullmatch(unquote(url_path.split("#", 1)[0].split("?", 1)[0]))
    if not named:
        return None
    pid, shard = named.groups()
    try:
        # There is a file only for the digits somebody's id starts with.
        file = root / INDEX_DIR / "people" / f"{shard}.json"
        people = json.loads(file.read_bytes())["people"] if file.is_file() else {}
        if pid in people:
            return people[pid]
        index = mcp_server.load_index(root)
        return index.person(pid) if pid in index.by_former_pid else {}
    except (OSError, ValueError, LookupError, TypeError, mcp_server.ToolError):
        return None


#: A description names this many of a person's elections, the latest first.
DESCRIBED_ELECTIONS = 5


def page_head(url_path: str, person: dict | None, root: Path) -> tuple[str, str, str]:
    """The path, title and description of a route's page.

    The last two are empty where the page keeps its own. The titles are the
    ones dashboard.js sets. What a person declared and their convictions stay
    out: a preview shows them to people who did not open the page.
    """
    path, _, query = url_path.split("#", 1)[0].partition("?")
    path = path.rstrip("/")
    try:
        elections = {e["id"]: e for e in json.loads(_read(root / INDEX_DIR / VERSIONED_FILES["tables"]))["elections"]}
        if person:
            stood = list(dict.fromkeys(elections.get(e["id"], {}).get("shortName") or e["id"] for e in reversed(person["e"])))
            named = ", ".join(stood[:DESCRIBED_ELECTIONS]) + (" ir kt." if len(stood) > DESCRIBED_ELECTIONS else ".")
            return person_path(person), f"{person['n']} – Viešpirkiai", f"Kandidatavo: {named} Anketos ir rinkimų rezultatai iš viešų VRK duomenų."
        election = elections.get(parse_qs(query).get("rinkimai", [""])[0]) if path == "/suvestine" else None
        if election:
            short, name = (election.get(key) or election["id"] for key in ("shortName", "name"))
            return f"{path}?rinkimai={election['id']}", f"{short} – rinkimų suvestinė – Viešpirkiai", f"{name}: kandidatai, iškėlėjai ir rezultatai."
    except (OSError, ValueError, LookupError, TypeError):
        pass
    return path, "", ""


def fill_head(page: str, path: str, title: str, description: str) -> str:
    """The built page with these in its head, where frontend/src/layouts/Layout.astro has the front page's."""
    values = {
        r'(<link rel="canonical" href="[^"]*)/(?=")': path,
        r'(<meta property="og:url" content="[^"]*)/(?=")': path,
    }
    if title:
        values[r"(<title>)[^<]*"] = values[r'(<meta property="og:title" content=")[^"]*'] = title
        values[r'(<meta name="description" content=")[^"]*'] = values[r'(<meta property="og:description" content=")[^"]*'] = description
    for pattern, value in values.items():
        page = re.sub(pattern, lambda kept: kept[1] + html.escape(value), page, count=1)  # noqa: B023 - called at once
    return page


#: Anything else under the repository root is not the dashboard's business.

#: The one address that takes a POST. A tool call is a few hundred bytes. A
#: browser gets the page for people there.
MCP_PATH = "/mcp"
MCP_MAX_BODY = 64 * 1024
#: Seconds to wait for the next bytes of a body that was promised.
MCP_BODY_TIMEOUT = 10


def is_mcp(url_path: str) -> bool:
    return url_path.split("#", 1)[0].split("?", 1)[0].rstrip("/") == MCP_PATH


def read_chunked(stream: BinaryIO, limit: int) -> bytes:
    """A chunked body, read to its last byte (RFC 9112, 7.1).

    ValueError if it is not one or stops short, OverflowError past `limit`.
    What a sender may add to a chunk or after the last one is read and dropped.
    """
    body = bytearray()
    while True:
        size = re.fullmatch(rb"([0-9A-Fa-f]{1,8})[ \t]*(;[^\r\n]*)?\r\n", stream.readline(1024))
        if not size:
            raise ValueError("no size of a chunk")
        length = int(size[1], 16)
        if not length:
            break
        if len(body) + length > limit:
            raise OverflowError
        body += stream.read(length)
        if stream.read(2) != b"\r\n":
            raise ValueError("a chunk of another size")
    if not any(stream.readline(1024) == b"\r\n" for _ in range(20)):
        raise ValueError("no end")
    return bytes(body)


#: Hosts a browser reaches a loopback server by. A request naming anything
#: else is a DNS rebind: the name resolves to 127.0.0.1 while the browser
#: still treats the response as that name's origin. `--allow-host` adds the
#: public name a proxy passes; it never removes these.
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}

#: mtime-keyed cache of compressed bodies: a file gzipped here under its path,
#: a builder's copy under `<path> as is`, each with the file's mtime. An LRU,
#: so a long browsing session over 113k record files evicts one small entry
#: rather than throwing away the compressed index with everything else.
#: Uncompressed ones stay out: the records' photos run to 7 MB each, and 512
#: of those are 400 MB of the container's 1 GB.
#: Requests run in threads, and an entry may be evicted between finding it
#: and marking it used, so every look at it is under the lock.
_CACHE: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
_CACHE_LOCK = threading.Lock()
_CACHE_MAX_ENTRIES = 512

#: Astro bundles scripts and styles locally. The dynamic record renderers
#: still use inline styles for chart dimensions. Nothing is fetched remotely.
#: Astro names every bundled file after a hash of its content, so a changed
#: file is a new URL and the old one can be cached forever.
IMMUTABLE_PREFIX = "/_astro/"
IMMUTABLE_CACHE_CONTROL = "public, max-age=31536000, immutable"

#: Everything else is rewritten in place: the index after every corpus update,
#: records when a parser gains a field. `no-cache` lets a browser (or edge)
#: keep the copy but never use it without asking, and the answer to that
#: question is a 304 on the unchanged mtime. Not `no-store`, which forced a
#: full 7 MB download of an unchanged index on every visit.
REVALIDATE_CACHE_CONTROL = "no-cache"

#: Web portraits are keyed by pid and rebuilt in place, so the bare URL is
#: revalidated like a record. The page always asks with `?v=<version>`, the
#: hash of the whole portrait set that the index carries: a changed
#: portrait changes it, so that URL is never reused for other bytes.
PORTRAITS_PREFIX = "/portraits/"


def _query_version(query: str) -> str:
    return next((p[2:] for p in query.split("&") if p.startswith("v=")), "")


def is_versioned(url_path: str) -> bool:
    """Is this one of the index files whose `?v=` can make it immutable?"""
    name = url_path.split("#", 1)[0].split("?", 1)[0].lstrip("/")
    return name in VERSIONED_FILES.values() or bool(SHARD.fullmatch(name))


def cache_control(url_path: str, current: str | None = None) -> str:
    """The Cache-Control a successful response to this URL carries.

    `current` is the content hash of the file a versioned index URL names;
    without it, or with a `v` that is not it or its first digits, the answer
    is `no-cache`.
    """
    path, _, query = url_path.split("#", 1)[0].partition("?")
    if path.startswith(IMMUTABLE_PREFIX):
        return IMMUTABLE_CACHE_CONTROL
    if path.startswith(PORTRAITS_PREFIX) and _query_version(query):
        return IMMUTABLE_CACHE_CONTROL
    if is_versioned(path) and current and _query_version(query) in (current, current[:SHARD_VERSION_DIGITS]):
        return IMMUTABLE_CACHE_CONTROL
    return REVALIDATE_CACHE_CONTROL


#: path -> ((mtime_ns, size), hash): the `?v=` of each versioned file, the
#: same blake2s scripts/person_index_files.content_hash writes.
_HASHES: dict[str, tuple[tuple[int, int], str]] = {}


def content_hash(path: Path) -> str | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (stat.st_mtime_ns, stat.st_size)
    hit = _HASHES.get(str(path))
    if hit and hit[0] == key:
        return hit[1]
    digest = hashlib.blake2s(path.read_bytes(), digest_size=8).hexdigest()
    _HASHES[str(path)] = (key, digest)
    return digest


#: What each view waits for besides the tables, by VERSIONED_FILES name; the
#: same as `route` in frontend/src/scripts/dashboard.js. The front page fetches
#: the list too, but opens without it, and naming 0.7 MB here would have it
#: compete with the script and the fonts the first rows do need.
ROUTE_READS = {
    "/suvestine": ("list", "figures"),
    "/iskelejai": ("list", "figures"),
    "/pokyciai": ("list", "figures"),
    "/partiju-keitimai": ("list",),
    "/apreptis": (),
}
#: What a page that draws a person's answers, or names their fields, reads.
LABEL_URLS = ("/docs/concept-map.json", "/field-labels.json")
ROUTE_PID = re.compile(r"(?:^|[-/,])p([0-9a-f]{2})[0-9a-f]{10}(?=,|/?$)")


def preloads(url_path: str, version: dict) -> list[str]:
    """The URLs the page at `url_path` fetches first, spelled as it spells them.

    A person's link needs their own file and none of the list, so this is
    where a shared link is told apart from the front page before any script
    has run. Their records are not worth naming: measured, they only took
    bandwidth from the script. `version` is people-version.json. A route this
    does not know gets the two files every page reads, and the page at `/mcp`,
    which reads none, nothing.
    """
    path = url_path.split("#", 1)[0].split("?", 1)[0]
    route = path.rstrip("/") or "/"
    if route == MCP_PATH:
        return []
    reads = ["tables", *ROUTE_READS.get(route, ())]
    urls = [f"/{VERSION_FILE}"]
    urls += [f"/{VERSIONED_FILES[name]}?v={version[name]}" for name in reads if name in version]
    if path.startswith(ROUTE_PREFIXES):
        shards = version.get("people") or {}
        names = dict.fromkeys(ROUTE_PID.findall(path))
        urls += [f"/people/{name}.json?v={shards[name]}" for name in names if name in shards]
    if path.startswith(ROUTE_PREFIXES) or route == "/apreptis":
        urls += LABEL_URLS
    return urls


def preload_header(url_path: str, index_dir: Path) -> str:
    """The `Link` value for the page at this URL, empty without an index."""
    try:
        urls = preloads(url_path, json.loads(_read(index_dir / VERSION_FILE)))
    except (OSError, ValueError):
        return ""
    # `crossorigin` is what makes the browser hand the response to `fetch`.
    return ", ".join(f"<{url}>; rel=preload; as=fetch; crossorigin" for url in urls)


def accepted_encodings(header: str) -> set[str]:
    """The content codings an Accept-Encoding admits (`q=0` refuses one)."""
    accepted = set()
    for item in header.split(","):
        token, _, params = item.strip().partition(";")
        q = params.strip()
        if q.startswith("q="):
            try:
                if float(q[2:]) == 0:
                    continue
            except ValueError:
                continue
        if token.strip():
            accepted.add(token.strip().lower())
    return accepted


def precompressed(path: Path, accepted: set[str]) -> tuple[str, Path] | None:
    """The builder's copy to send for `path`, or None to compress here.

    Only a copy whose mtime is not older than the file's: the index build
    gives each the original's mtime and the frontend build writes it after
    the original, so an older one is from a previous build of a file that has
    since been rewritten.
    """
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    for coding, suffix in PRECOMPRESSED:
        if coding not in accepted:
            continue
        sibling = path.with_name(path.name + suffix)
        try:
            if sibling.is_file() and sibling.stat().st_mtime >= mtime:
                return coding, sibling
        except OSError:
            continue
    return None


CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'"
)


def _gzipped(path: Path) -> bytes:
    return _cached(str(path), path, lambda: gzip.compress(path.read_bytes(), compresslevel=6))


def _read(path: Path) -> bytes:
    """A precompressed copy, or the version file every page's links need.

    From the same LRU, so any number of slow downloads of one index file hold
    one copy of it in memory.
    """
    return _cached(f"{path} as is", path, path.read_bytes)


def _cached(key: str, path: Path, make) -> bytes:  # noqa: ANN001 - a zero-argument callable
    mtime = path.stat().st_mtime
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and hit[0] == mtime:
            _CACHE.move_to_end(key)
            return hit[1]
    body = make()
    with _CACHE_LOCK:
        _CACHE[key] = (mtime, body)
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAX_ENTRIES:
            _CACHE.popitem(last=False)
    return body


def _is_served(translated: Path, root: Path) -> bool:
    """Is this the destination of a public URL, as `translate_path` maps them?

    A second check on what `translate_path` produced, so a mapping mistake
    there fails closed rather than handing out a repository file.

    Compared *lexically*, not through `Path.resolve()`, and against
    `os.getcwd()` — the base `translate_path` itself joins against. `data/`
    is a directory of symlinks on the machine that scraped the corpus and
    the index files in `dashboard/` can be too, so resolving would put every record
    fetch outside the root and refuse it; and resolving only one side breaks
    wherever the cwd crosses a symlink, which on macOS is every temporary
    directory. Both were caught by driving the real dashboard and the tests
    rather than by reading the code.

    Traversal is still blocked upstream:
    `SimpleHTTPRequestHandler.translate_path` discards every `..` segment
    before this sees the path, which `test_traversal_stays_blocked` holds.
    """
    normalized = os.path.normpath(str(translated))
    base = os.path.normpath(str(root))
    prefix = base.rstrip(os.sep) + os.sep
    if not normalized.startswith(prefix):
        return False
    relative = normalized[len(prefix) :]
    build = os.path.normpath(BUILD_DIR)
    if relative == build or relative.startswith(build + os.sep):
        return True
    if relative.split(os.sep, 1)[0] in SERVED_ROOTS:
        return True
    files = {os.path.normpath(name) for name in SERVED_FILES}
    files |= {os.path.join(INDEX_DIR, name) for name in INDEX_FILES}
    if relative in files:
        return True
    folder, _, name = relative.replace(os.sep, "/").partition("/")
    return folder == INDEX_DIR and bool(SHARD.fullmatch(name))


def _host_names(hosts) -> frozenset[str]:  # noqa: ANN001 - any iterable of str
    return frozenset(h.strip().strip("[]").lower() for h in hosts if h.strip())


class GzipHandler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    #: The headers and the body are two writes. Unbuffered and with Nagle on,
    #: as the stdlib has it, the second waited for the client's delayed ACK:
    #: 43 ms on every small response of a kept-alive connection.
    wbufsize = -1
    disable_nagle_algorithm = True

    #: The Host names answered; `make_server` widens it per server.
    allowed_hosts = _host_names(ALLOWED_HOSTS)

    #: Python 3.11's own table has neither, so on a host without a mime.types
    #: that lists them (python:3.11-slim, for one) every portrait and font
    #: went out as application/octet-stream. scripts/smoke_check.py asks for
    #: both types, against the container in CI.
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".webp": "image/webp", ".woff2": "font/woff2"}

    def translate_path(self, path: str) -> str:
        """Map a public URL to the file it names (issue #184).

        `data/…` and `portraits/…` are their repository directories,
        `/docs/concept-map.json` its file, the index files and
        `/field-labels.json` the generated files in `dashboard/`, a page route
        (`is_route`) the built index.html, and `/mcp`, without the redirect to
        `/mcp/`, the page about it. Everything else is the Astro output, so `/` is the page and a source path such as
        `/frontend/src/…` or `/scripts/…` is looked up inside the build and
        is not found. The stdlib normalizes first, so encoded traversals cannot
        escape. A missing build must not fall back to serving the retired MVP
        page in `dashboard/`, and it cannot: that directory is not a root.
        """
        root = Path(self.directory)
        if is_route(path):
            return str(root / BUILD_DIR / "index.html")
        if is_mcp(path):
            return str(root / BUILD_DIR / "mcp" / "index.html")
        translated = Path(super().translate_path(path))
        relative = translated.relative_to(root)
        name = relative.as_posix()
        # A dot file under data/ is not data: scripts/unpack_corpus.py keeps
        # 2.4 GB in one while it runs, which one request read into memory.
        hidden = any(part.startswith(".") for part in relative.parts)
        if (relative.parts[:1] and relative.parts[0] in SERVED_ROOTS and not hidden) or name in SERVED_FILES:
            return str(translated)
        if name in INDEX_FILES or SHARD.fullmatch(name):
            return str(root / INDEX_DIR / name)
        return str(root / BUILD_DIR / relative)

    def log_message(self, fmt: str, *args: object) -> None:
        # One line per request, without the stock double-quoting noise.
        sys.stderr.write(f"{self.address_string()} {fmt % args}\n")

    def _refuse(self, code: int, why: str) -> None:
        self.send_error(code, why)

    def _answer(self, status: int, content_type: str = "", body: bytes = b"", **headers: str) -> None:
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _not_found(self) -> None:
        """404: the site's own page for a browser, a line for anything else."""
        if "text/html" in self.headers.get("Accept", "").lower():
            try:
                coding, body = self._representation(Path(self.directory) / NOT_FOUND_PAGE)
            except OSError:
                pass
            else:
                encoding = {"Content-Encoding": coding} if coding else {}
                self._answer(404, "text/html", body, Vary="Accept, Accept-Encoding", **encoding)
                return
        self._refuse(404, "File not found")

    def _host(self) -> str:
        return (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()

    def _guard(self) -> bool:
        """True when the request may be served; otherwise it is answered."""
        # Nothing here reads a body, so its bytes would be taken for the next
        # request on this connection, which behind a proxy is another
        # visitor's: they got the answer to whatever the body asked for. Every
        # error closes the connection, and the leftover bytes go with it. The
        # stdlib stops reading the headers at a line that is not one and takes
        # the rest for the payload, where a Content-Length would go unseen.
        lengths = self.headers.get_all("Content-Length", [])
        if "Transfer-Encoding" in self.headers or any(length.strip() != "0" for length in lengths) or self.headers.get_payload():
            self._refuse(400, "A request here has no body")
            return False
        host = self._host()
        if host and host not in self.allowed_hosts:
            self._refuse(403, "This server does not answer for that host")
            return False
        # The base is `os.getcwd()` because that is what `translate_path`
        # itself joins against; anything else and the two disagree the moment
        # either path crosses a symlink (macOS's /var -> /private/var, for
        # one).
        if not _is_served(Path(self.translate_path(self.path)), Path(os.getcwd())):
            self._refuse(403, "Only the site, data/, portraits/ and the index are served")
            return False
        return True

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def _redirect_directory(self, translated: Path) -> bool:
        """301 to `path/` for a directory asked for without the slash.

        The stock server does this and the gzip branch used to bypass it by
        rewriting to `index.html` in place — which served the page under a
        base URL one level too high, so its first fetch 404'd and it blamed
        the user's working directory (issue #160).
        """
        parts = self.path.split("?", 1)
        if not os.path.isdir(translated) or parts[0].endswith("/"):
            return False
        self.send_response(301)
        self.send_header("Location", parts[0] + "/" + ("?" + parts[1] if len(parts) > 1 else ""))
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        """Answer a GET, and a HEAD with the same headers and no body."""
        if not self._guard():
            return
        if is_mcp(self.path) and "text/event-stream" in self.headers.get("Accept", "").lower():
            # An older client asking for a stream of notifications, which 405
            # tells it there is none of. A browser gets the page.
            self._answer(405, Allow="GET, POST")
            return
        path = Path(self.translate_path(self.path))
        # Under its own name the page for a missing address is missing too.
        person = named_person(self.path, Path(self.directory))
        if path == Path(self.directory) / NOT_FOUND_PAGE or person == {}:
            self._not_found()
            return
        if self._redirect_directory(path):
            return
        if os.path.isdir(path):
            path = path / "index.html"
        try:
            mtime = path.stat().st_mtime
            # Before the body is read and again after it: only between two
            # equal answers are the bytes the ones the hash is of. A rollback
            # brings back a version whose address open tabs still have.
            version = content_hash(path) if is_versioned(self.path) else None
            if is_route(self.path):
                coding, body = self._routed_page(path, person)
            else:
                coding, body = self._representation(path)
        except (OSError, ValueError):
            # Missing or unreadable, or a name no file can have: a NUL, a
            # segment over 255 bytes. A directory has no listing either: one
            # of `data/` would name 55 elections.
            self._not_found()
            return

        links = last_modified = ""
        if path.suffix == ".html":
            # No Last-Modified: the page changes with index.html and with the
            # index its links name, and one date cannot show that either went
            # back. It is 3 KB, so sending it again costs what a 304 does.
            links = preload_header(self.path, Path(self.directory) / INDEX_DIR)
        else:
            last_modified = formatdate(mtime, usegmt=True)
        etag = f'W/"{hashlib.blake2s(body + links.encode(), digest_size=8).hexdigest()}"'
        unchanged = self._not_modified(etag, last_modified)

        self.send_response(304 if unchanged else 200)
        if not unchanged:
            self.send_header("Content-Type", self.guess_type(str(path)))
            self.send_header("Content-Length", str(len(body)))
            if coding:
                self.send_header("Content-Encoding", coding)
        self.send_header("ETag", etag)
        if last_modified:
            self.send_header("Last-Modified", last_modified)
        if links:
            self.send_header("Link", links)
        # Here and not in end_headers: only a 200 or a 304 is cacheable. An
        # error under `_astro/` marked immutable would pin a missing-asset 404
        # at the edge for a year, and the redirects are cheap enough to ask
        # for every time.
        current = version if version and content_hash(path) == version else None
        self.send_header("Cache-Control", cache_control(self.path, current))
        if path.suffix.lower() in COMPRESSIBLE_SUFFIXES:
            # The body depends on Accept-Encoding for everything this server
            # compresses, so a shared cache must key on it.
            self.send_header("Vary", "Accept-Encoding")
        self.end_headers()
        if not unchanged and self.command != "HEAD":
            self.wfile.write(body)

    do_HEAD = do_GET

    def _base(self) -> str:
        """The site's address as the visitor has it; `Host` has been checked."""
        return f"{'http' if self._host() in ALLOWED_HOSTS else 'https'}://{self.headers.get('Host', '')}"

    def handle_expect_100(self) -> bool:
        """Leave the go-ahead to `do_POST`, once it wants the body."""
        return True

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        """Answer an MCP client; no other address takes a POST.

        `_guard` says why a body is dangerous on a connection a proxy keeps.
        Here it is read to its last byte, and the connection closes behind it
        whatever happened. Its end has to be told by one Content-Length or,
        from clients that write it as they go (the .NET ones), by chunks:
        given both, two servers may each believe another.
        """
        self.close_connection = True
        if not is_mcp(self.path):
            self._refuse(405, "Only /mcp takes a POST")
            return
        lengths = self.headers.get_all("Content-Length", [])
        codings = self.headers.get_all("Transfer-Encoding", [])
        chunked = self.request_version == "HTTP/1.1" and not lengths and [coding.strip().lower() for coding in codings] == ["chunked"]
        told = len(lengths) == 1 and not codings and re.fullmatch("[0-9]{1,18}", lengths[0])
        if self.headers.get_payload() or not (chunked or told):
            self._refuse(411, "Say the length of the body in one Content-Length, or send it chunked")
            return
        host = self._host()
        origin = re.sub(r"^\w+://|:\d+$", "", self.headers.get("Origin") or "").strip("[]").lower()
        # A page elsewhere may not read this through the browser of whoever
        # runs it on their own machine. The public site has nothing to protect
        # from other pages: it answers everybody with the same public data.
        if host not in self.allowed_hosts or (origin and host in ALLOWED_HOSTS and origin not in self.allowed_hosts):
            self._refuse(403, "This server does not answer for that host")
            return
        if self.headers.get_content_type() != "application/json":
            self._refuse(415, "Send application/json")
            return
        length = 0 if chunked else int(lengths[0])
        if length > MCP_MAX_BODY:
            self._refuse(413, "The body is too large")
            return
        self.connection.settimeout(MCP_BODY_TIMEOUT)
        if self.request_version == "HTTP/1.1" and self.headers.get("Expect", "").lower() == "100-continue":
            self.wfile.write(b"HTTP/1.1 100 Continue\r\n\r\n")
            self.wfile.flush()
        try:
            body = read_chunked(self.rfile, MCP_MAX_BODY) if chunked else self.rfile.read(length)
        except ValueError:
            self._refuse(400, "Not a chunked body")
            return
        except OverflowError:
            self._refuse(413, "The body is too large")
            return
        self.connection.settimeout(self.timeout)
        if len(body) < length:
            return
        status, answer = mcp_server.respond(body, self.headers.get, Path(os.getcwd()), self._base())
        # ASCII with escapes: an id echoed back may hold what UTF-8 cannot.
        self._answer(status, "application/json" if answer else "", json.dumps(answer).encode() if answer else b"", Connection="close")

    def _routed_page(self, path: Path, person: dict | None) -> tuple[str, bytes]:
        """The page with this address's own head, and its coding."""
        body = fill_head(_read(path).decode(), *page_head(self.path, person, Path(self.directory))).encode()
        if "gzip" not in accepted_encodings(self.headers.get("Accept-Encoding", "")):
            return "", body
        # Without the time in it, which would change the ETag every second.
        return "gzip", gzip.compress(body, compresslevel=6, mtime=0)

    def _representation(self, path: Path) -> tuple[str, bytes]:
        """The best body this client accepts, with its coding ("" for none)."""
        if path.suffix.lower() in COMPRESSIBLE_SUFFIXES:
            accepted = accepted_encodings(self.headers.get("Accept-Encoding", ""))
            ready = precompressed(path, accepted)
            if ready:
                coding, sibling = ready
                return coding, _read(sibling)
            if "gzip" in accepted:
                return "gzip", _gzipped(path)
        return "", path.read_bytes()

    def _not_modified(self, etag: str, last_modified: str) -> bool:
        # RFC 9110 13.2.2: an If-None-Match decides alone. Behind Cloudflare
        # the ETag often never reaches the browser (it is dropped when the edge
        # recompresses to brotli), so If-Modified-Since is what usually carries
        # the revalidation. It must be the very date this server would send,
        # not just as new: a rollback puts older files back, and "nothing newer
        # here" kept a browser on the ones it had fetched before it.
        # The tags compare weakly, as the RFC prescribes for this header, so a
        # proxy that strips the `W/` still matches.
        match = self.headers.get("If-None-Match")
        if match is not None:
            if match.strip() == "*":
                return True
            tags = {tag.strip().removeprefix("W/") for tag in match.split(",")}
            return etag.removeprefix("W/") in tags
        return bool(last_modified) and self.headers.get("If-Modified-Since") == last_modified


class Server(ThreadingHTTPServer):
    #: The stdlib's 5 let about ten connections at once through; the kernel
    #: dropped the rest and the clients tried again after 1 s, then 2 and 4.
    #: A proxy opens that many for one person page. The kernel caps this at
    #: its own limit (somaxconn, 4096 on Linux).
    request_queue_size = 512

    def handle_error(self, request, client_address) -> None:  # noqa: ANN001 - stdlib signature
        # A visitor who closed the tab mid-download is not a fault of ours.
        error = sys.exc_info()[1]
        if isinstance(error, ConnectionError):
            sys.stderr.write(f"{client_address[0]} disconnected: {error}\n")
        else:
            super().handle_error(request, client_address)


def parse_args(argv: list[str] | None = None, environ=os.environ) -> argparse.Namespace:  # noqa: ANN001 - a mapping
    """The listen address and extra Host names, a flag winning over its env."""
    parser = argparse.ArgumentParser(description="Serve the site, the index, data/ and portraits/.")
    parser.add_argument("port", nargs="?", type=int, default=int(environ.get("VRK_PORT") or DEFAULT_PORT))
    parser.add_argument("--bind", default=environ.get("VRK_BIND") or DEFAULT_BIND, help=f"default {DEFAULT_BIND}")
    parser.add_argument(
        "--allow-host",
        action="append",
        dest="allow_hosts",
        metavar="NAME",
        help="a Host name to answer besides the loopback ones; repeatable or comma-separated",
    )
    args = parser.parse_args(argv)
    given = args.allow_hosts if args.allow_hosts is not None else [environ.get("VRK_ALLOW_HOSTS", "")]
    args.allow_hosts = sorted(_host_names(name for item in given for name in item.split(",")))
    return args


def make_server(bind: str = DEFAULT_BIND, port: int = DEFAULT_PORT, allow_hosts=()) -> Server:  # noqa: ANN001
    handler = type("Handler", (GzipHandler,), {"allowed_hosts": GzipHandler.allowed_hosts | _host_names(allow_hosts)})
    return Server((bind, port), handler)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    # npm's working directory is frontend/; resolving relative to this script
    # makes direct invocation and npm run preview behave identically.
    os.chdir(Path(__file__).resolve().parents[1])
    if not Path("frontend/dist/index.html").is_file():
        print("Astro build not found. Run: cd frontend && npm ci && npm run build", file=sys.stderr)
    if not Path(INDEX_DIR, VERSION_FILE).is_file():
        print("Person index not found. After obtaining the corpus, run: python3 scripts/build_person_index.py", file=sys.stderr)
    server = make_server(args.bind, args.port, args.allow_hosts)
    also = f", also as {', '.join(args.allow_hosts)}" if args.allow_hosts else ""
    print(
        f"Serving the site, the index and {', '.join(name + '/' for name in SERVED_ROOTS)}"
        f" at http://{args.bind}:{args.port}/{also} (br/gzip on; Ctrl-C stops)",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
