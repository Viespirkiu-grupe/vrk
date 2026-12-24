"""The step of .github/workflows/build-image.yml that decides `latest`.

`compose.sample.yml` pulls `latest`, so a run that leaves the tag where it was
has to have a reason: only that main has a newer commit. The step is run here
as the runner does, `bash -e`, with a `git` of its own.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (REPO_ROOT / ".github" / "workflows" / "build-image.yml").read_text(encoding="utf-8")
SHA = "a" * 40


class NewestCommitTests(unittest.TestCase):
    def run_step(self, git: str) -> tuple[int, str]:
        """The step's exit code and what it wrote to GITHUB_OUTPUT."""
        script = re.search(r"^ {6}- id: head\n {8}run: \|\n((?: {10}.*\n)+)", WORKFLOW, re.M).group(1)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "git").write_text(f"#!/bin/sh\n{git}\n", encoding="utf-8")
            (root / "git").chmod(0o755)
            (root / "step.sh").write_text(textwrap.dedent(script), encoding="utf-8")
            (root / "output").touch()
            env = {
                **os.environ,
                "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                "GITHUB_REF": "refs/heads/main",
                "GITHUB_SHA": SHA,
                "GITHUB_OUTPUT": str(root / "output"),
            }
            done = subprocess.run(["bash", "-e", str(root / "step.sh")], env=env, capture_output=True, text=True, timeout=30)
            return done.returncode, (root / "output").read_text(encoding="utf-8")

    def test_the_newest_commit_gets_the_tags(self):
        self.assertEqual(self.run_step(f"printf '{SHA}\\trefs/heads/main\\n'"), (0, "newest=true\n"))

    def test_an_older_one_does_not(self):
        self.assertEqual(self.run_step(f"printf '{'b' * 40}\\trefs/heads/main\\n'"), (0, "newest=false\n"))

    def test_a_git_that_failed_fails_the_run(self):
        code, output = self.run_step("echo 'could not read from remote' >&2; exit 128")
        self.assertNotEqual(code, 0)
        self.assertEqual(output, "")


if __name__ == "__main__":
    unittest.main()
