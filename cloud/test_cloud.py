"""Run with python -m unittest -v cloud.test_cloud; no Internet or LAN required."""
from __future__ import annotations

import io
import json
from pathlib import Path
import time
import unittest

from cloud import policy
from cloud.server import ORIGIN, Service
from media import MediaError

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

    def test_busy_cancel(self):
        self.server.target = _slow
        _, data = self.request("/api/download", "POST", payload=EXAMPLE)
        self.assertEqual(self.request("/api/download", "POST", payload=EXAMPLE)[0]["status"], 429)
        self.assertEqual(self.request("/api/cancel", "POST", job=data["job"])[0]["status"], 200)
        self.server.task.join(15)
        self.server.reap()
        self.assertNotIn(data["job"], self.server.jobs)

