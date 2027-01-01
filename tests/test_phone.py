"""Phone server checks. Bind only to loopback and never contact a social site."""
from http.client import HTTPConnection
import json
from pathlib import Path
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import phone
from tests.test_media import sample

_worker = phone._worker


def _sample_worker(job, directory, cancel, connection):
    sample(Path(directory) / "source.mp4", "640x360")

    def synthetic(url, output, quality, folder, *args):
        return {"title": "Prueba de vídeo"}

    with patch("socket.getaddrinfo", return_value=[(None, None, None, None, ("93.184.216.34", 443))]), \
            patch("media._extract", synthetic):
        _worker(job, directory, cancel, connection)


def _large_worker(job, directory, cancel, connection):
    with (Path(directory) / "result.mp4").open("wb") as file:
        file.truncate(81 * 1024 * 1024)
        file.seek(-3, 2)
        file.write(b"end")
    connection.send(("ready", "result.mp4", "Grande.mp4"))


def _waiting_worker(job, directory, cancel, connection):
    connection.send(19)
    cancel.wait(15)


class PhoneTests(unittest.TestCase):
    def setUp(self):
        self.phone = phone.PhoneServer()
        self.addCleanup(self.phone.stop)
        with patch("phone._lan_ip", return_value="127.0.0.1"):
            pairing = self.phone.start()
        self.assertTrue(pairing["qr"].startswith("data:image/png;base64,"))
        self.link = urlsplit(pairing["url"])
        self.auth = {"Authorization": "Bearer " + self.link.fragment}
        self.job = {"url": "https://example.org/video", "format": "mp4", "quality": 240}

    def request(self, path, body=None, headers=None, method=None, stream=False):
        conn = HTTPConnection(self.link.hostname, self.link.port, timeout=10)
        try:
            headers = (self.auth if headers is None else headers).copy()
            if body is not None:
                headers["Content-Type"] = "application/json"
                body = json.dumps(body)
            conn.request(method or ("GET" if body is None else "POST"), path, body, headers)
            response = conn.getresponse()
            if stream:
                count = 0
                while chunk := response.read(1024 * 256):
                    count += len(chunk)
                return response, count
            data = response.read()
            return response, data
        finally:
            conn.close()

    def wait_for(self, state):
        deadline = time.monotonic() + 30
        while True:
            status = json.loads(self.request("/api/status")[1])
            if status["state"] == state:
                return status
            if time.monotonic() > deadline or status["state"] == "error":
                self.fail(status)
            time.sleep(.1)

    def test_access(self):
        self.assertEqual(self.request("/", headers={})[0].status, 200)
        self.assertEqual(self.request("/brand.svg", headers={})[0].status, 200)
        self.assertEqual(self.request("/../app.py")[0].status, 404)
        self.assertEqual(self.request("/api/status", headers={})[0].status, 401)
        self.assertEqual(self.request("/api/download", self.job, {})[0].status, 401)
        for field, value in [("Host", "invalid.example"), ("Origin", "https://invalid.example")]:
            r, _ = self.request("/api/download", self.job, {**self.auth, field: value})
            self.assertEqual(r.status, 403)
            self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
        self.assertEqual(self.wait_for("idle")["file"], "")

    def test_validation(self):
        for url in ("file:///test", "http://127.0.0.1", "https://localhost", "http://[::1]",
                    "https://x:y@example.org", "https://10.0.0.1", "http://service.local",
                    "https://example.org:8080/"):
            self.assertEqual(self.request("/api/download", {**self.job, "url": url})[0].status, 400, url)
        for quality in (120, 9999, None, 240.0, True):
            self.assertEqual(self.request("/api/download", {**self.job, "quality": quality})[0].status, 400)
        for address in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "192.168.1.1", "::1", "::ffff:127.0.0.1"):
            with self.assertRaises(PermissionError):
                phone._guard("socket.connect", (None, (address, 443)))
        with self.assertRaises(PermissionError):
            phone._guard("subprocess.Popen", ("ffmpeg", ["ffmpeg", "-i", "https://example.org"]))
        phone._guard("socket.connect", (None, ("93.184.216.34", 443)))

    def test_convert_and_serve(self):
        for output, quality in (("mp4", 240), ("mp3", 192)):
            job = {**self.job, "format": output, "quality": quality}
            with patch("phone._worker", _sample_worker):
                self.assertEqual(self.request("/api/download", job)[0].status, 200)
                status = self.wait_for("ready")
            self.assertEqual(status["progress"], 100)
            self.assertTrue(status["name"].endswith("." + output))
            self.assertNotIn(self.link.fragment, status["file"])
            response, data = self.request(status["file"], headers={})
            self.assertEqual(response.status, 200)
            self.assertIn("attachment;", response.getheader("Content-Disposition"))
            self.assertIn("Prueba%20de%20v%C3%ADdeo", response.getheader("Content-Disposition"))
            self.assertGreater(len(data), 100)
            self.assertEqual(self.request(status["file"] + "x")[0].status, 404)
            self.assertEqual(self.request("/api/cancel", {})[0].status, 200)
            self.assertEqual(self.request(status["file"])[0].status, 404)

    def test_large_file_and_ranges(self):
        with patch("phone._worker", _large_worker):
            self.assertEqual(self.request("/api/download", self.job)[0].status, 200)
            path = self.wait_for("ready")["file"]
        size = 81 * 1024 * 1024
        self.assertEqual(self.request(path, method="HEAD")[0].getheader("Content-Length"), str(size))
        self.assertEqual(self.request(path, stream=True)[1], size)
        response, tail = self.request(path, headers={"Range": "bytes=-3"})
        self.assertEqual((response.status, tail), (206, b"end"))
        self.assertEqual(response.getheader("Content-Range"), f"bytes {size-3}-{size-1}/{size}")
        self.assertEqual(self.request(path, headers={"Range": "bytes=1-3"})[1], b"\x00" * 3)
        self.assertEqual(self.request(path, headers={"Range": f"bytes={size}-"})[0].status, 416)
        folder = self.phone._server.path.parent
        self.phone.stop()
        self.assertFalse(folder.exists())

    def test_cancel_and_busy(self):
        with patch("phone._worker", _waiting_worker):
            self.assertEqual(self.request("/api/download", self.job)[0].status, 200)
            self.wait_for("running")
            self.assertEqual(self.request("/api/download", self.job)[0].status, 409)
            self.assertEqual(self.request("/api/cancel", {})[0].status, 200)
            self.wait_for("idle")


if __name__ == "__main__":
    unittest.main()
