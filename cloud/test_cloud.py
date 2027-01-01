"""Run with python -m unittest -v cloud.test_cloud; no Internet or LAN required."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from cloud import policy
from cloud.server import ORIGIN, Paused, Service, TrafficBudget
from media import MediaError, tool
from phone import _guard

EXAMPLE = {"url": "https://youtu.be/AbCdEf1_2-3?tracking=ignored", "format": "mp4", "quality": 720}


def _fake_job(args, directory, cancel, connection):
    path = Path(directory) / ("result." + args[2])
    with path.open("wb") as stream:
        stream.write(b"local test")
        stream.seek(81 * 1024 * 1024 - 3)
        stream.write(b"end")
    connection.send(("ready", path.name, "Original title.mp4"))


def _slow(args, directory, cancel, connection):
    cancel.wait(25)


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.server = Service(target=_fake_job)
        self.addCleanup(self.server.close)

    def request(self, path, method="GET", job="", payload=None, origin=ORIGIN, start=None):
        meta = {}
        body = json.dumps(payload).encode() if payload is not None else b""
        env = {"REQUEST_METHOD": method, "PATH_INFO": path, "wsgi.input": io.BytesIO(body),
               "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(body)),
               "HTTP_AUTHORIZATION": "Bearer " + job, "REMOTE_ADDR": "127.0.0.1"}
        if origin is not None:
            env["HTTP_ORIGIN"] = origin
        if start:
            env["HTTP_RANGE"] = start

        def response(code, headers):
            meta.update(dict(headers))
            meta["status"] = int(code.split()[0])

        data = b"".join(self.server(env, response))
        if data and meta.get("Content-Type", "").startswith("application/json"):
            data = json.loads(data)
        return meta, data

    def test_select_public_posts(self):
        self.assertEqual(policy.parse_job(EXAMPLE)[1], "https://www.youtube.com/watch?v=AbCdEf1_2-3")
        for link in ("https://www.instagram.com/reel/abcdefg/", "https://vm.tiktok.com/abcd123/",
                     "https://www.tiktok.com/@creator/video/1234567890123456789",
                     "https://www.facebook.com/reel/123456789", "https://fb.watch/abcdefgh/",
                     "https://x.com/creator/status/12345678", "https://vimeo.com/12345678",
                     "https://www.youtube.com/shorts/AbCdEf1_2-3", "https://reddit.com/r/Test/comments/abcd/test/"):
            self.assertTrue(policy.post_url(link)[1].startswith("https://"))
        for raw in ("https://127.0.0.1/", "https://[::1]/", "http://localhost/private",
                    "file:///tmp/input", "https://www.instagram.com/profile/",
                    "https://www.youtube.com/playlist?list=public", "https://example.org/redirect",
                    "https://www.youtube.com.example.org/watch?v=AbCdEf1_2-3",
                    "https://a:b@youtu.be/AbCdEf1_2-3", "https://youtu.be:1234/AbCdEf1_2-3",
                    "https://youtu.be/AbCdEf1_2-3/redirect", "https://example.org/remote.mp4"):
            with self.assertRaises(MediaError, msg=raw):
                policy.parse_job({**EXAMPLE, "url": raw})
        for change in ({"quality": True}, {"format": "raw"}, {"quality": 4320}, {"cookie": "test"}):
            with self.assertRaises(MediaError):
                policy.parse_job({**EXAMPLE, **change})

    def test_network_policy(self):
        for host in ("localhost", "example.org", "169.254.169.254", "googlevideo.com.invalid", "192.168.0.2"):
            with self.assertRaises(PermissionError):
                policy.check_network("youtube", "socket.getaddrinfo", (host, 443))
        for host in ("www.youtube.com", "s.googlevideo.com", "youtubei.googleapis.com"):
            policy.check_network("youtube", "socket.getaddrinfo", (host, 443))
        with self.assertRaises(PermissionError):
            policy.check_network("youtube", "socket.connect", (None, ("93.184.216.34", 80)))

        for address in ("127.0.0.1", "10.2.3.4", "169.254.169.254", "::1", "::ffff:127.0.0.1"):
            with self.assertRaises(PermissionError):
                policy.check_network("youtube", "socket.connect", (None, (address, 443)))
        for url in ("file:///tmp/file", "http://youtube.com", "https://example.org/", "https://a:b@youtube.com"):
            with self.assertRaises(PermissionError):
                policy.check_network("youtube", "urllib.Request", (url,))
        policy.check_network("youtube", "urllib.Request", ("https://www.youtube.com/watch?v=AbCdEf1_2-3",))

    def test_origin_and_limits(self):
        headers, result = self.request("/healthz", origin=None)
        self.assertTrue(result["ok"])
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        headers, _ = self.request("/api/download", "OPTIONS")
        self.assertEqual(headers["Access-Control-Allow-Origin"], ORIGIN)
        for origin in ("https://example.com", "null", None):
            headers, _ = self.request("/api/download", "POST", payload=EXAMPLE, origin=origin)
            self.assertEqual(headers["status"], 403)
            self.assertNotIn("Access-Control-Allow-Origin", headers)
        for _ in range(8):
            self.assertTrue(self.server.allowed("client", submit=True))
        self.assertFalse(self.server.allowed("client", submit=True))

    def test_job_and_range(self):
        headers, data = self.request("/api/download", "POST", payload=EXAMPLE)
        self.assertEqual(headers["status"], 202)
        token = data["job"]
        self.assertEqual(self.request("/api/status", job=token + "1")[0]["status"], 404)
        self.server.task.join(20)
        _, status = self.request("/api/status", job=token)
        self.assertEqual(status["state"], "ready")
        path = status["file"]
        self.assertNotIn(token, path)
        self.assertEqual(self.request(path, origin=None, method="HEAD")[0]["Content-Length"], str(81 * 1024 * 1024))
        headers, chunk = self.request(path, origin=None, start="bytes=-3")
        self.assertEqual((headers["status"], chunk), (206, b"end"))
        self.assertEqual(self.request(path, start="bytes=9-1")[0]["status"], 416)
        self.assertEqual(self.request(path + "1")[0]["status"], 404)
        self.assertEqual(self.request(path, origin="https://example.org")[0]["status"], 403)
        folder = self.server.jobs[token].path.parent
        self.server.jobs[token].expires = time.monotonic() - 1
        self.server.reap()
        self.assertFalse(folder.exists())
        self.assertEqual(self.request(path)[0]["status"], 404)

    @patch.dict(os.environ, {"QAES_MONTHLY_GB": "35", "QAES_STOP_UTC": ""})
    def test_reserve_ranges_before_transmission(self):
        self.server.budget = TrafficBudget()
        budget = self.server.budget
        self.assertEqual(budget.limit, 35_000_000_000)
        _, data = self.request("/api/download", "POST", payload=EXAMPLE)
        self.server.task.join(15)
        _, status = self.request("/api/status", job=data["job"])
        path = status["file"]
        budget.used = budget.limit - 4
        self.assertEqual(self.request(path, "HEAD", origin=None)[0]["status"], 200)
        self.assertEqual(self.request(path, origin=None)[0]["status"], 503)
        self.assertEqual(self.request(path, start="bytes=-5")[0]["status"], 503)
        self.assertEqual(budget.used, budget.limit - 4)
        self.assertEqual(self.request(path, start="bytes=-4")[0]["status"], 206)
        self.assertEqual(budget.used, budget.limit)
        self.assertEqual(self.request(path, start="bytes=-1")[0]["status"], 503)
        self.assertEqual(self.request("/api/download", "POST", payload=EXAMPLE)[0]["status"], 503)

    @patch.dict(os.environ, {"QAES_MONTHLY_GB": "1", "QAES_STOP_UTC": "2027-03-29"})
    def test_month_reset_restart_and_concurrent_reservations(self):
        now = datetime(2027, 2, 28, 23, 59, tzinfo=UTC)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "total.json"
            budget = TrafficBudget(path, lambda: now)
            def reserve(_):
                try:
                    budget.reserve(600_000_000)
                    return True
                except Paused:
                    return False
            with ThreadPoolExecutor(4) as pool:
                self.assertEqual(sum(pool.map(reserve, range(4))), 1)
            budget = TrafficBudget(path, lambda: now)
            self.assertEqual(budget.used, 600_000_000)
            with self.assertRaises(Paused):
                budget.reserve(500_000_000)
            now = datetime(2027, 3, 1, tzinfo=UTC)
            budget.reserve(20)
            self.assertEqual(budget.used, 20)
            now = datetime(2027, 3, 29, tzinfo=UTC)
            self.server.budget = budget
            with self.assertRaises(Paused):
                budget.reserve(1)
            self.assertEqual(self.request("/api/download", "POST", payload=EXAMPLE)[0]["status"], 503)
            self.assertEqual(self.request("/healthz", origin=None)[0]["status"], 200)
            self.assertIsNone(self.server.task)

    def test_deno_permissions(self):
        from yt_dlp.extractor.youtube.jsc._builtin.deno import DenoJCP

        deno = tool("deno")
        cmd = [deno or "deno", "run", *DenoJCP._DENO_BASE_OPTIONS, "--no-npm", "--cached-only", "-"]
        event = "subprocess.Popen"
        _guard(event, (cmd[0], cmd))
        policy.check_network("youtube", event, (cmd[0], cmd))
        for flag in ("--allow-net", "--allow-read", "-A", "--unsafely-ignore-certificate-errors"):
            with self.assertRaises(PermissionError):
                policy.check_network("youtube", event, (cmd[0], [*cmd, flag]))
        if deno:
            with tempfile.TemporaryDirectory() as folder:
                result = subprocess.run(cmd, input="console.log(7 * 6)", capture_output=True,
                                        text=True, check=True, timeout=20,
                                        env={**os.environ, "DENO_DIR": folder, "DENO_NO_UPDATE_CHECK": "1"})
                self.assertEqual(result.stdout.strip(), "42")

    def test_busy_cancel(self):
        self.server.target = _slow
        _, data = self.request("/api/download", "POST", payload=EXAMPLE)
        self.assertEqual(self.request("/api/download", "POST", payload=EXAMPLE)[0]["status"], 429)
        self.assertEqual(self.request("/api/cancel", "POST", job=data["job"])[0]["status"], 200)
        self.server.task.join(15)
        self.server.reap()
        self.assertNotIn(data["job"], self.server.jobs)

