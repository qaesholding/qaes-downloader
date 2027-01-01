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
import threading
import time
import unittest
from unittest.mock import patch

from cloud import policy
from cloud.server import CTX, MAX_WAITING, ORIGIN, STALLED, WAIT_LEASE, Paused, Service, TrafficBudget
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


class _ControlledWorker:
    """Block the active job until the test releases it, even with slow process startup."""

    def __init__(self):
        self.start_order = CTX.Queue()
        self.release = CTX.Semaphore(0)
        self.active = CTX.Value("i", 0)
        self.overlap = CTX.Event()
        self.peak = CTX.Value("i", 0)

    def __call__(self, args, directory, cancel, connection):
        quality = args[3]
        with self.active.get_lock():
            if self.active.value:
                self.overlap.set()
            self.active.value += 1
            self.peak.value = max(self.peak.value, self.active.value)
        try:
            self.start_order.put(quality)
            while not self.release.acquire(timeout=.1):
                if cancel.is_set():
                    return
            if quality == 360:
                connection.send(("error", "Synthetic extraction failure"))
            else:
                path = Path(directory) / "result.mp4"
                path.write_bytes(b"synthetic")
                connection.send(("ready", path.name, "Sample.mp4"))
        finally:
            with self.active.get_lock():
                self.active.value -= 1


class _EncoderWorker:
    """Model the duplex encoder handshake without running an actual conversion."""

    def __init__(self):
        self.admitted = CTX.Queue()
        self.release = CTX.Semaphore(0)
        self.begin = CTX.Event()
        self.begin.set()

    def __call__(self, args, directory, cancel, connection):
        quality = args[3]
        while not self.begin.wait(.1):
            if cancel.is_set():
                return
        connection.send({"phase": "awaiting_conversion", "progress": 85})
        connection.send("encode")
        while not connection.poll(.1):
            if cancel.is_set():
                return
        if connection.recv() != "encode":
            raise AssertionError("Missing encoder grant")
        self.admitted.put(quality)
        if quality == 360:
            # Simulate an encoder that hangs immediately after acquiring its slot.
            time.sleep(90)
            return
        connection.send({"phase": "converting", "progress": 90, "conversion": 40})
        while not self.release.acquire(timeout=.1):
            if cancel.is_set():
                return
        path = Path(directory) / "result.mp4"
        path.write_bytes(b"synthetic")
        connection.send(("ready", path.name, "Sample.mp4"))


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"QAES_MONTHLY_GB": "35", "QAES_STOP_UTC": ""}))
        self.server = Service(target=_fake_job, max_workers=1)
        self.addCleanup(self.server.close)

    def request(self, path, method="GET", job="", payload=None, origin=ORIGIN, start=None, addr="127.0.0.1"):
        meta = {}
        body = json.dumps(payload).encode() if payload is not None else b""
        env = {"REQUEST_METHOD": method, "PATH_INFO": path, "wsgi.input": io.BytesIO(body),
               "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(body)),
               "HTTP_AUTHORIZATION": "Bearer " + job, "REMOTE_ADDR": addr}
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
        self.assert_finished(token)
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
        self.assert_finished(data["job"])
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
            self.assertFalse(self.server.jobs)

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

    def controlled(self):
        worker = _ControlledWorker()
        self.server.target = worker
        return worker

    def submit(self, quality, client):
        headers, data = self.request("/api/download", "POST", payload={**EXAMPLE, "quality": quality},
                                     addr=f"192.0.2.{client}")
        self.assertEqual(headers["status"], 202, data)
        return data["job"]

    def status(self, key):
        headers, data = self.request("/api/status", job=key)
        self.assertEqual(headers["status"], 200, data)
        return data

    def assert_waiting(self, key, position, total):
        data = self.status(key)
        self.assertEqual((data["state"], data["position"], data["waiting"]), ("queued", position, total))
        self.assertFalse(data["file"])

    def assert_finished(self, key):
        deadline = time.monotonic() + 30
        while True:
            status = self.status(key)
            if status["state"] != "running" or time.monotonic() > deadline:
                self.assertEqual(status["state"], "ready", status)
                return
            time.sleep(.25)

    def test_fifo_positions_and_queued_cancel(self):
        worker = self.controlled()
        first = self.submit(240, 1)
        self.assertEqual(worker.start_order.get(timeout=30), 240)
        second = self.submit(480, 2)
        removed = self.submit(720, 3)
        last = self.submit(1080, 4)
        self.assertEqual(self.status(first)["state"], "running")
        self.assert_waiting(second, 1, 3)
        self.assert_waiting(removed, 2, 3)
        self.assert_waiting(last, 3, 3)
        self.assertEqual(self.request("/api/cancel", "POST", job=removed)[0]["status"], 200)
        self.assertEqual(self.request("/api/status", job=removed)[0]["status"], 404)
        self.assert_waiting(second, 1, 2)
        self.assert_waiting(last, 2, 2)

        worker.release.release()
        self.assertEqual(worker.start_order.get(timeout=30), 480)
        self.assertEqual(self.status(first)["state"], "ready")
        self.assertEqual(self.status(second)["state"], "running")
        self.assert_waiting(last, 1, 1)

        worker.release.release()
        self.assertEqual(worker.start_order.get(timeout=30), 1080)
        self.assertEqual(self.status(second)["state"], "ready")
        self.assertEqual(self.status(last)["state"], "running")
        worker.release.release()
        self.assert_finished(last)
        self.assertFalse(worker.overlap.is_set())

    def test_first_job_failure_and_active_cancel_do_not_stall_queue(self):
        worker = self.controlled()
        failed = self.submit(360, 1)
        self.assertEqual(worker.start_order.get(timeout=30), 360)
        cancel = self.submit(720, 2)
        final = self.submit(240, 3)
        self.assert_waiting(final, 2, 2)
        worker.release.release()
        self.assertEqual(worker.start_order.get(timeout=30), 720)
        self.assertEqual(self.status(failed)["state"], "error")
        self.assertTrue(self.status(failed)["error"])
        self.assert_waiting(final, 1, 1)
        self.assertEqual(self.request("/api/cancel", "POST", job=cancel)[0]["status"], 200)
        self.assertEqual(worker.start_order.get(timeout=30), 240)
        self.assertEqual(self.request("/api/status", job=cancel)[0]["status"], 404)
        worker.release.release()
        self.assert_finished(final)
        self.assertFalse(worker.overlap.is_set())

    def test_waiting_lease_and_refresh(self):
        worker = self.controlled()
        first = self.submit(240, 1)
        self.assertEqual(worker.start_order.get(timeout=30), 240)
        abandoned = self.submit(480, 2)
        present = self.submit(720, 3)
        with self.server.lock:
            old = time.monotonic() - WAIT_LEASE / 2
            self.server.jobs[present].last_seen = old
        self.assert_waiting(present, 2, 2)
        with self.server.lock:
            self.assertGreater(self.server.jobs[present].last_seen, old)
            self.server.jobs[abandoned].last_seen = time.monotonic() - WAIT_LEASE - 1
        self.server.reap()
        self.assertEqual(self.request("/api/status", job=abandoned)[0]["status"], 404)
        self.assert_waiting(present, 1, 1)
        self.assertEqual(self.status(first)["state"], "running")
        worker.release.release()
        self.assertEqual(worker.start_order.get(timeout=30), 720)
        worker.release.release()
        self.assert_finished(present)
        self.assertFalse(worker.overlap.is_set())

    def test_simultaneous_clients_start_only_one_worker(self):
        worker = self.controlled()
        qualities = (240, 480, 720, 1080)
        barrier = threading.Barrier(len(qualities), timeout=30)

        def simultaneous(index):
            barrier.wait()
            return self.submit(qualities[index], index + 1)

        with ThreadPoolExecutor(len(qualities)) as pool:
            tickets = list(pool.map(simultaneous, range(len(qualities))))
        self.assertEqual(len(set(tickets)), len(qualities))
        first = worker.start_order.get(timeout=30)
        states = [self.status(key) for key in tickets]
        self.assertEqual(states[qualities.index(first)]["state"], "running")
        queued = [state for state in states if state["state"] == "queued"]
        self.assertEqual(sorted(state["position"] for state in queued), [1, 2, 3])
        self.assertEqual({state["waiting"] for state in queued}, {3})
        self.assertEqual(worker.active.value, 1)
        self.assertFalse(worker.overlap.is_set())

    def test_shared_proxy_accepts_a_full_queue_and_polling_from_one_address(self):
        worker = _ControlledWorker()
        self.server = Service(target=worker, shared_proxy=True, max_workers=1)
        self.addCleanup(self.server.close)
        _, data = self.request("/api/download", "POST", payload=EXAMPLE)
        tickets = [data["job"]]
        self.assertEqual(worker.start_order.get(timeout=30), EXAMPLE["quality"])
        for _ in range(MAX_WAITING):
            headers, data = self.request("/api/download", "POST", payload=EXAMPLE)
            self.assertEqual(headers["status"], 202, data)
            tickets.append(data["job"])
        self.assertEqual(len(set(tickets)), 17)
        for index in range(300):
            offset = index % len(tickets)
            state = self.status(tickets[offset])
            self.assertEqual(state["state"], "queued" if offset else "running")
            if offset:
                self.assertEqual((state["position"], state["waiting"]), (offset, MAX_WAITING))
        self.assertFalse(worker.overlap.is_set())
        # The service-wide budget still applies when clients share one proxy.
        for _ in range(32 - len(tickets)):
            self.assertTrue(self.server.allowed("127.0.0.1", submit=True))
        self.assertFalse(self.server.allowed("127.0.0.1", submit=True))

    def test_five_active_workers_and_sixteen_waiting_behind_shared_proxy(self):
        worker = _ControlledWorker()
        self.server = Service(target=worker, shared_proxy=True)
        self.addCleanup(self.server.close)
        # Every request has the same observed proxy address. Distinct qualities
        # let the parent identify the sixth and seventh processes as they start.
        running = [self.submit(240, 1) for _ in range(5)]
        self.assertEqual([worker.start_order.get(timeout=30) for _ in running], [240] * 5)
        waiting = [self.submit(value, 1) for value in [720, 1080] + [480] * 14]
        self.assertEqual(len(set(running + waiting)), 21)
        self.assertEqual(worker.active.value, 5)
        headers, _ = self.request("/api/download", "POST", payload=EXAMPLE, addr="192.0.2.1")
        self.assertEqual(headers["status"], 429)
        for index, key in enumerate(running + waiting):
            status = self.status(key)
            self.assertEqual((status["active"], status["capacity"]), (5, 5))
            if index < 5:
                self.assertEqual(status["state"], "running")
            else:
                self.assertEqual(status["state"], "queued")
                self.assertEqual((status["position"], status["waiting"]), (index - 4, 16))

        worker.release.release()
        self.assertEqual(worker.start_order.get(timeout=30), 720)
        self.assertEqual(sum(self.status(key)["state"] == "ready" for key in running), 1)
        sixth = self.status(waiting[0])
        self.assertEqual((sixth["state"], sixth["active"], sixth["capacity"]), ("running", 5, 5))
        self.assert_waiting(waiting[1], 1, 15)
        self.assert_waiting(waiting[-1], 15, 15)

        self.assertEqual(self.request("/api/cancel", "POST", job=waiting[0])[0]["status"], 200)
        self.assertEqual(worker.start_order.get(timeout=30), 1080)
        self.assertEqual(self.request("/api/status", job=waiting[0])[0]["status"], 404)
        self.assertEqual(self.status(waiting[1])["state"], "running")
        self.assert_waiting(waiting[2], 1, 14)
        self.assertEqual(self.request("/api/cancel", "POST", job=waiting[2])[0]["status"], 200)
        self.assert_waiting(waiting[3], 1, 13)
        self.assert_waiting(waiting[-1], 13, 13)
        self.assertEqual(worker.active.value, 5)
        self.assertEqual(worker.peak.value, 5)

    def await_status(self, key, **expected):
        deadline = time.monotonic() + 30
        while True:
            status = self.status(key)
            if all(status.get(field) == value for field, value in expected.items()):
                return status
            if status["state"] in {"ready", "error"} or time.monotonic() >= deadline:
                self.fail(f"Expected {expected}, got {status}")
            time.sleep(.2)

    def test_encoder_capacity_and_cancel_release(self):
        worker = _EncoderWorker()
        self.server = Service(target=worker, shared_proxy=True, max_workers=5)
        self.addCleanup(self.server.close)
        first = self.submit(240, 1)
        self.assertEqual(worker.admitted.get(timeout=30), 240)
        second = self.submit(480, 1)
        self.assertEqual(worker.admitted.get(timeout=30), 480)
        third = self.submit(720, 1)
        self.await_status(third, state="running", phase="awaiting_conversion", progress=85, encoderPosition=1)
        for key in (first, second):
            self.await_status(key, state="running", phase="converting", progress=90, conversion=40)
        self.assertEqual(self.request("/api/cancel", "POST", job=first)[0]["status"], 200)
        self.assertEqual(worker.admitted.get(timeout=30), 720)
        self.assertEqual(self.request("/api/status", job=first)[0]["status"], 404)
        status = self.await_status(third, state="running", phase="converting", progress=90, conversion=40)
        self.assertNotIn("encoderPosition", status)
        self.assertEqual(self.status(second)["state"], "running")
        worker.release.release()
        worker.release.release()
        self.assert_finished(second)
        self.assert_finished(third)
        self.assertFalse(self.server.encoders)

    def test_stall_at_85_frees_encoder_and_advances_the_queue(self):
        worker = _EncoderWorker()
        self.server.target = worker
        stalled = self.submit(360, 1)
        self.assertEqual(worker.admitted.get(timeout=30), 360)
        self.await_status(stalled, phase="awaiting_conversion", progress=85)
        # Keep the successor at the download phase until the real timeout is restored.
        worker.begin.clear()
        successor = self.submit(720, 2)
        self.assert_waiting(successor, 1, 1)
        with patch("cloud.server.STALL_SECONDS", 0):
            self.await_status(stalled, state="error", error=STALLED)
            self.await_status(successor, state="running")
            self.assertFalse(self.server.encoders)
        worker.begin.set()
        self.assertEqual(worker.admitted.get(timeout=30), 720)
        self.await_status(successor, phase="converting", progress=90, conversion=40)
        worker.release.release()
        self.assert_finished(successor)

    def test_full_waiting_queue_and_reclaimed_slot(self):
        worker = self.controlled()
        self.submit(240, 1)
        self.assertEqual(worker.start_order.get(timeout=30), 240)
        waiting = [self.submit(480, index + 2) for index in range(MAX_WAITING)]
        self.assert_waiting(waiting[-1], MAX_WAITING, MAX_WAITING)
        headers, _ = self.request("/api/download", "POST", payload=EXAMPLE, addr="192.0.2.230")
        self.assertEqual(headers["status"], 429)
        self.assertEqual(self.request("/api/cancel", "POST", job=waiting[0])[0]["status"], 200)
        self.assert_waiting(waiting[-1], MAX_WAITING - 1, MAX_WAITING - 1)
        newcomer = self.submit(720, 231)
        self.assert_waiting(newcomer, MAX_WAITING, MAX_WAITING)
        self.assertFalse(worker.overlap.is_set())
