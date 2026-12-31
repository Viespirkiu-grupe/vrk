"""What the page makes of the election map's files (issue #234).

frontend/src/lib/election-map.js divides and subtracts; the decisions are
scripts/build_election_map.py's, and tests/test_election_map.py's to hold. The
module runs here as the page runs it, over the files the page ships.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FRONTEND = REPO_ROOT / "frontend" / "src"
NODE = shutil.which("node")
VOTES = FRONTEND / "data" / "municipality-votes.json"
MAP = FRONTEND / "data" / "municipality-map.json"


def run(body: str) -> object:
    script = (
        'import fs from "node:fs";\n'
        f"import * as page from {json.dumps((FRONTEND / 'lib' / 'election-map.js').as_uri())};\n"
        f"const votes = JSON.parse(fs.readFileSync({json.dumps(str(VOTES))}, 'utf8'));\n"
        f"const names = JSON.parse(fs.readFileSync({json.dumps(str(MAP))}, 'utf8')).municipalities.map(m => m.n);\n"
        "const round = (id, turn = 0) => page.roundOf(votes, id, turn);\n"
        "const list = (r, key) => r.lists.find(l => (l.p || l.c) === key);\n"
        f"console.log(JSON.stringify((() => {{ {body} }})()));"
    )
    out = subprocess.run([NODE, "--input-type=module", "-"], input=script, capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise AssertionError(out.stderr.strip())
    # A number keeps its unit on the line with it.
    return json.loads(out.stdout.replace("\u00a0", " "))


@unittest.skipIf(NODE is None, "node not installed")
class ElectionMapPageTests(unittest.TestCase):
    maxDiff = None

    def test_the_page_knows_the_elections_of_the_file(self):
        registry = json.loads((REPO_ROOT / "scraper" / "elections.json").read_text(encoding="utf-8"))
        elections = registry["elections"] if isinstance(registry, dict) else registry
        shown = run(f"return {json.dumps(elections)}.filter(page.hasMap).map(e => e.id);")
        self.assertEqual(sorted(shown), sorted(json.loads(VOTES.read_text(encoding="utf-8"))["elections"]))

    def test_the_two_sentences_the_issue_gives(self):
        result, change = run(
            "const r = round('2024-seimo'), l = list(r, 'lsdp'); return [page.resultText(r, l, names), page.changeText(r, l, names)];"
        )
        self.assertEqual(
            result,
            ": 19,7 % balsų. Pirmoji vieta – 37 iš 60 savivaldybių. Daugiausia – Pakruojo rajono savivaldybėje (43,1 %), "
            "mažiausiai – Šalčininkų rajono savivaldybėje (7,3 %).",
        )
        self.assertEqual(
            change,
            ": dalis padidėjo 59 iš 60 savivaldybių, iš viso +10,1 proc. p. "
            "Nuo −8,7 (Neringos savivaldybė) iki +24,1 (Pakruojo rajono savivaldybė).",
        )

    def test_a_fall_is_called_one(self):
        self.assertIn(": dalis sumažėjo ", run("const r = round('2024-seimo'); return page.changeText(r, list(r, 'ts-lkd'), names);"))

    def test_every_list_of_every_round_has_its_words(self):
        rows = run("""
          const rows = [];
          for (const [id, election] of Object.entries(votes.elections)) election.rounds.forEach((_, turn) => {
            const r = round(id, turn);
            for (const l of r.lists) {
              const compared = !!r.previous && !l.was.why;
              rows.push([id, compared, page.resultText(r, l, names), compared ? page.changeText(r, l, names) : "",
                page.resultsOf(r, l).map(x => [page.colourOf(x, "result", r), compared ? page.colourOf(x, "change", r) : "same"]).flat()]);
            }
          });
          return rows;
        """)
        compared: dict[str, int] = {}
        for election, can, result, change, colours in rows:
            self.assertNotRegex(result + change, "NaN|undefined|null|Infinity")
            self.assertRegex(" ".join(colours), r"^((r[0-5]|[gl][1-3]|same|none) ?)+$")
            compared[election] = compared.get(election, 0) + can
        self.assertEqual({k: v for k, v in compared.items() if v}, {"2020-seimo": 10, "2024-seimo": 12, "2024-ep": 10, "2024-prezidento": 4})

    def test_a_list_made_of_two_is_compared_with_their_sum(self):
        before, change = run("""
          const r = round('2024-ep'), l = list(r, 'laisve-ir-teisingumas'), old = votes.elections['2019-ep'].rounds[0];
          const sum = old.lists.filter(x => l.was.p.includes(x.p)).reduce((n, x) => n + x.v, 0);
          const now = page.resultOf(r, l);
          return [now.before - 100 * sum / old.valid, now.votesChange - (l.v - sum)];
        """)
        self.assertAlmostEqual(before, 0)
        self.assertEqual(change, 0)

    def test_the_colour_changes_at_the_limit(self):
        self.assertEqual(
            run("""
              const seimas = round('2024-seimo'), runoff = round('2024-prezidento', 1);
              return [
                [0, 4.99, 5, 45, 90].map(share => page.colourOf({ share }, 'result', seimas)),
                [19, 20, 80].map(share => page.colourOf({ share }, 'result', runoff)),
                [-10, -1, -0.99, 0, 1, 5, 10].map(change => page.colourOf({ change }, 'change', seimas)),
                [-10, 4.9, 15].map(change => page.colourOf({ change }, 'change', runoff)),
                page.colourOf(null, 'result', seimas),
              ];
            """),
            [
                ["r0", "r0", "r1", "r5", "r5"], ["r0", "r1", "r5"],
                ["l3", "l1", "same", "same", "g1", "g2", "g3"], ["l2", "same", "g3"], "none",
            ],
        )

    def test_who_is_shown_at_first(self):
        chosen = run("""
          const pick = (...of) => { const l = page.chosenList(votes, ...of); return l.p || l.c; };
          return [
            pick('2024-seimo', 0), pick('2024-seimo', 0, 'lrls'), pick('2024-seimo', 0, 'nobody'),
            // The winner, though another led the first round.
            pick('2019-prezidento', 0), pick('2019-prezidento', 0, 'saulius-skvernelis'),
            // Not in the runoff.
            pick('2019-prezidento', 1, 'saulius-skvernelis'), pick('2019-prezidento', 1, 'ingrida-simonyte'),
            // Of one municipality, so without a map.
            pick('2023-kovo-5-savivaldybiu-tarybu-ir-meru', 0, 'vieningas-kaunas'),
          ];
        """)
        self.assertEqual(chosen, [
            "lsdp", "lrls", "lsdp", "GITANAS NAUSĖDA", "SAULIUS SKVERNELIS", "GITANAS NAUSĖDA", "INGRIDA ŠIMONYTĖ", "lsdp",
        ])


if __name__ == "__main__":
    unittest.main()
