"""One bounded download worker, expiring jobs, streaming HTTP delivery."""
from __future__ import annotations

import atexit
from collections import deque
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
import tempfile
import threading
import time
from urllib.parse import quote

from cloud.policy import parse_job, worker
from media import MediaError
from phone import _range

ORIGIN = "https://qaes-downloader.vercel.app"
BUSY = "El servidor está ocupado. Vuelve a intentarlo en unos minutos."
EXPIRED = "La descarga venció o se canceló. Vuelve a pegar el enlace."
FAILED = "No pudimos descargar esta publicación. Revisa si es pública o prueba desde la app de escritorio."
MAX_SECONDS = 12 * 60
LIFETIME = 10 * 60
MIN_FREE = 128 * 1024 * 1024
CTX = multiprocessing.get_context("spawn")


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
        self.cancel = CTX.Event()
        self.directory = tempfile.TemporaryDirectory(prefix="qaes-", ignore_cleanup_errors=True)
        self.expires = float("inf")
        self.readers = 0
        self.status = dict(state="running", progress=0, error="", file="", name="")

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
    def __init__(self, target=worker, budget=None):
        self.budget = budget or TrafficBudget()
        self.target = target
        self.jobs = {}
        self.lock = threading.RLock()
        self.submitted = deque()
        self.requests = deque()
        self.stopping = threading.Event()
        self.task = None
        threading.Thread(target=self.reaper, daemon=True).start()

    def reap(self):
        with self.lock:
            now = time.monotonic()
            for key, job in list(self.jobs.items()):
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
        if self.task:
            self.task.join(6)
        with self.lock:
            for job in self.jobs.values():
                job.directory.cleanup()
            self.jobs.clear()

    def allowed(self, addr, submit=False):
        now = time.monotonic()
        recent = self.submitted if submit else self.requests
        # Addresses do not leave the process or enter persistent logs.
        key = hash(addr)
        period, individual, total = (600, 8, 32) if submit else (60, 210, 1200)
        with self.lock:
            while recent and recent[0][0] < now - period:
                recent.popleft()
            if len(recent) >= total or sum(ip == key for _, ip in recent) >= individual:
                return False
            recent.append((now, key))
            return True

    def submit(self, args, addr):
        self.reap()
        with self.lock:
            self.budget.reserve()
            if self.stopping.is_set() or len(self.jobs) >= 10 or self.task and self.task.is_alive():
                return None
            if not self.allowed(addr, submit=True) or shutil.disk_usage(tempfile.gettempdir()).free < MIN_FREE:
                return None
            job = Job(args[2])
            key = secrets.token_urlsafe(32)
            self.jobs[key] = job
            self.task = threading.Thread(target=self.monitor, args=(job, args), daemon=True)
            self.task.start()
            return key

    def monitor(self, job, args):
        result = ("error", FAILED)
        try:
            reader, writer = CTX.Pipe(duplex=False)
            with reader, writer:
                child = CTX.Process(target=self.target, args=(args, job.directory.name, job.cancel, writer), daemon=True)
                child.start()
                writer.close()
                deadline = time.monotonic() + MAX_SECONDS
                try:
                    while not job.cancel.is_set():
                        if self.budget.stopped():
                            result = ("error", "El servicio móvil está en pausa. Usa la app de escritorio.")
                            break
                        if time.monotonic() > deadline or shutil.disk_usage(job.directory.name).free < MIN_FREE:
                            break
                        if reader.poll(0.25):
                            data = reader.recv()
                            if isinstance(data, int):
                                job.status["progress"] = data
                            else:
                                result = data
                                break
                        elif not child.is_alive():
                            break
                finally:
                    terminate(child)
        except (EOFError, OSError, RuntimeError, ValueError):
            result = ("error", FAILED)
        finally:
            with self.lock:
                job.finish(result)

    def file(self, path, env, respond):
        with self.lock:
            job = next((j for j in self.jobs.values() if j.status["file"] == path), None)
            if not job or job.cancel.is_set() or job.expires < time.monotonic():
                return respond(404, {"error": EXPIRED})
            if job.readers >= 2 or sum(j.readers for j in self.jobs.values()) >= 4:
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
                    ("Access-Control-Expose-Headers", "Content-Length, Content-Range, Content-Disposition"),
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
            return respond(200, {"ok": True})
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
                return respond(429, {"error": BUSY})
            return respond(202, {"job": key})
        if (method, path) in {("GET", "/api/status"), ("POST", "/api/cancel")}:
            authorization = env.get("HTTP_AUTHORIZATION", "")
            token = re.fullmatch(r"Bearer ([\w-]{43})", authorization, re.ASCII)
            with self.lock:
                job = self.jobs.get(token[1]) if token else None
                if not job or job.cancel.is_set() or job.expires < time.monotonic():
                    return respond(404, {"error": EXPIRED})
                if path.endswith("/cancel"):
                    job.cancel.set()
                    if job.status["state"] != "running":
                        job.expires = 0
                        self.reap()
                    return respond(200, {"ok": True})
                return respond(200, dict(job.status))
        return respond(404, {"error": "Ruta no disponible."})


def main():
    from waitress import serve

    service = Service(budget=TrafficBudget(Path(tempfile.gettempdir()) / "qaes-traffic.json"))
    atexit.register(service.close)
    signal.signal(signal.SIGTERM, sys_exit)
    settings = {}
    if proxy := os.environ.get("TRUSTED_PROXY"):
        import ipaddress
        settings.update(trusted_proxy=str(ipaddress.ip_address(proxy)), trusted_proxy_count=1,
                        trusted_proxy_headers={"x-forwarded-for", "x-forwarded-proto"})
    serve(service, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), threads=6,
          connection_limit=32, channel_timeout=45, max_request_header_size=16384,
          max_request_body_size=8192, outbuf_high_watermark=512 * 1024,
          expose_tracebacks=False, **settings)


def sys_exit(*_):
    raise SystemExit(0)


if __name__ == "__main__":
    main()
