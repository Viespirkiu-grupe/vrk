"""scripts/person_index_files.py: the split index is the old index, losslessly.

The page fetches the person index as several files, each what one kind of
view reads (issue #186). Python reads it joined, and "the index equals what
the code produces" is only checkable through the split if joining gives back
exactly what build_person_index.build_index() returned -- same values, same
key order, same bytes. Every test here holds that from a different side: a
hand-made index carrying every key, an index the builder itself produced from
records, and, when it has been built, the real one in dashboard/. The page's
half, frontend/src/lib/people.js, is run over the same files under node and
must give back the same people.
"""

from __future__ import annotations

import contextlib
import gzip
import http.client
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
LIB = REPO_ROOT / "frontend" / "src" / "lib"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


files = _load("person_index_files", REPO_ROOT / "scripts" / "person_index_files.py")
index_tests = _load("test_person_index", REPO_ROOT / "tests" / "test_person_index.py")


def compact(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def split(index: dict) -> tuple[dict, dict]:
    return files.split_index(index)


def join(documents: dict, shards: dict) -> dict:
    return files.join_index(documents["tables"], documents["figures"]["campaigns"], shards)


def hand_made() -> dict:
    """Every person and candidacy key, in the order the builder writes them."""
    return {
        "elections": [{"id": "2016-seimo", "date": "2016-10-09"}, {"id": "2019-prezidento", "date": "2019-05-12"}],
        "unregisteredElections": [],
        "parties": {"lsdp": {"n": "LSDP", "t": "partija"}, "ts-lkd": {"n": "TS-LKD", "t": "partija"}},
        "municipalities": ["Vilniaus m."],
        "constituencies": ["Naujamiesčio"],
        "campaigns": [{"k": "lsdp-2016", "d": 1200.5, "n": 71}],
        "nationalities": [{"id": "lietuviai", "label": "lietuviai"}],
        "stats": {"persons": 3},
        "people": [
            {
                "k": "JONAS JONAITIS|1970-01-01", "pid": files.person_pid("JONAS JONAITIS|1970-01-01"), "ak": ["JONAS JONAITIS|?"],
                "n": "Jonas JONAITIS", "b": "1970-01-01",
                "e": [
                    {
                        "id": "2016-seimo", "c": "jonas-1", "w": True, "m": [1000, None, 25000.5, 1000],
                        "lt": True, "ds": True, "me": [2], "vg": True, "p": "ts-lkd", "sv": 0, "r": "tm", "wt": True, "wm": False,
                        "wp": "Vilniaus universitetas", "ed": 9, "v": 1234, "cv": 4321, "ap": 0, "ck": 0, "tb": 0,
                        "lp": 9, "pp": 2, "lk": "lsdp", "ls": 2,
                    },
                    {"id": "2019-prezidento", "c": "jonas-2", "w": False},
                ],
                "ph": 1,
            },
            # Keyed by an older spelling, so the key travels as `kn`.
            {"k": "ONA PETRAITYTĖ|1980-02-02", "pid": files.person_pid("ONA PETRAITYTĖ|1980-02-02"), "n": "Ona PETRAITIENĖ", "b": "1980-02-02",
             "e": [{"id": "2016-seimo", "c": "ona-1", "p": "lsdp"}]},
            # No birth date: the key ends in `?`, the shown birth is null.
            # And an id that is not the key's hash, which the builder never
            # makes: the format carries it all the same.
            {"k": "PETRAS PETRAITIS|?", "pid": "p0123456789ab", "n": "Petras PETRAITIS", "b": None,
             "e": [{"id": "2019-prezidento", "c": "petras-1"}]},
        ],
        "portraits": {"v": "abc", "n": 1},
    }


class SplitTests(unittest.TestCase):
    def test_join_inverts_split_to_the_byte(self):
        self.assertEqual(compact(join(*split(hand_made()))), compact(hand_made()))

    def test_each_file_carries_what_its_views_read(self):
        documents, shards = split(hand_made())
        tables, listing, figures = documents["tables"], documents["list"], documents["figures"]
        self.assertEqual({doc["build"] for doc in documents.values()}, {files.build_id(hand_made())})
        for absent in ("people", "campaigns"):
            self.assertNotIn(absent, tables)
        self.assertEqual(figures["campaigns"], hand_made()["campaigns"])
        self.assertEqual(listing["n"], "Jonas JONAITIS\nOna PETRAITIENĖ\nPetras PETRAITIS")
        self.assertEqual(listing["b"], "1970-01-01\n1980-02-02\n")
        self.assertEqual(listing["ph"], [1, 0, 0])
        self.assertEqual(listing["ak"], {"0": ["JONAS JONAITIS|?"]})
        # Only where `NAME|birth` or its hash would be wrong.
        self.assertEqual(listing["kn"], {"1": "ONA PETRAITYTĖ|1980-02-02", "2": "PETRAS PETRAITIS|?"})
        self.assertEqual(listing["pid"], {"2": "p0123456789ab"})
        # Four candidacies: Jonas's two, then one each.
        self.assertEqual(listing["len"], [2, 1, 1])
        self.assertEqual(listing["ei"], [0, 1, 0, 1])
        self.assertEqual(listing["pi"], [1, None, 0, None])
        self.assertEqual(listing["w"], [1, 0, None, None])
        self.assertEqual(listing["r"], [[0], ["tm"]])
        self.assertEqual(listing["wm"], [[0], [0]])
        self.assertEqual(documents["workplaces"]["wp"], ["Vilniaus universitetas", None, None, None])
        self.assertEqual(figures["m"], [[1000, None, None, None], [None] * 4, [25000.5, None, None, None], [1000, None, None, None]])
        self.assertEqual(figures["ck"], [[0], [0]])
        self.assertEqual(figures["me"], [[0], [[2]]])
        self.assertEqual(figures["vg"], [[0], [1]])
        self.assertEqual(
            {name: column for name, column in documents["order"].items() if name != "build"},
            {"lp": [9, None, None, None], "pp": [2, None, None, None], "lk": [[0], ["lsdp"]], "ls": [2, None, None, None]},
        )
        # The record's file name is in the people files alone.
        self.assertNotIn("jonas-1", json.dumps(documents))

    def test_a_person_file_holds_its_people_whole_and_their_campaigns(self):
        _, shards = split(hand_made())
        people = {p["pid"]: p for p in hand_made()["people"]}
        self.assertEqual(set(shards), {pid[1:3] for pid in people})
        for name, shard in shards.items():
            for pid, person in shard["people"].items():
                self.assertEqual(pid[1:3], name)
                self.assertEqual(compact(person), compact(people[pid]))
        jonas = next(iter(people.values()))
        self.assertEqual(shards[jonas["pid"][1:3]]["campaigns"], {"0": hand_made()["campaigns"][0]})

    def test_the_tables_carry_the_opening_rows(self):
        documents, _ = split(hand_made())
        jonas, ona, petras = documents["tables"]["first"]
        self.assertEqual(jonas[1:], ["Jonas JONAITIS", "1970-01-01", 1, 2])
        self.assertEqual(ona[1:], ["Ona PETRAITIENĖ", "1980-02-02", 0, 1])
        self.assertEqual(petras, ["p0123456789ab", "Petras PETRAITIS", None, None, 1])
        dashboard = (REPO_ROOT / "frontend" / "src" / "scripts" / "dashboard.js").read_text(encoding="utf-8")
        self.assertIn(f"const RENDER_LIMIT = {files.FIRST_ROWS};", dashboard)

    def test_a_far_candidacy_is_reached_by_its_gaps(self):
        index = hand_made()
        index["people"][2]["e"][0]["ap"] = 0
        documents, shards = split(index)
        self.assertEqual(documents["list"]["ap"], [[0, 3], [0, 0]])
        self.assertEqual(compact(join(documents, shards)), compact(index))

    def test_an_unknown_key_fails_the_split(self):
        # A key the split does not place would silently vanish from both.
        index = hand_made()
        index["people"][0]["e"][0]["zz"] = 1
        with self.assertRaisesRegex(ValueError, "zz"):
            files.split_index(index)

    def test_the_build_id_ignores_when_the_index_was_built(self):
        # A nightly rebuild of an unchanged corpus must not send every visitor
        # the whole index again.
        index = hand_made()
        index["stats"].update(generatedAt="2026-12-24T00:00:00Z", parserCommit="abc1234")
        self.assertEqual(files.build_id(index), files.build_id(hand_made()))
        index["stats"]["persons"] = 4
        self.assertNotEqual(files.build_id(index), files.build_id(hand_made()))

    def test_the_people_order_is_a_property_of_the_people(self):
        # Namesakes with equally many candidacies: `join_index` has only the
        # shards to go by, so the key has to settle it.
        people = [{"k": f"JONAS JONAITIS|19{y}-01-01", "n": "Jonas JONAITIS", "e": [{}]} for y in (80, 70, 90)]
        self.assertEqual([p["k"][15:19] for p in sorted(people, key=files.person_order)], ["1970", "1980", "1990"])

    def test_the_index_the_builder_produces_round_trips(self):
        # Built from records by build_person_index itself, so the key order
        # tested is the builder's and not this file's idea of it.
        build = index_tests.build_person_index
        record = index_tests._record
        year_only = record("Jonas JONAITIS")
        year_only["normalized"]["anketa"] = {"gimimo-metai": 1936}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for eid, cid, rec in (
                ("2016-seimo", "a", record("Jonas JONAITIS", "1970-01-01")),
                ("2020-seimo", "a", record("Jonas JONAITIS", "1970-01-01")),
                ("2020-seimo", "b", record("Ona ONAITĖ")),
                ("1996-spalio-20-seimo", "c", year_only),
            ):
                (root / eid).mkdir(exist_ok=True)
                (root / eid / f"{cid}-{eid}.json").write_text(json.dumps(dict(rec, candidateId=cid), ensure_ascii=False), encoding="utf-8")
            index = build.build_index(root, overrides={"decisions": []})
        self.assertEqual(compact(join(*split(index))), compact(index))
        self.assertEqual(files.build_id(join(*split(index))), files.build_id(index))


class WriteTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out = Path(self._tmp.name)

    def written(self) -> dict[str, Path]:
        """Every file the version file names, by the hash it gives."""
        version = json.loads((self.out / files.VERSION_NAME).read_text(encoding="utf-8"))
        named = {version[part]: self.out / name for part, name in files.PARTS.items()}
        named.update((version["people"][name], self.out / files.SHARD_DIR / f"{name}.json") for name in version["people"])
        return named

    def test_the_files_their_copies_and_the_version(self):
        written = files.write_index(hand_made(), self.out)
        version = json.loads((self.out / files.VERSION_NAME).read_text(encoding="utf-8"))
        self.assertEqual({k: v for k, v in written.items() if k != "sizes"}, version)
        for named, path in self.written().items():
            with self.subTest(path.name):
                body = path.read_bytes()
                self.assertTrue(files.content_hash(body).startswith(named))
                gz = path.with_name(path.name + ".gz")
                self.assertEqual(gzip.decompress(gz.read_bytes()), body)
                # The server sends a copy only when it is not older.
                self.assertEqual(gz.stat().st_mtime_ns, path.stat().st_mtime_ns)
                br = path.with_name(path.name + ".br")
                if br.exists():
                    self.assertEqual(br.stat().st_mtime_ns, path.stat().st_mtime_ns)
        self.assertEqual(compact(files.load_index(self.out)), compact(hand_made()))
        self.assertEqual(list(self.out.rglob("*.tmp")), [])

    def test_without_brotli_gzip_alone(self):
        with mock.patch.object(files, "_brotli", return_value=None):
            written = files.write_index(hand_made(), self.out)
        self.assertNotIn("br", written["sizes"]["list"])
        self.assertTrue((self.out / (files.LIST_NAME + ".gz")).is_file())
        self.assertFalse((self.out / (files.LIST_NAME + ".br")).exists())

    def test_an_unchanged_rebuild_keeps_the_mtimes(self):
        # Last-Modified is the mtime: an unchanged file must keep answering 304.
        files.write_index(hand_made(), self.out)
        paths = sorted(p for p in self.out.rglob("*.json*") if p.is_file())
        self.assertGreater(len(paths), 10)
        for path in paths:
            os.utime(path, ns=(1_000_000_000, 1_000_000_000))
        files.write_index(hand_made(), self.out)
        self.assertEqual({p.stat().st_mtime_ns for p in paths}, {1_000_000_000})

    def test_a_missing_copy_is_made_again_under_the_files_mtime(self):
        files.write_index(hand_made(), self.out)
        path = self.out / files.LIST_NAME
        os.utime(path, ns=(1_000_000_000, 1_000_000_000))
        path.with_name(path.name + ".gz").unlink()
        files.write_index(hand_made(), self.out)
        self.assertEqual(path.stat().st_mtime_ns, 1_000_000_000)
        self.assertEqual(path.with_name(path.name + ".gz").stat().st_mtime_ns, 1_000_000_000)

    def test_a_change_leaves_the_other_people_files_alone(self):
        first = files.write_index(hand_made(), self.out)
        changed = hand_made()
        jonas = changed["people"][0]
        jonas["e"][0]["wp"] = "Kauno technologijos universitetas"
        second = files.write_index(changed, self.out)
        self.assertNotEqual(first["build"], second["build"])
        self.assertNotEqual(first["workplaces"], second["workplaces"])
        moved = {name for name in first["people"] if first["people"][name] != second["people"][name]}
        self.assertEqual(moved, {jonas["pid"][1:3]})
        self.assertEqual(compact(files.load_index(self.out)), compact(changed))

    def test_a_file_of_people_who_are_gone_is_removed(self):
        files.write_index(hand_made(), self.out)
        fewer = hand_made()
        gone = fewer["people"].pop()
        path = self.out / files.SHARD_DIR / f"{gone['pid'][1:3]}.json"
        self.assertTrue(path.is_file())
        files.write_index(fewer, self.out)
        self.assertEqual([p.name for p in path.parent.glob(path.stem + ".*")], [])
        self.assertEqual(compact(files.load_index(self.out)), compact(fewer))

    def test_an_index_that_still_names_a_commit_loads(self):
        # Builds before 2026-12-28 wrote `parserCommit` and left it out of
        # their build id.
        files.write_index(hand_made(), self.out)
        path = self.out / files.TABLES_NAME
        tables = json.loads(path.read_text(encoding="utf-8"))
        tables["stats"]["parserCommit"] = "7d20d72-dirty"
        path.write_bytes(compact(tables))
        self.assertEqual(files.load_index(self.out)["stats"]["parserCommit"], "7d20d72-dirty")

    def test_files_of_two_builds_are_refused(self):
        # The version file lands last, so a run cut short leaves the old one.
        files.write_index(hand_made(), self.out)
        old = (self.out / files.VERSION_NAME).read_bytes()
        changed = hand_made()
        changed["people"][0]["e"][0]["v"] = 9
        files.write_index(changed, self.out)
        (self.out / files.VERSION_NAME).write_bytes(old)
        with self.assertRaisesRegex(ValueError, "two builds"):
            files.load_index(self.out)

    def test_no_step_of_a_rebuild_puts_new_bytes_under_an_old_address(self):
        # What is sent as immutable stays at the edge and in the browser for a
        # year. Asked after every rename, the server may call only the bytes
        # the address was made for that.
        serve = _load("serve_dashboard", REPO_ROOT / "scripts" / "serve_dashboard.py")
        first = files.write_index(hand_made(), self.out / "dashboard")
        cwd = os.getcwd()
        os.chdir(self.out)
        self.addCleanup(os.chdir, cwd)
        server = serve.make_server(port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def get(url: str, coding: str) -> tuple[str, bytes]:
            # Closed at once: there are 546 of them, and a shell may allow
            # 256 open files.
            with contextlib.closing(http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)) as connection:
                connection.request("GET", url, headers={"Accept-Encoding": coding})
                response = connection.getresponse()
                self.assertEqual(response.status, 200, url)
                return response.headers["Cache-Control"], response.read()

        urls = [f"/{name}?v={first[part]}" for part, name in files.PARTS.items()]
        urls += [f"/people/{name}.json?v={version}" for name, version in first["people"].items()]
        before = {(url, coding): get(url, coding) for url in urls for coding in ("br", "gzip", "identity")}
        for asked, (cache, _) in before.items():
            self.assertEqual(cache, serve.IMMUTABLE_CACHE_CONTROL, asked)

        # One change that reaches every file.
        changed = hand_made()
        changed["stats"]["persons"] = 4
        for person in changed["people"]:
            person["n"] += " II"
            person["e"][0].update(wp="Kauno technologijos universitetas", v=9)
        renamed = []
        replace = os.replace

        def replace_and_ask(source, target):
            replace(source, target)
            renamed.append(Path(target).name)
            for asked, (_, body) in before.items():
                cache, now = get(*asked)
                if cache == serve.IMMUTABLE_CACHE_CONTROL:
                    self.assertEqual(now, body, f"{asked} after {renamed[-1]}")

        with mock.patch.object(files.os, "replace", replace_and_ask):
            files.write_index(changed, self.out / "dashboard")
        self.assertEqual(renamed[-1][: len(files.VERSION_NAME)], files.VERSION_NAME)
        self.assertGreaterEqual(len(renamed), 2 * (len(urls) + 1))
        # And in the end no old address is.
        self.assertEqual({get(*asked)[0] for asked in before}, {serve.REVALIDATE_CACHE_CONTROL})

    def test_nothing_is_replaced_when_a_file_cannot_be_made(self):
        # Compressing is the slow part and it can fail; the site keeps the
        # index it has.
        files.write_index(hand_made(), self.out)
        changed = hand_made()
        changed["people"][0]["e"][0]["v"] = 9
        with mock.patch.object(files, "_brotli", side_effect=OSError("disk full")), self.assertRaises(OSError):
            files.write_index(changed, self.out)
        self.assertEqual(compact(files.load_index(self.out)), compact(hand_made()))


#: What the page makes of the files: every person it decodes, as plain values.
DECODE = """
import fs from "node:fs";
const [lib, dir] = process.argv.slice(2);
const { decodeList, decodeFirst, addWorkplaces, addFigures, addListOrder } = await import(`file://${lib}/people.js`);
const read = (name) => JSON.parse(fs.readFileSync(`${dir}/${name}`, "utf8"));
const tables = read("people-tables.json");
const { people, candidacies } = decodeList(read("people-list.json"), tables);
addWorkplaces(candidacies, read("people-workplaces.json"));
addFigures(candidacies, read("people-figures.json"));
addListOrder(candidacies, read("people-list-order.json"));
const plain = (p) => ({ k: p.k, pid: p.pid, ak: p.ak, n: p.n, b: p.b, ph: p.ph, e: p.e });
const first = decodeFirst(tables.first, tables);
process.stdout.write(JSON.stringify({
  people: people.map(plain),
  first: first.map((p) => [p.pid, p.n, p.b, p.e.length, p.e.at(-1).p]),
}));
"""


def decoded_by_the_page(directory: Path) -> dict:
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", encoding="utf-8") as script:
        script.write(DECODE)
        script.flush()
        out = subprocess.run([NODE, script.name, str(LIB), str(directory)], capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


@unittest.skipIf(NODE is None, "node not installed")
class PageTests(unittest.TestCase):
    """frontend/src/lib/people.js and pid.js are the other half of the format."""

    maxDiff = None

    def assert_the_page_sees(self, index: dict, directory: Path) -> None:
        got = decoded_by_the_page(directory)
        want = []
        for person in index["people"]:
            # `c` is only in the people files; a null birth stays null.
            candidacies = [{k: v for k, v in e.items() if k != "c"} for e in person["e"]]
            want.append({**person, "e": candidacies})
        self.assertEqual(len(got["people"]), len(want))
        for a, b in zip(got["people"], want):
            if a != b:  # one person at a time: a diff of 60,568 says nothing
                self.assertEqual(a, b)
        for row, person in zip(got["first"], index["people"]):
            party = next((e["p"] for e in reversed(person["e"]) if "p" in e), None)
            self.assertEqual(row, [person["pid"], person["n"], person["b"], len(person["e"]), party])

    def test_the_page_decodes_every_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            files.write_index(hand_made(), Path(tmp))
            self.assert_the_page_sees(hand_made(), Path(tmp))
            jonas = decoded_by_the_page(Path(tmp))["people"][0]["e"][0]
        # `1 == True` here, and not in the page, which asks for `=== true`.
        for flag in ("w", "lt", "ds", "vg", "wt", "wm"):
            self.assertIs(jonas[flag], flag != "wm", flag)

    def test_an_index_of_nobody(self):
        index = {**hand_made(), "people": [], "campaigns": []}
        with tempfile.TemporaryDirectory() as tmp:
            files.write_index(index, Path(tmp))
            self.assertEqual(decoded_by_the_page(Path(tmp)), {"people": [], "first": []})

    def test_the_page_computes_the_same_pid(self):
        # Around the hash's 64-byte block, and in two- and three-byte letters.
        keys = ["", "A|", "ŽYDRŪNĖ ĄŽUOLAITĖ|1970-01-02", "„X“|~1950"]
        keys += ["Ė" * n + "|1970-01-01" for n in (25, 26, 27, 58, 59, 60)] + ["A" * n for n in (63, 64, 65, 128, 200)]
        script = f"""
        const {{ personPid }} = await import("file://{LIB}/pid.js");
        console.log(JSON.stringify({json.dumps(keys)}.map(personPid)));
        """
        out = subprocess.run([NODE, "--input-type=module", "-"], input=script, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), [files.person_pid(key) for key in keys])


BUILT = REPO_ROOT / "dashboard"


@unittest.skipUnless(files.index_exists(BUILT), "dashboard/people-*.json not built -- python scripts/build_person_index.py")
class BuiltIndexTests(unittest.TestCase):
    def test_the_built_files_are_the_split_of_their_join(self):
        index = files.load_index(BUILT)
        documents, shards = files.split_index(index)
        version = json.loads((BUILT / files.VERSION_NAME).read_text(encoding="utf-8"))
        built = {part: (BUILT / name).read_bytes() for part, name in files.PARTS.items()}
        for part, body in built.items():
            with self.subTest(part):
                self.assertTrue(compact(documents[part]) == body, f"{part} is not the split of the joined index")
                self.assertEqual(version[part], files.content_hash(body))
        self.assertEqual(set(version["people"]), set(shards))
        for name, shard in shards.items():
            body = (BUILT / files.SHARD_DIR / f"{name}.json").read_bytes()
            self.assertTrue(compact(shard) == body, name)
            self.assertEqual(version["people"][name], files.content_hash(body)[:8])
        # And nobody's id had to be sent.
        self.assertEqual(documents["list"]["pid"], {})

    @unittest.skipIf(NODE is None, "node not installed")
    def test_the_page_decodes_the_built_index(self):
        PageTests.assert_the_page_sees(self, files.load_index(BUILT), BUILT)


if __name__ == "__main__":
    unittest.main()
