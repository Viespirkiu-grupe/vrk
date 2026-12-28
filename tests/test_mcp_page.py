"""What the page at /mcp says about the server, held to the server."""

import json
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import mcp_server  # noqa: E402
import serve_dashboard  # noqa: E402

PAGE = (REPO_ROOT / "frontend" / "src" / "pages" / "mcp.astro").read_text(encoding="utf-8")
CANDIDATE = re.compile(r"\{ n: '(.+?)', pid: '(\w+)', assets: (\d+), cash: (\d+), income: (\d+) \}")


class McpPageTests(unittest.TestCase):
    def test_the_address_is_the_servers(self):
        url = re.search(r"mcpUrl = '(.+)'", PAGE)[1]
        self.assertTrue(url.startswith("https://") and serve_dashboard.is_mcp("/" + url.split("/", 3)[3]), url)
        config = re.search(r"mcpConfig = `(.+?)`", PAGE, re.S)[1].replace("${mcpUrl}", url)
        # Without a `type` Claude Code takes the entry for a local program.
        self.assertEqual(json.loads(config), {"mcpServers": {"vrk": {"type": "http", "url": url}}})

    def test_the_example_calls_tools_that_exist(self):
        shown = [name.lower().replace(" ", "_") for name in re.findall(r"tool: '(.+?)'", PAGE)]
        self.assertEqual(len(shown), 3)
        self.assertLessEqual(set(shown), set(mcp_server.TOOLS))

    @unittest.skipUnless((REPO_ROOT / "dashboard" / "people-tables.json").is_file(), "the person index is not built here")
    def test_the_example_is_what_the_server_answers(self):
        def call(name: str, **arguments) -> dict:
            result = mcp_server.call_tool(name, arguments, REPO_ROOT, "")
            self.assertFalse(result["isError"], result)
            return json.loads(result["content"][0]["text"])

        election = "2024-prezidento"
        said = {pid: (name.casefold(), *map(int, amounts)) for name, pid, *amounts in CANDIDATE.findall(PAGE)}
        found = {}
        for person in call("search_kandidatai", rinkimai=election)["results"]:
            stood = call("get_kandidatas", id=person["id"])["kandidatavimai"]
            amounts = next(c["deklaruota"] for c in stood if c["rinkimai"] == election)
            shown = ("registruotinas_turtas_eur", "pinigines_lesos_eur", "pajamos_eur")
            found[person["id"]] = (person["vardas"].casefold(), *(round(amounts[key]) for key in shown))
        self.assertEqual(said, found)


if __name__ == "__main__":
    unittest.main()
