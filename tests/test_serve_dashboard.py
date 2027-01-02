"""The dashboard's local server, which had no tests at all (issue #160).

Every assertion here was a probe against the running server first: it handed
out the whole repository root with listings, answered `/dashboard` with 200
instead of 301 (so the page loaded under a base URL one level too high and
then blamed the user's working directory), checked no `Host`, sent no
`Last-Modified` or `ETag` on the gzip branch, and cleared its whole cache at
512 entries.

The server is started for real on an ephemeral port over a temporary root, so
what is asserted is what a browser gets.
"""

from __future__ import annotations

import base64
import contextlib
import http.client
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
import unittest.mock
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

_spec = importlib.util.spec_from_file_location(
    "serve_dashboard", REPO_ROOT / "scripts" / "serve_dashboard.py"
)
serve = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(serve)
import person_index_files  # noqa: E402 - serve_dashboard puts scripts/ on the path


class ServerTests(unittest.TestCase):
    VERSION = {"build": "b1", "tables": "t1", "list": "l1", "workplaces": "w1", "figures": "f1", "order": "o1", "people": {"0a": "aa", "6e": "ee"}}

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        (cls.root / "dashboard").mkdir()
        build = cls.root / "frontend" / "dist"
        (build / "_astro").mkdir(parents=True)
        (build / "index.html").write_text(
            '<html><body>Astro dashboard<script type="module" src="/_astro/app.js"></script></body></html>',
            encoding="utf-8",
        )
        (build / "404.html").write_text("<html><body>Puslapis nerastas</body></html>", encoding="utf-8")
        (build / "_astro" / "app.js").write_text('console.log("Astro bundle");', encoding="utf-8")
        (build / "_astro" / "ubuntu.woff2").write_bytes(b"wOF2")
        (build / "_astro" / "app.css").write_text('body { color: #1b313f; }', encoding="utf-8")
        # A forgotten MVP file must never shadow the maintained build.
        (cls.root / "dashboard" / "index.html").write_text("retired MVP", encoding="utf-8")
        (cls.root / "frontend" / "src").mkdir()
        (cls.root / "frontend" / "src" / "private.js").write_text("source only", encoding="utf-8")
        # The split index (issue #186), with the stale whole file an old
        # checkout still holds: it is no longer served.
        for part, name in serve.VERSIONED_FILES.items():
            (cls.root / "dashboard" / name).write_text(
                json.dumps({"build": "b1", "part": part, "n": ["Vardenė PAVARDENĖ"] * 200}), encoding="utf-8"
            )
        (cls.root / "dashboard" / "people-version.json").write_text(json.dumps(cls.VERSION), encoding="utf-8")
        (cls.root / "dashboard" / "people").mkdir()
        (cls.root / "dashboard" / "people" / "0a.json").write_text('{"people": {}}', encoding="utf-8")
        (cls.root / "dashboard" / "people" / "notes.json").write_text("{}", encoding="utf-8")
        (cls.root / "dashboard" / "people.json").write_text('{"people": []}', encoding="utf-8")
        (cls.root / "data" / "2016-seimo").mkdir(parents=True)
        (cls.root / "data" / "2016-seimo" / "x-2016-seimo.json").write_text("{}", encoding="utf-8")
        (cls.root / "data" / ".unpacking.sqlite").write_bytes(b"secret")
        (cls.root / "docs").mkdir()
        (cls.root / "docs" / "concept-map.json").write_text("{}", encoding="utf-8")
        (cls.root / "docs" / "DASHBOARD.md").write_text("# not for the page\n", encoding="utf-8")
        (cls.root / "dashboard" / "field-labels.json").write_text('{"turtas": "Turtas"}', encoding="utf-8")
        (cls.root / "dashboard" / "merge-review.csv").write_text("pid,pid\n", encoding="utf-8")
        (cls.root / "portraits").mkdir()
        (cls.root / "portraits" / "p0123456789ab.webp").write_bytes(b"RIFF\x04\x00\x00\x00WEBP")
        # What the server must not serve.
        (cls.root / ".git").mkdir()
        (cls.root / ".git" / "config").write_text("[core]\n", encoding="utf-8")
        (cls.root / "conftest.py").write_text("# secret\n", encoding="utf-8")
        (cls.root / "scraper").mkdir()
        (cls.root / "scraper" / "person_overrides.json").write_text("{}", encoding="utf-8")
        (cls.root / "scripts").mkdir()
        (cls.root / "scripts" / "serve_dashboard.py").write_text("# source\n", encoding="utf-8")
        (cls.root / "frontend" / "astro.config.mjs").write_text("// config\n", encoding="utf-8")

        cls._cwd = os.getcwd()
        os.chdir(cls.root)

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), serve.GzipHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        os.chdir(cls._cwd)
        cls._tmp.cleanup()

    def get(self, path, headers=None, method="GET"):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(method, path, headers=headers or {})
            response = connection.getresponse()
            body = response.read()
            return response.status, dict(response.getheaders()), body
        finally:
            connection.close()

    GZIP = {"Accept-Encoding": "gzip"}

    # -- what is served -----------------------------------------------------

    def test_the_site_root_is_the_page(self):
        # Issue #184: `/` used to 302 to `/dashboard/`.
        status, _, body = self.get("/", self.GZIP)
        self.assertEqual(status, 200)
        self.assertIn(b"Astro dashboard", __import__("gzip").decompress(body))
        for path in ("/index.html", "/?view=review"):
            with self.subTest(path):
                status, _, body = self.get(path)
                self.assertEqual(status, 200)
                self.assertIn(b"Astro dashboard", body)

    def test_the_page_names_the_files_its_url_reads(self):
        _, headers, _ = self.get("/asmuo/ona-p0a1d6eb067f0", self.GZIP)
        self.assertIn("</people/0a.json?v=aa>; rel=preload; as=fetch; crossorigin", headers["Link"])
        self.assertNotIn("people-list", headers["Link"])
        # Only the page has them.
        self.assertIsNone(self.get("/people-list.json", self.GZIP)[1].get("Link"))

    def test_a_page_whose_index_or_build_went_back_is_sent_again(self):
        # A rebuilt index names other files, so the page itself has changed,
        # and so has one from an older image. Either can be the older of the
        # two files the page is made of, so no date can stand for both: the
        # page has none, and a browser that kept one gets no 304 for it.
        page = "/asmuo/ona-p0a1d6eb067f0"
        version = self.root / "dashboard" / "people-version.json"
        html = self.root / "frontend" / "dist" / "index.html"
        _, headers, _ = self.get(page, self.GZIP)
        self.assertNotIn("Last-Modified", headers)
        self.assertEqual(self.get(page, {**self.GZIP, "If-None-Match": headers["ETag"]})[0], 304)
        for path, other in ((version, json.dumps({**self.VERSION, "tables": "t2"})), (html, "<html>build A</html>")):
            text, stat = path.read_text(encoding="utf-8"), path.stat()
            dates = {serve.formatdate(file.stat().st_mtime, usegmt=True) for file in (version, html)}
            try:
                path.write_text(other, encoding="utf-8")
                os.utime(path, (stat.st_atime - 60, stat.st_mtime - 60))
                for encoding in (self.GZIP, {}):
                    for validator in ({"If-None-Match": headers["ETag"]}, *({"If-Modified-Since": date} for date in dates)):
                        with self.subTest(path=path.name, encoding=encoding, validator=validator):
                            self.assertEqual(self.get(page, {**encoding, **validator})[0], 200)
            finally:
                path.write_text(text, encoding="utf-8")
                os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))

    def test_a_page_without_an_index_is_still_served(self):
        version = self.root / "dashboard" / "people-version.json"
        moved = version.with_name("moved.json")
        version.rename(moved)
        try:
            status, headers, body = self.get("/", self.GZIP)
        finally:
            moved.rename(version)
        self.assertEqual(status, 200)
        self.assertIsNone(headers.get("Link"))

    def test_the_index_and_labels_are_served_beside_the_page(self):
        # They stay in dashboard/ on disk, where every builder writes them.
        status, _, body = self.get("/field-labels.json")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"turtas": "Turtas"})
        for part, name in serve.VERSIONED_FILES.items():
            with self.subTest(part):
                status, _, body = self.get(f"/{name}")
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)["part"], part)
        status, _, body = self.get("/people-version.json")
        self.assertEqual(json.loads(body), self.VERSION)
        status, _, body = self.get("/people/0a.json")
        self.assertEqual((status, json.loads(body)), (200, {"people": {}}))
        # Nothing but the 256 names is a person file, and none is listed.
        for path in ("/people/0b.json", "/people/notes.json", "/people/0A.json", "/people/", "/people", "/dashboard/people/0a.json"):
            with self.subTest(path):
                self.assertEqual(self.get(path)[0], 404)
        # The whole index is not written any more; a stale copy stays dark.
        self.assertEqual(self.get("/people.json")[0], 404)

    def test_bundled_javascript_and_css_use_the_dashboard_asset_urls(self):
        for filename, marker, mime in (
            ("app.js", b"Astro bundle", "javascript"),
            ("app.css", b"#1b313f", "text/css"),
        ):
            with self.subTest(filename):
                path = f"/_astro/{filename}"
                status, headers, compressed = self.get(path, self.GZIP)
                self.assertEqual(status, 200)
                self.assertIn(mime, headers["Content-Type"])
                self.assertIn(marker, __import__("gzip").decompress(compressed))
                status, _, body = self.get(path, method="HEAD")
                self.assertEqual(status, 200)
                self.assertEqual(body, b"")
                status, headers, raw = self.get(path)
                self.assertEqual(status, 200)
                self.assertNotIn("Content-Encoding", headers)
                self.assertIn(marker, raw)

    def test_retired_html_does_not_shadow_the_astro_build(self):
        for path in ("/index.html", "/dashboard/index.html", "/asmuo/x"):
            with self.subTest(path):
                _, _, body = self.get(path)
                self.assertNotIn(b"retired MVP", body)
        status, _, body = self.get("/index.html")
        self.assertIn(b"Astro dashboard", body)

    def test_frontend_source_and_build_paths_are_not_public_urls(self):
        # The build is the root now, so these resolve inside it and miss.
        for path in (
            "/frontend/src/private.js",
            "/frontend/dist/index.html",
            "/frontend/astro.config.mjs",
            "/frontend/../frontend/src/private.js",
        ):
            with self.subTest(path):
                status, _, body = self.get(path)
                self.assertEqual(status, 404)
                self.assertNotIn(b"source only", body)
                self.assertNotIn(b"Astro dashboard", body)

    def test_the_index_is_gzipped(self):
        status, headers, body = self.get("/people-list.json", self.GZIP)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Encoding"], "gzip")
        decoded = __import__("gzip").decompress(body)
        self.assertEqual(len(json.loads(decoded)["n"]), 200)
        self.assertLess(len(body), len(decoded), "gzip must actually compress it")

    def test_a_record_and_the_concept_map(self):
        for path in ("/data/2016-seimo/x-2016-seimo.json", "/docs/concept-map.json"):
            with self.subTest(path):
                self.assertEqual(self.get(path, self.GZIP)[0], 200)

    def test_an_uncompressed_client_still_gets_the_file(self):
        status, headers, body = self.get("/people-list.json")
        self.assertEqual(status, 200)
        self.assertNotIn("Content-Encoding", headers)
        self.assertEqual(len(json.loads(body)["n"]), 200)

    # -- what is not --------------------------------------------------------

    def test_no_repository_path_outside_the_served_set(self):
        # The server used to answer all of these 200. With the build at the
        # root (issue #184) every one resolves inside frontend/dist and 404s,
        # the retired /dashboard/ URLs included: the page was never published
        # there, so they are not redirected.
        for path in (
            "/.git/config",
            "/conftest.py",
            "/scraper/person_overrides.json",
            "/scripts/serve_dashboard.py",
            "/docs/DASHBOARD.md",
            "/merge-review.csv",
            "/dashboard/merge-review.csv",
            "/dashboard/people.json",
            "/dashboard/index.html",
            "/dashboard/",
            # The unpack script's working copy, 2.4 GB of it.
            "/data/.unpacking.sqlite",
            "/data/2016-seimo/../.unpacking.sqlite",
            "/data/%2eunpacking.sqlite",
        ):
            for method in ("GET", "HEAD"):
                with self.subTest(path=path, method=method):
                    status, _, body = self.get(path, self.GZIP, method=method)
                    self.assertEqual(status, 404)
                    for secret in (b"[core]", b"secret", b"source", b"pid,pid", b"not for the page"):
                        self.assertNotIn(secret, body)

    def test_the_guard_refuses_what_translate_path_would_not_produce(self):
        # Defence in depth: the guard re-checks each destination, so a
        # mapping mistake fails closed.
        root = Path("/srv/vrk")
        for path, served in (
            ("frontend/dist/index.html", True),
            ("frontend/dist/_astro/app.js", True),
            ("data/2016-seimo/x.json", True),
            ("portraits/p0123456789ab.webp", True),
            ("docs/concept-map.json", True),
            ("dashboard/people-list.json", True),
            ("dashboard/people-tables.json", True),
            ("dashboard/people-workplaces.json", True),
            ("dashboard/people-figures.json", True),
            ("dashboard/people-list-order.json", True),
            ("dashboard/people/0a.json", True),
            ("dashboard/people/0a.json.br", False),
            ("dashboard/people/notes.json", False),
            ("dashboard/people", False),
            ("dashboard/people-version.json", True),
            ("dashboard/people.json", False),
            ("dashboard/people-list.json.br", False),
            ("dashboard/field-labels.json", True),
            ("dashboard/merge-review.csv", False),
            ("dashboard/index.html", False),
            ("docs/DASHBOARD.md", False),
            ("frontend/src/private.js", False),
            ("frontend/distx/index.html", False),
            ("scripts/serve_dashboard.py", False),
            (".git/config", False),
            ("", False),
        ):
            with self.subTest(path):
                self.assertEqual(serve._is_served(root / path, root), served)
        self.assertFalse(serve._is_served(Path("/etc/passwd"), root))

    def test_a_directory_gets_no_listing(self):
        # `/` listed `.claude/`, `.git`, `.run-state/`, `samples-full/`, …
        self.assertEqual(self.get("/data/", self.GZIP)[0], 404)
        self.assertEqual(self.get("/data/2016-seimo/", self.GZIP)[0], 404)

    def test_a_foreign_host_is_refused(self):
        # Nothing checked `Host`, so a page the user visits in the same
        # browser could read the served root as same-origin after a DNS
        # rebind.
        for path in ("/people-list.json", "/asmuo/x"):
            with self.subTest(path):
                status, _, _ = self.get(path, {**self.GZIP, "Host": "evil.example.com"})
                self.assertEqual(status, 403)
        for host in ("127.0.0.1", f"127.0.0.1:{self.port}", "localhost", f"localhost:{self.port}"):
            with self.subTest(host):
                self.assertEqual(self.get("/", {**self.GZIP, "Host": host})[0], 200)

    # -- listening in a container (issue #186) -------------------------------

    def serve(self, *args, **kwargs):
        """Start `make_server(...)` on a free port; returns its port."""
        server = serve.make_server(*args, **kwargs)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server, server.server_address[1]

    def get_from(self, port, path, host):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            connection.request("GET", path, headers={**self.GZIP, "Host": host})
            response = connection.getresponse()
            response.read()
            return response.status, dict(response.getheaders())
        finally:
            connection.close()

    def test_the_default_server_answers_loopback_names_only(self):
        server, port = self.serve(port=0)
        self.assertEqual(server.server_address[0], "127.0.0.1")
        self.assertEqual(self.get_from(port, "/", "vrk.viespirkiai.org")[0], 403)
        self.assertEqual(self.get_from(port, "/", "localhost")[0], 200)

    def test_an_allowed_host_is_served_beside_the_loopback_names(self):
        _, port = self.serve(port=0, allow_hosts=["VRK.viespirkiai.org"])
        for host in ("vrk.viespirkiai.org", "vrk.viespirkiai.org:443", "Vrk.Viespirkiai.org", "localhost", "127.0.0.1"):
            with self.subTest(host):
                status, headers = self.get_from(port, "/people-list.json", host)
                self.assertEqual(status, 200)
                self.assertEqual(headers["Content-Encoding"], "gzip")
        self.assertEqual(self.get_from(port, "/", "evil.example.com")[0], 403)
        # The widening is per server: the stock handler is untouched.
        self.assertNotIn("vrk.viespirkiai.org", serve.GzipHandler.allowed_hosts)

    def test_a_burst_of_connections_fits_the_queue(self):
        # At the stdlib's 5 the kernel dropped connections from about ten at
        # once, and each waited 1 s or more to try again.
        server, _ = self.serve(port=0)
        self.assertGreaterEqual(server.request_queue_size, 128)

    def test_a_client_that_left_is_one_line_in_the_log(self):
        # It was a 25-line traceback, for every tab closed mid-download.
        server, _ = self.serve(port=0)
        for error, lines in ((BrokenPipeError(32, "Broken pipe"), 1), (ConnectionResetError(54, "reset by peer"), 1), (KeyError("bug"), None)):
            with self.subTest(error), contextlib.redirect_stderr(io.StringIO()) as log:
                try:
                    raise error
                except Exception:  # noqa: BLE001 - as the stdlib's request loop does
                    server.handle_error(None, ("10.0.0.7", 1234))
                if lines:
                    self.assertEqual(log.getvalue().count("\n"), lines, log.getvalue())
                    self.assertIn("10.0.0.7 disconnected", log.getvalue())
                else:
                    self.assertIn("Traceback", log.getvalue())

    def test_a_bind_of_all_interfaces_is_honoured(self):
        server, port = self.serve("0.0.0.0", 0, ["vrk.viespirkiai.org"])
        self.assertEqual(server.server_address[0], "0.0.0.0")
        self.assertEqual(self.get_from(port, "/", "vrk.viespirkiai.org")[0], 200)

    def test_listen_options_from_flags_and_env(self):
        args = serve.parse_args([], environ={})
        self.assertEqual((args.bind, args.port, args.allow_hosts), ("127.0.0.1", 8791, []))
        env = {"VRK_BIND": "0.0.0.0", "VRK_PORT": "8080", "VRK_ALLOW_HOSTS": "vrk.viespirkiai.org, b.example ,"}
        args = serve.parse_args([], environ=env)
        self.assertEqual((args.bind, args.port, args.allow_hosts), ("0.0.0.0", 8080, ["b.example", "vrk.viespirkiai.org"]))
        args = serve.parse_args(["9000", "--bind", "10.0.0.2", "--allow-host", "a.example", "--allow-host", "c,d"], environ=env)
        self.assertEqual((args.bind, args.port, args.allow_hosts), ("10.0.0.2", 9000, ["a.example", "c", "d"]))

    def test_traversal_stays_blocked(self):
        for path in (
            "/dashboard/../conftest.py",
            "/../conftest.py",
            "/dashboard/%2e%2e/conftest.py",
            "/%2e%2e/conftest.py",
            "/data/../conftest.py",
            "/portraits/%2e%2e/conftest.py",
            "/docs/../conftest.py",
            "/_astro/../../../conftest.py",
        ):
            with self.subTest(path):
                status, _, body = self.get(path, self.GZIP)
                self.assertNotEqual(status, 200)
                self.assertNotIn(b"secret", body)

    def test_head_describes_what_get_sends(self):
        # HEAD went to the stdlib, which gave the uncompressed length, no
        # Content-Encoding and no ETag.
        for path in (
            "/",
            "/asmuo/ona-p0a1d6eb067f0",
            "/people-list.json",
            "/data/2016-seimo/x-2016-seimo.json",
            "/portraits/p0123456789ab.webp?v=1",
            "/_astro",
            "/conftest.py",
        ):
            for request in (self.GZIP, {}, {**self.GZIP, "If-None-Match": "*"}):
                with self.subTest(path=path, request=request):
                    status, headers, body = self.get(path, request)
                    head = self.get(path, request, method="HEAD")
                    for each in (headers, head[1]):
                        each.pop("Date")
                    self.assertEqual(head, (status, headers, b""))
                    self.assertEqual(int(headers.get("Content-Length", 0)), len(body))

    # -- requests no page makes ---------------------------------------------

    def raw(self, request: bytes) -> bytes:
        """Everything the server answers on one connection, until it closes it."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as connection:
            connection.sendall(request)
            return b"".join(iter(lambda: connection.recv(65536), b""))

    def test_a_request_with_a_body_closes_the_connection(self):
        # The body was left unread and taken for the next request. Behind a
        # proxy, which keeps its connections, that one is another visitor's:
        # they got the stylesheet for their /people-list.json?v=<hash>,
        # marked immutable.
        smuggled = b"GET /_astro/app.css HTTP/1.1\r\nHost: localhost\r\nX-Swallow: "
        following = b"GET /people-list.json HTTP/1.1\r\nHost: localhost\r\n\r\n"
        length = b"Content-Length: %d\r\n" % len(smuggled)
        for method in (b"GET", b"HEAD"):
            for headers in (
                length,
                b"Content-Length: 0\r\n" + length,
                b"Transfer-Encoding: chunked\r\n",
                # Lines the stdlib's parser gives up at, with what follows them.
                length.replace(b":", b" :"),
                b"not a header\r\n" + length,
                b"X: a\rb\r\n" + length,
            ):
                with self.subTest(method=method, headers=headers):
                    answer = self.raw(
                        method + b" /people-version.json HTTP/1.1\r\nHost: localhost\r\n" + headers + b"\r\n" + smuggled + following
                    )
                    self.assertTrue(answer.startswith(b"HTTP/1.1 400 "), answer[:80])
                    self.assertIn(b"\r\nConnection: close\r\n", answer)
                    self.assertEqual(answer.count(b"HTTP/1.1 "), 1)
        # An empty body is none.
        self.assertEqual(self.get("/", {"Content-Length": "0"})[0], 200)

    def test_a_name_no_file_can_have_is_a_404(self):
        # is_dir() raised on the long ones and open() on the NUL, and the
        # connection closed without a status line: a 502 behind a proxy.
        long = "a" * 300
        for path in ("/%00", "/data/x%00.json", "/portraits/%00", f"/{long}", f"/data/{long}.json", "/data/" + "ą" * 130 + ".json", "/a" * 3000, "/%ed%a0%80"):
            for method in ("GET", "HEAD"):
                for encoding in (self.GZIP, {}):
                    with self.subTest(path=path[:40], method=method, encoding=encoding):
                        self.assertEqual(self.get(urllib.parse.quote(path, safe="/%"), encoding, method)[0], 404)
        # The slug of a person's link is decoration, whatever its length.
        for path in (f"/asmuo/{long}-p0a1d6eb067f0", "/asmuo/x%00"):
            with self.subTest(path[:40]):
                status, _, body = self.get(path)
                self.assertEqual(status, 200)
                self.assertIn(b"Astro dashboard", body)

    def test_a_small_response_leaves_in_one_piece(self):
        # Headers and body were two writes, and Nagle's algorithm held the
        # second until the client's delayed ACK: 43 ms on a kept connection.
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as connection:
            for _ in range(10):
                connection.sendall(b"GET /people-version.json HTTP/1.1\r\nHost: localhost\r\n\r\n")
                self.assertTrue(connection.recv(65536).endswith(json.dumps(self.VERSION).encode()))

    # -- redirects and page routes -------------------------------------------

    def test_a_directory_without_its_slash_redirects(self):
        # It answered 200 with the page, whose base URL is then one level too
        # high, so its first fetch 404'd and `bootFailed` told the user their
        # working directory was wrong.
        for path, location in (("/_astro", "/_astro/"), ("/data?x=1", "/data/?x=1")):
            with self.subTest(path):
                status, headers, _ = self.get(path, self.GZIP)
                self.assertEqual(status, 301)
                self.assertEqual(headers["Location"], location)

    # Issue #184: every view has its own path, answered with the page itself;
    # the page's router picks the view. Only those paths fall back -- a
    # mistyped asset is still a 404, and no repository root becomes reachable.

    ROUTES = (
        "/asmuo/birute-vesaite-p7d185515b624",
        "/asmuo/p7d185515b624",
        "/asmuo/nobody/",
        "/palyginti/p7d185515b624,p0123456789ab",
        "/suvestine",
        "/suvestine/",
        "/iskelejai",
        "/apreptis",
        "/pokyciai?x=1",
    )

    def test_every_route_is_answered_with_the_page(self):
        for path in self.ROUTES:
            for headers, method in ((self.GZIP, "GET"), ({}, "GET"), ({}, "HEAD")):
                with self.subTest(path=path, headers=headers, method=method):
                    status, got, body = self.get(path, headers, method)
                    got = {name.lower(): value for name, value in got.items()}
                    self.assertEqual(status, 200)
                    self.assertIn("text/html", got["content-type"])
                    self.assertEqual(got["cache-control"], "no-cache")
                    if method == "GET":
                        if headers:
                            body = __import__("gzip").decompress(body)
                        self.assertIn(b"Astro dashboard", body)

    def test_only_the_route_paths_fall_back(self):
        for path in (
            "/asmuo",
            "/asmuo/x/y",
            "/asmuo/../conftest.py",
            "/palyginti/a/b",
            "/suvestine/x",
            "/suvestines",
            "/statistika",
            "/dashboard/",
            "/dashboard",
            "/dashboard/people.json",
            "/_astro/missing.js",
            "/data/2016-seimo/missing.json",
            "/portraits/pmissing.webp",
        ):
            with self.subTest(path):
                status, headers, body = self.get(path, self.GZIP)
                self.assertEqual(status, 404)
                self.assertNotIn("Location", headers)
                self.assertNotIn(b"Astro dashboard", body)
                self.assertNotIn(b"secret", body)

    # Issue #259: the stdlib's English page, and a 200 for a person nobody is.

    BROWSER = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}

    def test_a_browser_gets_the_sites_own_404(self):
        for path in ("/nera-tokio", "/suvestine/x", "/_astro/", "/data/2016-seimo/", "/404.html"):
            for headers in (self.BROWSER, {**self.BROWSER, **self.GZIP}):
                with self.subTest(path=path, headers=headers):
                    status, got, body = self.get(path, headers)
                    if headers.get("Accept-Encoding"):
                        body = __import__("gzip").decompress(body)
                    self.assertEqual(status, 404)
                    self.assertTrue(got["Content-Type"].startswith("text/html"))
                    self.assertEqual(got["Cache-Control"], "no-store")
                    self.assertIn("Content-Security-Policy", got)
                    self.assertIn(b"Puslapis nerastas", body)
        status, got, body = self.get("/nera-tokio", self.BROWSER, "HEAD")
        self.assertEqual((status, body), (404, b""))
        self.assertGreater(int(got["Content-Length"]), 0)

    def test_what_asks_for_no_page_gets_none(self):
        for headers in ({}, {"Accept": "*/*"}, {"Accept": "application/json"}):
            with self.subTest(headers):
                status, _, body = self.get("/data/2016-seimo/missing.json", headers)
                self.assertEqual(status, 404)
                self.assertNotIn(b"Puslapis nerastas", body)

    def test_a_build_without_the_page_still_answers_404(self):
        page = self.root / serve.NOT_FOUND_PAGE
        text = page.read_text(encoding="utf-8")
        page.unlink()
        try:
            self.assertEqual(self.get("/nera-tokio", self.BROWSER)[0], 404)
        finally:
            page.write_text(text, encoding="utf-8")

    def test_route_matching(self):
        for path, expected in (
            ("/asmuo/x", True),
            ("/asmuo/x/", True),
            ("/asmuo/", True),
            ("/palyginti/a,b?x=1", True),
            ("/apreptis/", True),
            ("/asmuo", False),
            ("/asmuo/x/y", False),
            ("/apreptis/x", False),
            ("/", False),
            ("/people-list.json", False),
        ):
            with self.subTest(path):
                self.assertIs(serve.is_route(path), expected)

    # -- caching and headers -----------------------------------------------

    def test_a_conditional_request_gets_a_304(self):
        _, headers, body = self.get("/people-list.json", self.GZIP)
        etag, modified = headers["ETag"], headers["Last-Modified"]
        self.assertTrue(etag and modified)
        status, _, empty = self.get(
            "/people-list.json", {**self.GZIP, "If-None-Match": etag}
        )
        self.assertEqual(status, 304)
        self.assertEqual(empty, b"")
        status, _, _ = self.get(
            "/people-list.json", {**self.GZIP, "If-Modified-Since": modified}
        )
        self.assertEqual(status, 304)
        # Another date does not, a later one included: it is from the build
        # that was rolled back.
        for date in ("Fri, 01 Jan 2100 00:00:00 GMT", "Sat, 01 Jan 2000 00:00:00 GMT", "yesterday"):
            for encoding in (self.GZIP, {}):
                with self.subTest(date=date, encoding=encoding):
                    self.assertEqual(self.get("/people-list.json", {**encoding, "If-Modified-Since": date})[0], 200)
        # A different ETag still gets the body.
        status, _, again = self.get(
            "/people-list.json", {**self.GZIP, "If-None-Match": 'W/"0000000000000000"'}
        )
        self.assertEqual(status, 200)
        self.assertEqual(again, body)

    # Issue #186: every visit re-downloaded the 7 MB index, because the page
    # said no-store and so did the server. Hashed build assets are now cached
    # for good; everything rewritten in place is kept but revalidated.

    def test_cache_control_per_path_class(self):
        cases = {
            "/_astro/app.js": serve.IMMUTABLE_CACHE_CONTROL,
            "/_astro/app.css": serve.IMMUTABLE_CACHE_CONTROL,
            "/": "no-cache",
            "/?q=x": "no-cache",
            "/index.html": "no-cache",
            "/people-version.json": "no-cache",
            "/people-list.json": "no-cache",
            "/people-figures.json?v=0000000000000000": "no-cache",
            "/people-list-order.json?v=0000000000000000": "no-cache",
            "/people/0a.json?v=00000000": "no-cache",
            "/people-list.json?v=": "no-cache",
            "/field-labels.json": "no-cache",
            "/field-labels.json?v=x": "no-cache",
            "/data/2016-seimo/x-2016-seimo.json": "no-cache",
            "/docs/concept-map.json": "no-cache",
            # Issue #187: versioned portraits are a new URL per change.
            "/portraits/p0123456789ab.webp?v=2b7c6a62": serve.IMMUTABLE_CACHE_CONTROL,
            "/portraits/p0123456789ab.webp": "no-cache",
            "/portraits/p0123456789ab.webp?v=": "no-cache",
        }
        self.assertEqual(serve.IMMUTABLE_CACHE_CONTROL, "public, max-age=31536000, immutable")
        for path, expected in cases.items():
            # Compressed, as it is, and without the body.
            for headers, method in ((self.GZIP, "GET"), ({}, "GET"), (self.GZIP, "HEAD")):
                with self.subTest(path=path, headers=headers, method=method):
                    status, got, _ = self.get(path, headers, method)
                    self.assertEqual(status, 200)
                    self.assertEqual(got.get("Cache-Control"), expected)

    def test_web_portraits_are_served_as_webp(self):
        # Issue #187: the one image root the page fetches from, uncompressed.
        status, headers, body = self.get("/portraits/p0123456789ab.webp?v=1", self.GZIP)
        headers = {name.lower(): value for name, value in headers.items()}
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "image/webp")
        self.assertNotIn("content-encoding", headers)
        self.assertTrue(body.startswith(b"RIFF"))
        # Not from the host's mime table: python:3.11-slim has none that knows
        # `.webp` or `.woff2`, and the container sent application/octet-stream.
        with unittest.mock.patch("http.server.mimetypes.guess_type", return_value=(None, None)):
            _, headers, _ = self.get("/portraits/p0123456789ab.webp?v=1")
            self.assertEqual(self.get("/_astro/ubuntu.woff2")[1]["Content-Type"], "font/woff2")
        self.assertEqual(headers["Content-Type"], "image/webp")
        status, headers, _ = self.get("/portraits/pmissing.webp?v=1")
        self.assertEqual(status, 404)
        self.assertNotIn("Cache-Control", headers)

    def test_what_goes_out_uncompressed_is_not_kept_in_memory(self):
        # The cache counts entries, not bytes: 512 of the records' photos, up
        # to 7 MB each, took 400 MB of the container's 1 GB.
        serve._CACHE.clear()
        for path in ("/portraits/p0123456789ab.webp?v=1", "/people-list.json", "/data/2016-seimo/x-2016-seimo.json"):
            self.assertEqual(self.get(path)[0], 200)
        self.assertEqual(list(serve._CACHE), [])
        self.get("/data/2016-seimo/x-2016-seimo.json", self.GZIP)
        self.assertEqual(len(serve._CACHE), 1)
        status, _, _ = self.get("/portraits/")
        self.assertEqual(status, 404)

    def test_a_304_repeats_the_cache_control(self):
        for path in ("/people-list.json", "/_astro/app.js"):
            with self.subTest(path):
                _, headers, _ = self.get(path, self.GZIP)
                status, again, _ = self.get(
                    path, {**self.GZIP, "If-Modified-Since": headers["Last-Modified"]}
                )
                self.assertEqual(status, 304)
                self.assertEqual(again["Cache-Control"], headers["Cache-Control"])

    def test_errors_and_redirects_are_not_marked_cacheable(self):
        # An immutable 404 under _astro/ would pin a missing asset at the
        # edge for a year.
        for path in ("/_astro/missing.js", "/conftest.py", "/dashboard/", "/dashboard/_astro/app.js", "/_astro"):
            with self.subTest(path):
                status, headers, _ = self.get(path, self.GZIP)
                self.assertIn(status, (301, 302, 403, 404))
                self.assertNotIn("Cache-Control", headers)

    def test_if_modified_since_alone_revalidates(self):
        # What a browser sends from behind Cloudflare, which drops the origin
        # ETag when it recompresses: no If-None-Match, only the date.
        for path in ("/people-list.json", "/data/2016-seimo/x-2016-seimo.json"):
            for encoding in (self.GZIP, {}):
                with self.subTest(path=path, encoding=encoding):
                    _, headers, _ = self.get(path, encoding)
                    status, _, empty = self.get(
                        path, {**encoding, "If-Modified-Since": headers["Last-Modified"]}
                    )
                    self.assertEqual(status, 304)
                    self.assertEqual(empty, b"")

    def test_a_rewritten_record_is_never_answered_304(self):
        # The guarantee no-store used to buy: a record backfilled in place
        # must reach a browser holding the old copy on its next load.
        record = self.root / "data" / "2016-seimo" / "rewritten-2016-seimo.json"
        record.write_text('{"turtas": null}', encoding="utf-8")
        old = record.stat().st_mtime - 60
        os.utime(record, (old, old))
        url = "/data/2016-seimo/rewritten-2016-seimo.json"
        for encoding in (self.GZIP, {}):
            with self.subTest(encoding=encoding):
                record.write_text('{"turtas": null}', encoding="utf-8")
                os.utime(record, (old, old))
                _, headers, _ = self.get(url, encoding)
                record.write_text('{"turtas": 1200}', encoding="utf-8")
                status, _, body = self.get(
                    url, {**encoding, "If-Modified-Since": headers["Last-Modified"]}
                )
                self.assertEqual(status, 200)
                if encoding:
                    body = __import__("gzip").decompress(body)
                self.assertEqual(json.loads(body), {"turtas": 1200})

    def test_if_none_match_takes_precedence_and_compares_weakly(self):
        _, headers, _ = self.get("/people-list.json", self.GZIP)
        etag, modified = headers["ETag"], headers["Last-Modified"]
        # A mismatched tag wins over a date that alone would be a 304.
        status, _, _ = self.get(
            "/people-list.json",
            {**self.GZIP, "If-None-Match": 'W/"0000000000000000"', "If-Modified-Since": modified},
        )
        self.assertEqual(status, 200)
        # A list, and a tag a proxy stripped of its W/ prefix, both match.
        for match in (f'"aaaa", {etag}', etag.removeprefix("W/")):
            with self.subTest(match):
                status, _, _ = self.get(
                    "/people-list.json", {**self.GZIP, "If-None-Match": match}
                )
                self.assertEqual(status, 304)

    def test_every_response_carries_the_hardening_headers(self):
        for path in ("/", "/people-list.json", "/conftest.py", "/asmuo/x"):
            with self.subTest(path):
                _, headers, _ = self.get(path, self.GZIP)
                self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
                self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
                self.assertEqual(headers["Referrer-Policy"], "no-referrer")
                script_policy = next(
                    rule.strip() for rule in headers["Content-Security-Policy"].split(";")
                    if rule.strip().startswith("script-src ")
                )
                self.assertNotIn("unsafe-inline", script_policy)


class NamedPersonTests(unittest.TestCase):
    """Issue #259: a person's address is a 404 once nobody has its id."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.root = Path(cls._tmp.name)
        person = {"k": "ONA NAUJOJI|1980-01-02", "ak": ["ONA SENOJI|1980-01-02"], "n": "Ona NAUJOJI", "b": "1980-01-02", "e": [{"id": "2020-seimo", "c": "ona"}]}
        cls.pid, cls.former = (person_index_files.person_pid(key) for key in (person["k"], *person["ak"]))
        person["pid"] = cls.pid
        person_index_files.write_index({"elections": [{"id": "2020-seimo"}], "parties": {}, "people": [person]}, cls.root / "dashboard")

    def test_a_person_is_somebody_by_their_id_or_one_a_merge_replaced(self):
        for pid in (self.pid, self.former):
            for path in (f"/asmuo/{pid}", f"/asmuo/ona-{pid}/", f"/asmuo/bet-kas-{pid}?x=1"):
                with self.subTest(path):
                    self.assertEqual(serve.named_person(path, self.root)["pid"], self.pid)

    def test_an_id_nobody_has_is_nobody(self):
        # The second starts as a real id does, so its file exists.
        for pid in ("p000000000000", self.pid[:-1] + ("0" if self.pid[-1] != "0" else "1")):
            for path in (f"/asmuo/{pid}", f"/asmuo/ona-naujoji-{pid}/", f"/asmuo/%70{pid[1:]}"):
                with self.subTest(path):
                    self.assertEqual(serve.named_person(path, self.root), {})

    def test_what_only_the_page_can_tell_is_left_to_it(self):
        for path in ("/", "/suvestine", "/asmuo/ona-naujoji", "/asmuo/ONA%20SENOJI%7C1980-01-02", "/palyginti/p000000000000,p000000000001"):
            with self.subTest(path):
                self.assertIsNone(serve.named_person(path, self.root))

    def test_without_an_index_nobody_is_refused(self):
        self.assertIsNone(serve.named_person("/asmuo/p000000000000", self.root / "nowhere"))


class PageHeadTests(unittest.TestCase):
    """Issue #258: a shared link says whose page or which election it is."""

    #: As frontend/src/layouts/Layout.astro builds it; scripts/smoke_check.py
    #: asks the real build for a person's title.
    PAGE = (
        '<head><meta name="description" content="Visi"><link rel="canonical" href="https://vrk.example/">'
        '<meta property="og:title" content="Pradžia"><meta property="og:description" content="Visi">'
        '<meta property="og:url" content="https://vrk.example/"><title>Pradžia</title></head><body>Astro</body>'
    )
    YEARS = (2004, 2008, 2012, 2016, 2020, 2024)

    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        elections = [{"id": f"{y}-seimo", "name": f"{y} m. Seimo „rinkimai“ <&>", "shortName": f"{y} Seimas"} for y in cls.YEARS]
        declared = {"m": [987654, None, None, None], "r": "s"}
        ona = {"k": "ONA|1980", "ak": ["SENA|1980"], "n": 'Ona "<b>\\1</b>" ŠALNĖ', "b": "1980", "e": [{"id": e["id"], "c": "ona", **declared} for e in elections]}
        jonas = {"k": "JONAS|1970", "n": "Jonas", "b": "1970", "e": [{"id": "2020-seimo", "c": "jonas", **declared}]}
        for person in (ona, jonas):
            person["pid"] = person_index_files.person_pid(person["k"])
        cls.ona, cls.jonas, cls.former = ona["pid"], jonas["pid"], person_index_files.person_pid("SENA|1980")
        person_index_files.write_index({"elections": elections, "parties": {}, "people": [ona, jonas]}, cls.root / "dashboard")
        (cls.root / "frontend" / "dist").mkdir(parents=True)
        (cls.root / "frontend" / "dist" / "index.html").write_text(cls.PAGE, encoding="utf-8")
        cls.addClassCleanup(os.chdir, os.getcwd())
        os.chdir(cls.root)
        server = serve.make_server(port=0)
        cls.port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)

    def get(self, path, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("GET", path, headers=headers or {})
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()

    def head(self, path) -> dict:
        page = self.get(path)[2].decode()
        found = dict(re.findall(r'(?:name|property|rel)="([^"]+)" (?:content|href)="([^"]*)"', page))
        return {**found, "title": re.search("<title>([^<]*)</title>", page)[1]}

    def test_a_person(self):
        for pid in (self.ona, self.former):
            head = self.head(f"/asmuo/bet-kas-{pid}?x=1")
            self.assertEqual(head["canonical"], f"https://vrk.example/asmuo/ona-b-1-b-salne-{self.ona}")
            self.assertEqual(head["og:url"], head["canonical"])
            # Escaped, and the backslash is not a group of the pattern.
            self.assertEqual(head["title"], "Ona &quot;&lt;b&gt;\\1&lt;/b&gt;&quot; ŠALNĖ – Viešpirkiai")
            self.assertEqual(head["og:title"], head["title"])
            self.assertEqual(
                head["description"],
                "Kandidatavo: 2024 Seimas, 2020 Seimas, 2016 Seimas, 2012 Seimas, 2008 Seimas ir kt."
                " Anketos ir rinkimų rezultatai iš viešų VRK duomenų.",
            )
            self.assertEqual(head["og:description"], head["description"])
        self.assertTrue(self.head(f"/asmuo/{self.jonas}")["description"].startswith("Kandidatavo: 2020 Seimas. Anketos"))

    def test_an_election(self):
        head = self.head("/suvestine/?sarasas=x&rinkimai=2020-seimo")
        self.assertEqual(head["canonical"], "https://vrk.example/suvestine?rinkimai=2020-seimo")
        self.assertEqual(head["title"], "2020 Seimas – rinkimų suvestinė – Viešpirkiai")
        self.assertEqual(head["description"], "2020 m. Seimo „rinkimai“ &lt;&amp;&gt;: kandidatai, iškėlėjai ir rezultatai.")

    def test_any_other_page_keeps_its_words_and_has_its_address(self):
        for path, canonical in (
            ("/", "/"), ("/?q=ona", "/"), ("/iskelejai", "/iskelejai"), ("/suvestine?rinkimai=1812-seimo", "/suvestine"),
            ("/asmuo/ona%22%3E", "/asmuo/ona%22%3E"), ('/asmuo/o"><script>', "/asmuo/o&quot;&gt;&lt;script&gt;"),
        ):
            with self.subTest(path):
                head = self.head(path)
                self.assertEqual(head["canonical"], "https://vrk.example" + canonical)
                self.assertEqual((head["title"], head["description"]), ("Pradžia", "Visi"))

    def test_it_is_compressed_and_revalidated(self):
        path, gzipped = f"/asmuo/{self.ona}", {"Accept-Encoding": "gzip"}
        with unittest.mock.patch("time.time", return_value=1.0):
            _, headers, body = self.get(path, gzipped)
        self.assertIn("ŠALNĖ", __import__("gzip").decompress(body).decode())
        self.assertEqual(self.get(path, {**gzipped, "If-None-Match": headers["ETag"]})[0], 304)


class PreloadTests(unittest.TestCase):
    """The page names the files its URL reads in a `Link` header (issue #186),
    so a person's link loads that person and not the 60,568-row list."""

    VERSION = ServerTests.VERSION
    PID = "p0a1d6eb067f0"
    OTHER = "p6e09fd798d12"

    def names(self, url: str) -> list[str]:
        return [u.split("?")[0].removeprefix("/") for u in serve.preloads(url, self.VERSION)]

    def test_each_route_names_what_it_reads(self):
        always = ["people-version.json", "people-tables.json"]
        labels = ["docs/concept-map.json", "field-labels.json"]
        for url, expected in {
            "/": always,
            "/?q=x": always,
            "/suvestine": [*always, "people-list.json", "people-figures.json"],
            "/pokyciai/": [*always, "people-list.json", "people-figures.json"],
            "/partiju-keitimai": [*always, "people-list.json"],
            "/apreptis": [*always, *labels],
            f"/asmuo/ona-naujoji-{self.PID}": [*always, "people/0a.json", *labels],
            f"/asmuo/{self.PID}/": [*always, "people/0a.json", *labels],
            f"/palyginti/{self.PID},{self.OTHER}": [*always, "people/0a.json", "people/6e.json", *labels],
            # Two people of one file, a file that does not exist, an old link.
            f"/palyginti/{self.PID},p0a0000000000": [*always, "people/0a.json", *labels],
            "/asmuo/pff0000000000": [*always, *labels],
            "/asmuo/ona-naujoji": [*always, *labels],
            # A page that reads no index.
            "/mcp": [],
            "/mcp/": [],
        }.items():
            with self.subTest(url):
                self.assertEqual(self.names(url), expected)

    def test_the_urls_are_the_ones_the_page_asks_for(self):
        urls = serve.preloads(f"/asmuo/{self.PID}", self.VERSION)
        self.assertIn("/people-tables.json?v=t1", urls)
        self.assertIn("/people/0a.json?v=aa", urls)

    def test_the_view_list_is_the_routers(self):
        self.assertEqual(set(serve.ROUTE_READS), set(serve.ROUTE_PATHS))
        self.assertLessEqual({n for reads in serve.ROUTE_READS.values() for n in reads}, set(serve.VERSIONED_FILES))


class VersionedIndexTests(unittest.TestCase):
    """Step 2 of issue #186: the split index's two big files are cached at the
    edge for good when asked for by their content hash, and leave the server
    as the brotli or gzip copy the index build wrote beside them."""

    LIST = b'{"build":"b1","people":[' + b",".join([b'{"n":"Vardene PAVARDENE"}'] * 300) + b"]}"
    BR = b"precompressed-brotli-stand-in"

    def setUp(self) -> None:
        serve._CACHE.clear()
        serve._HASHES.clear()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        (self.root / "dashboard").mkdir()
        self.list = self.root / "dashboard" / "people-list.json"
        self.list.write_bytes(self.LIST)
        (self.root / "dashboard" / "people-list.json.gz").write_bytes(__import__("gzip").compress(self.LIST, 9))
        (self.root / "dashboard" / "people-list.json.br").write_bytes(self.BR)
        self.age_siblings(0)
        self.version = __import__("hashlib").blake2s(self.LIST, digest_size=8).hexdigest()
        cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), serve.GzipHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def age_siblings(self, seconds: int) -> None:
        """Give the .br/.gz copies the list's mtime, minus `seconds`."""
        mtime = self.list.stat().st_mtime
        for suffix in (".gz", ".br"):
            os.utime(self.list.with_name(self.list.name + suffix), (mtime - seconds, mtime - seconds))

    def test_the_page_and_the_version_file_do_not_share_a_cached_body(self):
        # The page reads the version file to name its preloads. Kept under the
        # same key as the gzipped body, it went out as `gzip` uncompressed,
        # and no page loaded until the server restarted.
        version = self.root / "dashboard" / "people-version.json"
        version.write_text(json.dumps({"build": "b1", "tables": "t1", "list": self.version, "people": {}}), encoding="utf-8")
        page = self.root / "frontend" / "dist" / "index.html"
        page.parent.mkdir(parents=True)
        page.write_text("<!doctype html><title>x</title>", encoding="utf-8")
        gzip_only = {"Accept-Encoding": "gzip"}
        for order in (("/", "/people-version.json"), ("/people-version.json", "/")):
            serve._CACHE.clear()
            with self.subTest(first=order[0]):
                answers = {path: self.get(path, gzip_only) for path in order}
                status, headers, body = answers["/people-version.json"]
                self.assertEqual((status, headers["content-encoding"]), (200, "gzip"))
                self.assertEqual(json.loads(__import__("gzip").decompress(body))["build"], "b1")
                self.assertIn("rel=preload", answers["/"][1].get("link", ""))

    def get(self, path, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        try:
            connection.request("GET", path, headers=headers or {})
            response = connection.getresponse()
            return response.status, {k.lower(): v for k, v in response.getheaders()}, response.read()
        finally:
            connection.close()

    def test_the_build_writes_the_hash_the_server_checks(self):
        spec = importlib.util.spec_from_file_location("person_index_files", REPO_ROOT / "scripts" / "person_index_files.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.content_hash(self.LIST), self.version)
        self.assertEqual(serve.content_hash(self.list), self.version)

    def test_the_current_version_is_immutable(self):
        status, headers, _ = self.get(f"/people-list.json?v={self.version}", {"Accept-Encoding": "gzip"})
        self.assertEqual(status, 200)
        self.assertEqual(headers["cache-control"], serve.IMMUTABLE_CACHE_CONTROL)
        status, headers, _ = self.get(f"/people-list.json?v={self.version}", {"If-Modified-Since": headers["last-modified"]})
        self.assertEqual(status, 304)
        self.assertEqual(headers["cache-control"], serve.IMMUTABLE_CACHE_CONTROL)

    def test_any_other_version_is_revalidated(self):
        # A request that lands mid-deploy: the old version file's hash, the
        # new file on disk. Pinned for a year, the edge would serve these
        # bytes under the old name to every later visit.
        for query in ("", "?v=", "?v=0000000000000000", f"?v={self.version}x", f"?x=1&v={self.version[:-1]}", f"?v={self.version[:7]}"):
            with self.subTest(query):
                _, headers, _ = self.get(f"/people-list.json{query}")
                self.assertEqual(headers["cache-control"], "no-cache")
        self.list.write_bytes(self.LIST.replace(b"b1", b"b2"))
        _, headers, _ = self.get(f"/people-list.json?v={self.version}")
        self.assertEqual(headers["cache-control"], "no-cache")

    def test_a_rollback_while_the_body_is_read_pins_nothing(self):
        # A tab opened before a deploy still asks for the first index's
        # address. The second index is read for it, and the first is back on
        # disk by the time its hash is taken.
        first = self.list.read_bytes()
        newer = b'{"build":"b2","people":[]}'
        self.list.write_bytes(newer)
        read = serve.GzipHandler._representation

        def read_then_roll_back(handler, path):
            answer = read(handler, path)
            self.list.write_bytes(first)
            return answer

        with unittest.mock.patch.object(serve.GzipHandler, "_representation", read_then_roll_back):
            status, headers, body = self.get(f"/people-list.json?v={self.version}")
        self.assertEqual((status, body), (200, newer))
        self.assertEqual(headers["cache-control"], "no-cache")
        # Undisturbed, the same address is immutable again.
        self.assertEqual(self.get(f"/people-list.json?v={self.version}")[1]["cache-control"], serve.IMMUTABLE_CACHE_CONTROL)

    def test_a_person_file_is_immutable_under_its_short_hash(self):
        # The version file names eight digits of each of the 256.
        body = b'{"campaigns":{},"people":{}}'
        (self.root / "dashboard" / "people").mkdir()
        (self.root / "dashboard" / "people" / "0a.json").write_bytes(body)
        version = __import__("hashlib").blake2s(body, digest_size=8).hexdigest()
        for query, expected in (
            (f"?v={version[:8]}", serve.IMMUTABLE_CACHE_CONTROL),
            (f"?v={version}", serve.IMMUTABLE_CACHE_CONTROL),
            (f"?v={version[:7]}", "no-cache"),
            ("?v=00000000", "no-cache"),
            ("", "no-cache"),
        ):
            with self.subTest(query):
                status, headers, got = self.get(f"/people/0a.json{query}", {"Accept-Encoding": "gzip"})
                self.assertEqual((status, headers["cache-control"]), (200, expected))

    def test_brotli_is_preferred_then_gzip(self):
        status, headers, body = self.get("/people-list.json", {"Accept-Encoding": "gzip, deflate, br"})
        self.assertEqual((status, headers["content-encoding"], body), (200, "br", self.BR))
        self.assertEqual(headers["vary"], "Accept-Encoding")
        self.assertEqual(headers["content-length"], str(len(self.BR)))
        status, headers, body = self.get("/people-list.json", {"Accept-Encoding": "gzip"})
        self.assertEqual(headers["content-encoding"], "gzip")
        self.assertEqual(__import__("gzip").decompress(body), self.LIST)
        self.assertEqual(body, (self.root / "dashboard" / "people-list.json.gz").read_bytes())
        status, headers, body = self.get("/people-list.json", {"Accept-Encoding": "br;q=0, gzip"})
        self.assertEqual(headers["content-encoding"], "gzip")
        status, headers, body = self.get("/people-list.json")
        self.assertNotIn("content-encoding", headers)
        self.assertEqual(body, self.LIST)

    def test_an_older_copy_is_not_sent(self):
        # The list was rewritten after its copies: they are a previous build.
        self.age_siblings(5)
        status, headers, body = self.get("/people-list.json", {"Accept-Encoding": "br, gzip"})
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-encoding"], "gzip")
        self.assertEqual(__import__("gzip").decompress(body), self.LIST)
        status, headers, body = self.get("/people-list.json", {"Accept-Encoding": "br"})
        self.assertNotIn("content-encoding", headers)
        self.assertEqual(body, self.LIST)

    def test_a_precompressed_copy_revalidates_by_date(self):
        _, headers, _ = self.get("/people-list.json", {"Accept-Encoding": "br"})
        status, again, body = self.get(
            "/people-list.json", {"Accept-Encoding": "br", "If-Modified-Since": headers["last-modified"]}
        )
        self.assertEqual((status, body), (304, b""))
        status, _, _ = self.get("/people-list.json", {"Accept-Encoding": "br", "If-None-Match": headers["etag"]})
        self.assertEqual(status, 304)

    def test_the_copies_are_not_urls(self):
        for path in ("/people-list.json.br", "/people-list.json.gz", "/dashboard/people-list.json.br"):
            with self.subTest(path):
                self.assertEqual(self.get(path)[0], 404)

    def test_accept_encoding_parsing(self):
        for header, expected in (
            ("", set()),
            ("gzip, deflate, br, zstd", {"gzip", "deflate", "br", "zstd"}),
            ("br;q=0, gzip;q=0.5", {"gzip"}),
            ("BR", {"br"}),
            ("gzip;q=x", set()),
        ):
            with self.subTest(header):
                self.assertEqual(serve.accepted_encodings(header), expected)


@unittest.skipUnless(NODE, "node not installed")
class BuildCopiesTests(unittest.TestCase):
    """`npm run build` ends with frontend/scripts/compress.mjs, which leaves a
    brotli copy beside the page, its scripts, styles and icons."""

    FILES = {
        "index.html": "<html>Kandidatai</html>",
        "_astro/app.js": 'console.log("ąčęė");' * 50,
        "_astro/app.css": "body { color: #1b313f; }" * 50,
        "branding/icon.svg": "<svg/>",
        "fonts/UFL.txt": "licence",
    }

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dist = Path(self._tmp.name) / "frontend" / "dist"
        for name, text in self.FILES.items():
            (self.dist / name).parent.mkdir(parents=True, exist_ok=True)
            (self.dist / name).write_text(text, encoding="utf-8")
        subprocess.run([NODE, REPO_ROOT / "frontend/scripts/compress.mjs", self.dist], check=True, capture_output=True)

    def test_the_build_runs_it_last(self):
        package = json.loads((REPO_ROOT / "frontend/package.json").read_text(encoding="utf-8"))
        self.assertTrue(package["scripts"]["build"].endswith("&& node scripts/compress.mjs"))

    def test_the_server_sends_the_copies(self):
        for name, text in self.FILES.items():
            with self.subTest(name):
                ready = serve.precompressed(self.dist / name, {"br", "gzip"})
                if name.endswith(".txt"):
                    self.assertIsNone(ready)
                    continue
                self.assertEqual(ready, ("br", self.dist / f"{name}.br"))
                script = "process.stdout.write(require('zlib').brotliDecompressSync(Buffer.from('%s', 'base64')))"
                encoded = base64.b64encode(ready[1].read_bytes()).decode()
                run = subprocess.run([NODE, "-"], input=script % encoded, capture_output=True, encoding="utf-8", check=True)
                self.assertEqual(run.stdout, text)

    def test_a_file_written_since_is_not_sent_as_its_old_copy(self):
        script = self.dist / "_astro" / "app.js"
        script.write_text("console.log('new')", encoding="utf-8")
        copied = script.with_name("app.js.br").stat().st_mtime
        os.utime(script, (copied + 1, copied + 1))
        self.assertIsNone(serve.precompressed(script, {"br", "gzip"}))


class CacheTests(unittest.TestCase):
    """The cache used to `clear()` at 512 entries, so every ~275 person views
    threw away the compressed 7 MB index with everything else."""

    def setUp(self) -> None:
        serve._CACHE.clear()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(serve._CACHE.clear)

    def _file(self, name: str, text: str) -> Path:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_a_hit_returns_the_cached_body(self):
        path = self._file("a.json", '{"a": 1}')
        first = serve._gzipped(path)
        self.assertIs(serve._gzipped(path), first)

    def test_a_file_and_its_gzip_are_two_entries(self):
        # The page's links are read from the version file, which a client may
        # have asked for gzipped: one entry gave either of them the other's.
        path = self._file("a.json", '{"a": 1}')
        packed = serve._gzipped(path)
        self.assertEqual(serve._read(path), b'{"a": 1}')
        self.assertIs(serve._gzipped(path), packed)

    def test_a_changed_mtime_recompresses(self):
        path = self._file("a.json", '{"a": 1}')
        first = serve._gzipped(path)
        os.utime(path, (0, 0))
        path.write_text('{"a": 2}', encoding="utf-8")
        os.utime(path, (1, 1))
        self.assertNotEqual(serve._gzipped(path), first)

    def test_it_evicts_one_entry_rather_than_clearing(self):
        with unittest.mock.patch.object(serve, "_CACHE_MAX_ENTRIES", 3):
            paths = [self._file(f"f{i}.json", f'{{"i": {i}}}') for i in range(4)]
            for path in paths:
                serve._gzipped(path)
            self.assertEqual(len(serve._CACHE), 3)
            # The first is the least recently used and the only one gone.
            self.assertNotIn(str(paths[0]), serve._CACHE)
            for path in paths[1:]:
                self.assertIn(str(path), serve._CACHE)

    def test_a_re_read_entry_survives_eviction(self):
        with unittest.mock.patch.object(serve, "_CACHE_MAX_ENTRIES", 2):
            a, b, c = (self._file(f"{n}.json", '{"x": 1}') for n in "abc")
            serve._gzipped(a)
            serve._gzipped(b)
            serve._gzipped(a)  # a is now the most recently used
            serve._gzipped(c)
            self.assertIn(str(a), serve._CACHE)
            self.assertNotIn(str(b), serve._CACHE)


if __name__ == "__main__":
    unittest.main()
