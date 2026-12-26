"""Checks on the repo itself: JSON parses, links in the documents lead somewhere, no secret is tracked.
Run: python scripts/test_repo.py  (from the repo root)."""
import json
import os
import re
import subprocess
import unittest
from urllib.parse import unquote

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = re.compile(rb"sk-ant-[A-Za-z0-9_-]{20,}")
WEBHOOK = re.compile(rb"https://hook\.[a-z0-9.]*make\.com/[A-Za-z0-9]{10,}")


def git_files():
    """Tracked files, plus new ones that git would add."""
    out = subprocess.run(["git", "-c", "core.quotepath=off", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         cwd=REPO, capture_output=True, check=True).stdout.decode("utf-8")
    return sorted(f for f in set(out.split("\0")) if f and os.path.exists(os.path.join(REPO, f)))


def read(rel):
    with open(os.path.join(REPO, rel), "rb") as f:
        return f.read()


def anchors(md):
    """Heading anchors the way GitHub builds them."""
    found = set()
    for h in re.findall(r"^#{1,6}\s+(.+?)\s*$", re.sub(r"(?s)```.*?```", "", md), re.M):
        h = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", h).lower()
        found.add(re.sub(r"[^\w\- ]", "", h).replace(" ", "-"))
    return found


class Repo(unittest.TestCase):
    files = git_files()

    def test_json_parses(self):
        for f in self.files:
            if f.endswith(".json"):
                with self.subTest(f):
                    json.loads(read(f).decode("utf-8-sig"))

    def test_links_in_documents(self):
        for f in self.files:
            if not f.endswith(".md") or f.startswith("runs/"):
                continue
            text = read(f).decode("utf-8").replace("\r\n", "\n")
            for target in re.findall(r"\]\(([^)\s]+)\)", re.sub(r"(?s)```.*?```", "", text)):
                if re.match(r"[a-z]+:", target):
                    continue
                path, _, anchor = unquote(target).partition("#")
                full = os.path.normpath(os.path.join(REPO, os.path.dirname(f), path)) if path else os.path.join(REPO, f)
                with self.subTest(f, target=target):
                    self.assertTrue(os.path.exists(full), "file not found")
                    if anchor and full.endswith(".md"):
                        with open(full, encoding="utf-8") as g:
                            self.assertIn(anchor, anchors(g.read()), "heading not found")

    def test_no_secret_is_tracked(self):
        for f in self.files:
            name = os.path.basename(f)
            with self.subTest(f):
                self.assertFalse(name == ".env" or name.endswith(".env") or f.startswith("state/"), "secret or state file")
                data = read(f)
                self.assertIsNone(KEY.search(data), "looks like an Anthropic API key")
                self.assertIsNone(WEBHOOK.search(data), "looks like a Make webhook address")

    def test_powershell_is_ascii(self):
        """Windows PowerShell 5.1 misreads non-ASCII in .ps1 files without a BOM (common.ps1)."""
        for f in self.files:
            if f.endswith(".ps1"):
                with self.subTest(f):
                    read(f).decode("ascii")


if __name__ == "__main__":
    unittest.main()
