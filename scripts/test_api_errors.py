"""What the PowerShell scripts do when the API says no. A local server plays the API: no key, no cost.
Windows only (PowerShell 5.1 and curl.exe). Run: python scripts/test_api_errors.py  (from the repo root)."""
import glob
import http.server
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
LIMIT = {"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}}


class Api(http.server.BaseHTTPRequestHandler):
    """Answers with the next item of server.plan: (status, headers, body). The last one repeats."""

    def answer(self):
        self.rfile.read(int(self.headers.get("content-length") or 0))
        plan = self.server.plan
        status, headers, body = plan.pop(0) if len(plan) > 1 else plan[0]
        self.server.hits += 1
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("content-length", str(len(data) + (50 if status == 299 else 0)))   # 299: cut off mid-body
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = answer

    def log_message(self, *args):
        pass


@unittest.skipUnless(os.name == "nt" and shutil.which("powershell") and shutil.which("curl.exe"), "needs Windows PowerShell")
class ApiErrors(unittest.TestCase):
    def run_ps(self, plan, command):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Api)
        server.plan, server.hits = list(plan), 0
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.tmp = tempfile.mkdtemp(prefix="\u05d1\u05d3\u05d9\u05e7\u05d4 ")   # a Hebrew folder name with a space
        self.addCleanup(shutil.rmtree, self.tmp, True)
        script = (f". '{HERE}\\common.ps1'; $ApiBase = 'http://127.0.0.1:{server.server_port}'; $T = '{self.tmp}'; "
                  "try { " + command + " } catch { Write-Output \"THROWN $_\" }")
        out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                             env={**os.environ, "ANTHROPIC_API_KEY": "local-test"})
        return out.stdout + out.stderr, server.hits

    def test_429_waits_and_tries_again(self):
        out, hits = self.run_ps([(429, {"retry-after": "1"}, LIMIT), (200, {}, {"id": "ok1"})], "(Invoke-Api GET '/x').id")
        self.assertIn("ok1", out)
        self.assertEqual(hits, 2)

    def test_429_stops_after_three_attempts(self):
        out, hits = self.run_ps([(429, {"retry-after": "0"}, LIMIT)], "Invoke-Api GET '/x'")
        self.assertIn("THROWN", out)
        self.assertEqual(hits, 3)

    def test_429_without_retry_after_is_a_spend_limit(self):
        out, hits = self.run_ps([(429, {}, LIMIT)], "Invoke-Api GET '/x'")
        self.assertIn("spend limit", out)
        self.assertEqual(hits, 1)

    def test_error_shows_the_text_from_the_server(self):
        for status in (400, 401, 429):
            with self.subTest(status):
                out, _ = self.run_ps([(status, {}, LIMIT)], "Invoke-Api GET '/x'")
                self.assertIn("slow down", out)

    def test_400_and_401_are_not_retried(self):
        for status in (400, 401):
            with self.subTest(status):
                out, hits = self.run_ps([(status, {"retry-after": "0"}, LIMIT)], "Invoke-Api GET '/x'")
                self.assertIn(f"HTTP {status}", out)
                self.assertEqual(hits, 1)

    def test_long_wait_is_refused(self):
        out, hits = self.run_ps([(429, {"retry-after": "99999"}, LIMIT)], "Invoke-Api GET '/x'")
        self.assertIn("99999", out)
        self.assertEqual(hits, 1)

    def test_download_saves_the_exact_bytes(self):
        data = "\u05d4\u05e6\u05e2\u05d4 123".encode() + b"\x00\xff"
        out, hits = self.run_ps([(429, {"retry-after": "0"}, LIMIT), (200, {}, data)], "Save-ApiFile 'f1' \"$T\\quote.html\"")
        self.assertNotIn("THROWN", out)
        with open(os.path.join(self.tmp, "quote.html"), "rb") as f:
            self.assertEqual(f.read(), data)
        self.assertEqual(os.listdir(self.tmp), ["quote.html"])

    def test_failed_download_leaves_no_file(self):
        for plan in ([(404, {}, LIMIT)], [(429, {"retry-after": "0"}, LIMIT)], [(299, {}, b"half")]):
            with self.subTest(plan[0][0]):
                out, _ = self.run_ps(plan, "Save-ApiFile 'f1' \"$T\\quote.html\"")
                self.assertIn("THROWN", out)
                self.assertEqual(os.listdir(self.tmp), [])

    def test_upload_returns_the_file_or_throws(self):
        make = "[System.IO.File]::WriteAllText(\"$T\\email.txt\", 'hi'); "
        out, hits = self.run_ps([(429, {"retry-after": "0"}, LIMIT), (200, {}, {"id": "file_9"})], make + '(Send-ApiFile "$T\\email.txt").id')
        self.assertIn("file_9", out)
        self.assertEqual(hits, 2)
        out, _ = self.run_ps([(401, {}, LIMIT)], make + 'Send-ApiFile "$T\\email.txt"')
        self.assertIn("HTTP 401", out)


class Estimate(unittest.TestCase):
    def test_batch_estimate_uses_the_highest_saved_cost(self):
        costs = []
        for path in glob.glob(os.path.join(REPO, "runs", "*", "run-summary.json")):
            with open(path, encoding="utf-8-sig") as f:
                costs.append(float(json.load(f)["usage"]["list_cost"]["amount"]) / 100)
        with open(os.path.join(HERE, "run-batch.ps1"), encoding="ascii") as f:
            used = float(re.search(r"\$UsdPerRunHigh = ([\d.]+)", f.read()).group(1))
        self.assertAlmostEqual(used, max(costs), places=2)


if __name__ == "__main__":
    unittest.main()
