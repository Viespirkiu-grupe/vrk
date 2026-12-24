"""scraper/shared/corpus_pool.py: the corpus read in several processes.

What matters is that nothing built says how many processes built it, so every
tool that shares the reading out is run over one small corpus with one process
and with two, a record to a task, and has to answer the same to the byte.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
# Imported, not loaded from a path like elsewhere in the suite: a worker
# process has to find the module by its name.
sys.path[:0] = [str(REPO_ROOT / "tests"), str(REPO_ROOT / "scripts")]

import build_candidacy_table as table  # noqa: E402
import build_person_index  # noqa: E402
from scraper.shared import corpus_pool  # noqa: E402


def double(number: int) -> tuple[int, int]:
    return number * 2, os.getpid()


def refuse(number: int) -> int:
    raise ValueError(f"no {number}")


class PoolMapTests(unittest.TestCase):
    def test_the_results_keep_the_order_of_the_tasks(self):
        for weight in (None, lambda n: n):
            results = list(corpus_pool.pool_map(double, range(20), 2, weight))
            self.assertEqual([value for value, _ in results], [n * 2 for n in range(20)])
            self.assertNotIn(os.getpid(), {pid for _, pid in results})

    def test_one_job_or_one_task_stays_in_this_process(self):
        # A closure cannot travel, and neither can what a test has patched.
        seen = []
        self.assertEqual(list(corpus_pool.pool_map(lambda n: seen.append(n) or n, [1, 2])), [1, 2])
        self.assertEqual(list(corpus_pool.pool_map(lambda n: seen.append(n) or n, [3], jobs=4)), [3])
        self.assertEqual(seen, [1, 2, 3])

    def test_a_task_that_fails_fails_the_run(self):
        for jobs in (1, 2):
            with self.subTest(jobs=jobs), self.assertRaisesRegex(ValueError, "no 1"):
                list(corpus_pool.pool_map(refuse, [1, 2], jobs))

    def test_the_workers_end_when_the_script_is_killed(self):
        # They waited for tasks for good, and held the script's output open.
        script = (
            "import multiprocessing, time\n"
            "from scraper.shared.corpus_pool import pool_map\n"
            "for n, _ in enumerate(pool_map(time.sleep, [0, 0, 60, 60], 2)):\n"
            "    if n == 1: print(*[c.pid for c in multiprocessing.active_children()], flush=True)\n"
        )
        with subprocess.Popen([sys.executable, "-c", script], cwd=REPO_ROOT, stdout=subprocess.PIPE, text=True) as parent:
            workers = [int(pid) for pid in parent.stdout.readline().split()]
            self.assertEqual(len(workers), 2)
            parent.kill()
            # The pipe closes when the last of them is gone.
            started = time.monotonic()
            self.assertEqual(parent.stdout.read(), "")
            self.assertLess(time.monotonic() - started, 20)

    def test_how_many(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for eid, records in (("a", 3), ("b", 2)):
                (root / eid).mkdir()
                for i in range(records):
                    (root / eid / f"{i}.json").touch()
                (root / eid / "anomalies.jsonl").touch()
            (root / "coverage.tsv").touch()
            self.assertEqual(corpus_pool.record_count(root / "a"), 3)
            self.assertEqual(corpus_pool.record_count(root / "missing"), 0)
            with mock.patch.object(corpus_pool, "WORTH_SHARING", 5), mock.patch.object(os, "cpu_count", return_value=16):
                self.assertEqual(corpus_pool.jobs_for(root, None, None), corpus_pool.MAX_JOBS)
                self.assertEqual(corpus_pool.jobs_for(root, ["a"], None), 1)
                self.assertEqual(corpus_pool.jobs_for(root, ["a"], 7), 7)
            with mock.patch.object(corpus_pool, "WORTH_SHARING", 5), mock.patch.object(os, "cpu_count", return_value=2):
                self.assertEqual(corpus_pool.jobs_for(root, None, None), 2)


def _campaign(key: str, total: float | None) -> dict:
    sections = {} if total is None else {"gautos-ir-priimtos-aukos": {"totals": {"is-viso": total}}}
    return {
        "rawData": {"politinesKampanijosDalyvioDuomenys": {"campaigns": [{"campaignKey": key, "campaignLabel": key}]}},
        "entry": {"statusas": "Savarankiškas", "aukos-pagal-sekcija": sections},
    }


def _record(name: str, birth: str | None, campaign: dict | None = None, elected: bool = False, **anketa) -> dict:
    record = {
        "candidateName": name,
        "kandidatavimas": {"isrinktas": elected},
        "normalized": {
            "anketa": {**({"gimimo-data": birth} if birth else {"gimimo-metai": 1950}), **anketa},
            "turto-ir-pajamu-deklaracijos": {"gautos-pajamos": 1000.1, "deklaracijos-apimtis": "gyventojo"},
        },
        "provenance": {"parsedAt": f"2026-01-0{len(name) % 9 + 1}T00:00:00+00:00"},
    }
    if campaign:
        record["rawData"] = campaign["rawData"]
        record["normalized"]["politines-kampanijos-dalyvio-duomenys"] = [campaign["entry"]]
    return record


#: Each of these is one task, so whatever the tools keep across records --
#: a person, a campaign's candidacies and the last donations it states, the
#: counters -- has to be put together from several answers.
CORPUS = {
    "2012-seimo": [
        _record("Jonas JONAITIS", "1970-01-01", _campaign("partija-1", 0.1), tautybe="Lietuvis (-ė)"),
        _record("Ona ONAITĖ", "1980-02-02", _campaign("partija-1", 0.7), tautybe="LENKĖ"),
        _record("Petras PETRAITIS", None, _campaign("partija-1", None)),
    ],
    "2016-seimo": [
        _record("Jonas JONAITIS", "1970-01-01", _campaign("partija-2", 0.2), elected=True),
        _record("Ona ONAITĖ", "9999-12-31", _campaign("partija-3", 0.3)),
    ],
    "2024-seimo": [_record("Ona ONAITĖ", "1980-02-02")],
}


class SameAnswerTests(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for shared in ("docs", "scraper"):
            (self.root / shared).symlink_to(REPO_ROOT / shared)
        for eid, records in CORPUS.items():
            directory = self.root / "data" / eid
            directory.mkdir(parents=True)
            for i, record in enumerate(records):
                record = {"electionId": eid, "candidateId": f"k-{i}", **record}
                (directory / f"k-{i}-{eid}.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")

    def test_the_person_index(self):
        def built(jobs: int) -> str:
            index = build_person_index.build_index(self.root / "data", overrides={"decisions": []}, jobs=jobs)
            index["stats"].pop("generatedAt")
            return json.dumps(index, ensure_ascii=False, indent=1)

        with mock.patch.object(corpus_pool, "CHUNK", 1):
            alone, shared = built(1), built(2)
        self.assertEqual(alone, shared)
        index = json.loads(shared)
        self.assertEqual(index["campaigns"][0], {"k": "partija-1", "d": 0.7, "n": 3})
        self.assertEqual(index["stats"]["records"], 6)
        self.assertEqual(index["stats"]["recordsWithBirthYearOnly"], 1)
        self.assertEqual(index["stats"]["corpusParsedAt"], "2026-01-08T00:00:00+00:00")

    def test_the_candidacy_table(self):
        with mock.patch.object(corpus_pool, "CHUNK", 1):
            alone, shared = (json.dumps(table.build(self.root, list(CORPUS), jobs)) for jobs in (1, 2))
        self.assertEqual(alone, shared)
        rows, campaigns, elections, stats = json.loads(shared)
        self.assertEqual([row["candidate_id"] for row in rows], ["k-0", "k-1", "k-2", "k-0", "k-1", "k-0"])
        self.assertEqual(campaigns["partija-1"]["donations_total_eur"], 0.7)
        self.assertEqual([e["records"] for e in elections], [3, 2, 1])

    def test_the_gates(self):
        # Through `main()`, where the pool is asked for and the workers have
        # to import a script that is not a module of anybody's.
        for script, *args in (
            ("field_coverage", "--unmapped", "--top", "500"),
            ("value_plausibility",),
            ("nominator_report",),
        ):
            outputs = []
            for jobs in ("1", "2"):
                run = subprocess.run(
                    [sys.executable, str(REPO_ROOT / "scripts" / f"{script}.py"), "--repo-root", str(self.root), "--jobs", jobs, *args],
                    capture_output=True, text=True, timeout=60,
                )
                reports = {p.name: p.read_text(encoding="utf-8") for p in (self.root / "data").glob("*.tsv")}
                outputs.append((run.returncode, run.stdout, run.stderr, reports))
            with self.subTest(script):
                self.assertEqual(outputs[0], outputs[1])
                self.assertNotIn("Traceback", outputs[1][2])
                self.assertIn("finding", outputs[1][2])


if __name__ == "__main__":
    unittest.main()
