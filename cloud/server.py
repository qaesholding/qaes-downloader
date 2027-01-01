"""Bounded FIFO queue, expiring jobs and streaming HTTP delivery."""
from __future__ import annotations

import atexit
from collections import OrderedDict, deque
from datetime import UTC, datetime
from http import HTTPStatus
import json
import multiprocessing
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import sys
import tempfile
import threading
import time
from urllib.parse import quote

from cloud.policy import parse_job, worker
from media import MediaError
from phone import _range

ORIGIN = "https://qaes-downloader.vercel.app"
BUSY = "El servidor está ocupado. Vuelve a intentarlo en unos minutos."
FULL = "La fila está llena. Vuelve a intentarlo en unos minutos."
EXPIRED = "La descarga venció o se canceló. Vuelve a pegar el enlace."
FAILED = "No pudimos descargar esta publicación. Revisa si es pública o prueba desde la app de escritorio."
MAX_WORKERS = 5
MAX_ENCODERS = 2
MAX_WAITING = 16
WAIT_LEASE = 180
MAX_SECONDS = 12 * 60
ENCODE_SECONDS = 30 * 60
STALL_SECONDS = 90
STALLED = "La conversión dejó de avanzar. Vuelve a intentarlo o elige otra calidad."
TIMED_OUT = "Se agotó el tiempo de preparación. Prueba otra calidad o usa la app de escritorio."
LIFETIME = 10 * 60
MIN_FREE = 128 * 1024 * 1024
# On Linux the clean fork server shares the read-only downloader imports
# across workers without forking the multithreaded HTTP process.
CTX = multiprocessing.get_context("forkserver" if sys.platform == "linux" else "spawn")
if sys.platform == "linux":
    CTX.set_forkserver_preload(["cloud.policy"])


class Paused(Exception):
    """A deployment-level cost guard stopped this request."""


class TrafficBudget:
    """Monthly reservations for one server process. Never track user information."""

    def __init__(self, path=None, clock=None):
        self.path = path
        self.clock = clock or (lambda: datetime.now(UTC))
        limit = os.environ.get("QAES_MONTHLY_GB", "35")
        if limit != "off" and not re.fullmatch(r"[0-9]{1,6}", limit):
            raise ValueError("QAES_MONTHLY_GB must be an integer or off")
        self.limit = None if limit == "off" else int(limit) * 1_000_000_000
        cutoff = os.environ.get("QAES_STOP_UTC", "")
        self.stop_at = datetime.strptime(cutoff, "%Y-%m-%d").replace(tzinfo=UTC) if cutoff else None
        self.lock = threading.Lock()
        self.month = self.clock().strftime("%Y-%m")
        self.used = 0
        if path and path.exists():
            saved = json.loads(path.read_text(encoding="ascii"))
            datetime.strptime(saved["month"], "%Y-%m")
            if type(saved["used"]) is not int or saved["used"] < 0:
                raise ValueError("Invalid traffic counter")
            self.month, self.used = saved["month"], saved["used"]

    def stopped(self):
        return self.stop_at is not None and self.clock() >= self.stop_at

    def reserve(self, length=0):
        """Check availability or reserve an entire transfer before sending HTTP headers."""
        with self.lock:
            if self.stopped():
                raise Paused("El servicio móvil está en pausa. Puedes usar la app de escritorio.")
            month = self.clock().strftime("%Y-%m")
            if month > self.month:
                self.month, self.used = month, 0
            if self.limit is None:
                return
            if self.used >= self.limit or self.used + length > self.limit:
                raise Paused("No queda suficiente tráfico mensual. Prueba con la app de escritorio.")
            if not length:
                return
            if self.path:
                # Persist before sending bytes so a process restart cannot free spent traffic.
                temporary = self.path.with_suffix(".tmp")
                try:
                    with temporary.open("w", encoding="ascii") as stream:
                        json.dump({"month": self.month, "used": self.used + length}, stream)
                        stream.flush()
                        os.fsync(stream.fileno())
                    temporary.replace(self.path)
                except OSError:
                    raise Paused("No se pudo reservar la descarga. Inténtalo más tarde.") from None
            self.used += length


class Job:
    def __init__(self, output):
        self.output = output
        self.cancel = threading.Event()
        self.directory = tempfile.TemporaryDirectory(prefix="qaes-", ignore_cleanup_errors=True)
        self.expires = float("inf")
        self.readers = 0
        self.last_seen = time.monotonic()
        self.status = dict(state="queued", progress=0, error="", file="", name="")

    @property
    def path(self):
        return Path(self.directory.name) / ("result." + self.output)

    def finish(self, result):
        self.expires = time.monotonic() + LIFETIME
        if (not self.cancel.is_set() and result[0] == "ready" and self.path.name == result[1]
                and not self.path.is_symlink() and self.path.is_file() and self.path.stat().st_size):
            for item in self.path.parent.iterdir():
                if item != self.path:
                    if item.is_dir() and not item.is_symlink():
                        shutil.rmtree(item, ignore_errors=True)
                    else:
                        try:
                            item.unlink()
                        except OSError:
                            pass
            file = "/file/" + secrets.token_urlsafe(32) + "." + self.output
            name = "QaesDownloader." + self.output
            self.status.update(state="ready", progress=100, file=file, name=name)
        else:
            self.directory.cleanup()
            self.status.update(state="error", error=result[1] if result[0] == "error" else FAILED)
            self.expires = time.monotonic() + (0 if self.cancel.is_set() else 120)


def terminate(child):
    child.join(1.5)
    if child.is_alive():
        try:
            if os.name == "posix" and os.getpgid(child.pid) == child.pid:
                os.killpg(child.pid, signal.SIGKILL)
            else:
                child.kill()
        except ProcessLookupError:
            pass
        child.join(2)
    if not child.is_alive():
        child.close()


class Service:
    def __init__(self, target=worker, budget=None, *, shared_proxy=False, max_workers=MAX_WORKERS):
        if type(max_workers) is not int or not 1 <= max_workers <= MAX_WORKERS:
            raise ValueError("Invalid worker limit")
        self.max_workers = max_workers
        self.budget = budget or TrafficBudget()
        self.target = target
        self.jobs = {}
        # Only pending jobs retain their source URL. Finished downloads never
        # occupy a place in line, even while a client is streaming a result.
        self.waiting = OrderedDict()
        self.active = {}
        # The parent owns the encoder queue so an interrupted process cannot
        # permanently take a slot with it. Only full video re-encodes queue here.
        self.encoders = OrderedDict()
        self.shared_proxy = shared_proxy
        self.lock = threading.RLock()
        self.submitted = deque()
        self.requests = deque()
        self.stopping = threading.Event()
        threading.Thread(target=self.reaper, daemon=True).start()

    def reap(self):
        with self.lock:
            now = time.monotonic()
            for key, job in list(self.jobs.items()):
                if key in self.waiting and (job.cancel.is_set() or now - job.last_seen >= WAIT_LEASE):
                    self.waiting.pop(key)
                    job.expires = 0
                if job.expires <= now and not job.readers:
                    self.jobs.pop(key)
                    job.directory.cleanup()

    def reaper(self):
        while not self.stopping.wait(10):
            self.reap()

    def close(self):
        self.stopping.set()
        with self.lock:
            for job in self.jobs.values():
                job.cancel.set()
            tasks = list(self.active.values())
        for task in tasks:
            task.join(6)
        with self.lock:
            for job in self.jobs.values():
                job.directory.cleanup()
            self.jobs.clear()
            self.waiting.clear()

    def allowed(self, addr, submit=False):
        now = time.monotonic()
        recent = self.submitted if submit else self.requests
        # Addresses do not leave the process or enter persistent logs.
        key = hash(addr)
        period, individual, total = (600, 8, 32) if submit else (60, 210, 1200)
        # Without a verified forwarding proxy we only see the load balancer.
        # Apply the global cap instead of charging every phone to one client.
        if self.shared_proxy:
            individual = total
        with self.lock:
            while recent and recent[0][0] < now - period:
                recent.popleft()
            if len(recent) >= total or sum(ip == key for _, ip in recent) >= individual:
                return False
            recent.append((now, key))
            return True

    def submit(self, args, addr):
        with self.lock:
            self.reap()
            self.budget.reserve()
            if self.stopping.is_set() or len(self.waiting) >= MAX_WAITING:
                return None
            if not self.allowed(addr, submit=True) or shutil.disk_usage(tempfile.gettempdir()).free < MIN_FREE:
                return None
            key = secrets.token_urlsafe(32)
            self.jobs[key] = Job(args[2])
            self.waiting[key] = args
            self._advance()
            return key

    def _advance(self):
        """Claim the oldest live request under the same lock as submit/cancel."""
        if self.stopping.is_set():
            return
        self.reap()
        while self.waiting and len(self.active) < self.max_workers:
            key, args = self.waiting.popitem(last=False)
            job = self.jobs[key]
            try:
                # Space and the monthly allowance may have changed while waiting.
                self.budget.reserve()
                if shutil.disk_usage(job.directory.name).free < MIN_FREE:
                    raise Paused("Falta espacio temporal en el servidor. Inténtalo más tarde.")
                job.status.update(state="running", phase="downloading")
                task = threading.Thread(target=self.monitor, args=(job, args), daemon=True)
                self.active[job] = task
                task.start()
            except (OSError, RuntimeError, Paused) as error:
                self.active.pop(job, None)
                job.finish(("error", str(error) if isinstance(error, Paused) else FAILED))

    def _update(self, job, data):
        """Apply only public progress fields, never worker paths or metadata."""
        with self.lock:
            if isinstance(data, int):
                job.status["progress"] = min(99, max(job.status["progress"], data))
                return
            phase = data["phase"]
            if phase not in {"merging", "awaiting_conversion", "converting", "finalizing"}:
                raise ValueError("Unknown phase")
            job.status.update(phase=phase, progress=min(99, max(job.status["progress"], int(data["progress"]))))
            if data.get("conversion") is None:
                job.status.pop("conversion", None)
            else:
                job.status["conversion"] = min(100, max(0, int(data["conversion"])))

    def _grant_encoder(self, job, child, pipe):
        with self.lock:
            self.encoders[job] = None
        deadline = time.monotonic() + ENCODE_SECONDS
        while child.is_alive() and not job.cancel.is_set() and not self.budget.stopped():
            with self.lock:
                if list(self.encoders).index(job) < MAX_ENCODERS:
                    pipe.send("encode")
                    return True
            if time.monotonic() >= deadline:
                break
            job.cancel.wait(.25)
        return False

    def monitor(self, job, args):
        result = ("error", FAILED)
        try:
            reader, writer = CTX.Pipe()
            with reader, writer:
                # Never reuse a killed process's synchronization primitives in
                # HTTP handlers. A worker timeout must also preserve its error.
                stop = CTX.Event()
                child = CTX.Process(target=self.target, args=(args, job.directory.name, stop, writer), daemon=True)
                child.start()
                writer.close()
                deadline = time.monotonic() + MAX_SECONDS
                activity = None
                try:
                    while not job.cancel.is_set():
                        if self.budget.stopped():
                            result = ("error", "El servicio móvil está en pausa. Usa la app de escritorio.")
                            break
                        now = time.monotonic()
                        if now > deadline:
                            result = ("error", TIMED_OUT)
                            break
                        if activity is not None and now - activity > STALL_SECONDS:
                            result = ("error", STALLED)
                            break
                        if shutil.disk_usage(job.directory.name).free < MIN_FREE:
                            result = ("error", "Falta espacio temporal en el servidor. Inténtalo más tarde.")
                            break
                        if reader.poll(0.25):
                            data = reader.recv()
                            if isinstance(data, (int, dict)):
                                self._update(job, data)
                                if job.status["progress"] >= 85:
                                    activity = time.monotonic()
                            elif data == "encode":
                                if not self._grant_encoder(job, child, reader):
                                    result = ("error", TIMED_OUT)
                                    break
                                activity = time.monotonic()
                                deadline = activity + ENCODE_SECONDS
                            else:
                                result = data
                                break
                        elif not child.is_alive():
                            break
                finally:
                    if child.is_alive():
                        stop.set()
                    terminate(child)
        except (EOFError, KeyError, OSError, RuntimeError, TypeError, ValueError):
            result = ("error", FAILED)
        finally:
            with self.lock:
                try:
                    job.finish(result)
                except OSError:
                    job.status.update(state="error", error=FAILED)
                    job.expires = time.monotonic() + 120
                finally:
                    self.encoders.pop(job, None)
                    self.active.pop(job, None)
                    self._advance()

    def file(self, path, env, respond):
        with self.lock:
            job = next((j for j in self.jobs.values() if j.status["file"] == path), None)
            if not job or job.cancel.is_set() or job.expires < time.monotonic():
                return respond(404, {"error": EXPIRED})
            if job.readers >= 2 or sum(j.readers for j in self.jobs.values()) >= MAX_WORKERS:
                return respond(429, {"error": BUSY})
            size = job.path.stat().st_size
            header = env.get("HTTP_RANGE")
            try:
                start, end = _range(header, size)
            except ValueError:
                return respond(416, {}, [("Content-Range", f"bytes */{size}")])
            length = end - start + 1
            mime = "video/mp4" if job.output == "mp4" else "audio/mpeg"
            headers = [
                ("Content-Type", mime), ("Content-Length", str(length)), ("Accept-Ranges", "bytes"),
                ("Content-Disposition", 'attachment; filename="' + quote(job.status["name"]) + '"'),
                ("X-Accel-Buffering", "no"),
            ]
            if header is not None:
                headers.append(("Content-Range", f"bytes {start}-{end}/{size}"))
            if env["REQUEST_METHOD"] == "HEAD":
                return respond(206 if header else 200, None, headers)
            try:
                self.budget.reserve(length)
            except Paused as error:
                return respond(503, {"error": str(error)})
            source = job.path.open("rb")
            source.seek(start)
            job.readers += 1

        def blocks():
            remaining = length
            try:
                while remaining > 0 and not job.cancel.is_set() and not self.budget.stopped():
                    block = source.read(min(256 * 1024, remaining))
                    if not block:
                        break
                    remaining -= len(block)
                    yield block
            finally:
                source.close()
                with self.lock:
                    job.readers -= 1

        return respond(206 if header else 200, None, headers, blocks())

    def __call__(self, env, start_response):
        path, method = env["PATH_INFO"], env["REQUEST_METHOD"]
        origin = env.get("HTTP_ORIGIN")
        addr = env.get("REMOTE_ADDR", "unknown")

        def respond(code, data, extra=(), body=()):
            headers = [
                ("Cache-Control", "private, no-store"), ("Referrer-Policy", "no-referrer"),
                ("Vary", "Origin"), ("X-Content-Type-Options", "nosniff"),
                ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"),
            ]
            if origin == ORIGIN:
                headers.extend([
                    ("Access-Control-Allow-Origin", ORIGIN),
                    ("Access-Control-Allow-Methods", "GET, HEAD, POST, OPTIONS"),
                    ("Access-Control-Allow-Headers", "Authorization, Content-Type, Range"),
                    ("Access-Control-Expose-Headers", "Content-Length, Content-Range, Content-Disposition, Retry-After"),
                    ("Access-Control-Max-Age", "600"),
                ])
            if code == 429:
                headers.append(("Retry-After", "60"))
            if data is not None:
                payload = json.dumps(data, ensure_ascii=False).encode()
                headers.extend([("Content-Type", "application/json; charset=utf-8"),
                                ("Content-Length", str(len(payload)))])
                body = [payload] if method != "HEAD" else []
            start_response(f"{code} {HTTPStatus(code).phrase}", headers + list(extra))
            return body

        if path == "/healthz" and method in ("GET", "HEAD"):
            return respond(200, {"ok": True, "capacity": self.max_workers})
        if origin != ORIGIN and (origin is not None or not path.startswith("/file/")):
            return respond(403, {"error": "Origen no admitido."})
        if not self.allowed(addr):
            return respond(429, {"error": BUSY})
        if method == "OPTIONS":
            return respond(204, None)
        if path.startswith("/file/") and method in ("GET", "HEAD"):
            return self.file(path, env, respond)
        if path == "/api/download" and method == "POST":
            try:
                if (env.get("CONTENT_TYPE", "").split(";")[0].strip().lower() != "application/json"
                        or not 0 < int(env.get("CONTENT_LENGTH", 0)) <= 8192):
                    return respond(400, {"error": "Solicitud inválida."})
                args = parse_job(json.loads(env["wsgi.input"].read(int(env["CONTENT_LENGTH"]))))
            except MediaError as error:
                return respond(400, {"error": str(error)})
            except (ValueError, TypeError, RecursionError):
                return respond(400, {"error": "Solicitud inválida."})
            try:
                key = self.submit(args, addr)
            except Paused as error:
                return respond(503, {"error": str(error)})
            except OSError:
                key = None
            if not key:
                with self.lock:
                    message = FULL if len(self.waiting) >= MAX_WAITING else BUSY
                return respond(429, {"error": message})
            return respond(202, {"job": key})
        if (method, path) in {("GET", "/api/status"), ("POST", "/api/cancel")}:
            authorization = env.get("HTTP_AUTHORIZATION", "")
            token = re.fullmatch(r"Bearer ([\w-]{43})", authorization, re.ASCII)
            with self.lock:
                if token:
                    self.reap()
                job = self.jobs.get(token[1]) if token else None
                if not job or job.cancel.is_set() or job.expires < time.monotonic():
                    return respond(404, {"error": EXPIRED})
                if path.endswith("/cancel"):
                    job.cancel.set()
                    if job.status["state"] != "running":
                        job.expires = 0
                        self.reap()
                    return respond(200, {"ok": True})
                status = dict(job.status, active=len(self.active), capacity=self.max_workers)
                if job in self.encoders and status.get("phase") == "awaiting_conversion":
                    status["encoderPosition"] = max(0, list(self.encoders).index(job) + 1 - MAX_ENCODERS)
                if status["state"] == "queued":
                    job.last_seen = time.monotonic()
                    status.update(position=list(self.waiting).index(token[1]) + 1,
                                  waiting=len(self.waiting))
                return respond(200, status)
        return respond(404, {"error": "Ruta no disponible."})


def main():
    from waitress import serve

    service = Service(budget=TrafficBudget(Path(tempfile.gettempdir()) / "qaes-traffic.json"),
                      shared_proxy=not os.environ.get("TRUSTED_PROXY"))
    atexit.register(service.close)
    signal.signal(signal.SIGTERM, sys_exit)
    settings = {}
    if proxy := os.environ.get("TRUSTED_PROXY"):
        import ipaddress
        settings.update(trusted_proxy=str(ipaddress.ip_address(proxy)), trusted_proxy_count=1,
                        trusted_proxy_headers={"x-forwarded-for", "x-forwarded-proto"})
    serve(service, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), threads=10,
          connection_limit=48, channel_timeout=45, max_request_header_size=16384,
          max_request_body_size=8192, outbuf_high_watermark=512 * 1024,
          expose_tracebacks=False, **settings)


def sys_exit(*_):
    raise SystemExit(0)


if __name__ == "__main__":
    main()
