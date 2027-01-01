"""Opt-in, single-user phone access on a trusted private Wi-Fi network."""
from __future__ import annotations

import ipaddress
import json
import multiprocessing
import os
from pathlib import Path
import re
import secrets
import socket
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlsplit

import segno

from media import QUALITIES, Cancelled, MediaError, download_media, normalize

WEB = Path(__file__).parent / "web"
ASSETS = {
    "/": ("phone.html", "text/html; charset=utf-8"),
    "/brand.svg": ("brand.svg", "image/svg+xml"),
    "/social.svg": ("social.svg", "image/svg+xml"),
    "/qaes.png": ("qaes.png", "image/png"),
    "/jakarta.woff2": ("jakarta.woff2", "font/woff2"),
}
PRIVATE = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
IDLE_TIMEOUT = 30 * 60
INVALID = "Usa el enlace público de una publicación."
FAILED = "No se pudo preparar el archivo. Revisa el enlace y el espacio disponible en la computadora."


def _lan_ip():
    # The OS chooses the interface without sending a packet or requiring DNS.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        try:
            route.connect(("192.0.2.1", 443))
            address = route.getsockname()[0]
            if any(ipaddress.ip_address(address) in net for net in PRIVATE):
                return address
        except OSError:
            pass
    raise MediaError("Conecta la computadora a una red Wi-Fi privada e inténtalo de nuevo.")


def _public(address):
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return (ip.is_global and not ip.is_multicast and not ip.is_reserved
            and not getattr(ip, "ipv4_mapped", None) and not getattr(ip, "sixtofour", None))


def _parse(data):
    if not isinstance(data, dict):
        raise MediaError(INVALID)
    output, quality = data.get("format"), data.get("quality")
    if output not in ("mp4", "mp3") or type(quality) is not int or quality not in QUALITIES[output]:
        raise MediaError("Elige un formato y una calidad válidos.")
    url = normalize(data.get("url"))
    parts = urlsplit(url)
    host = parts.hostname.rstrip(".").lower()
    if (parts.port not in (None, 80, 443) or "." not in host
            or host.endswith((".local", ".localhost", ".internal", ".lan", ".home", ".arpa"))
            or "%" in host or re.fullmatch(r"[\d.]+", host) and not _public(host)):
        raise MediaError(INVALID)
    return url, output, quality


def _guard(event, args):
    """Check the actual socket destination, including redirects and media fragments.

    Installed only in the single-use, spawned download process. Never changes
    network behaviour for the desktop UI or the local web server.
    """
    if event == "socket.connect":
        target = args[1]
        if not isinstance(target, tuple) or target[1] not in (80, 443) or not _public(target[0]):
            raise PermissionError(INVALID)
    elif event == "subprocess.Popen":
        command = args[1] if isinstance(args[1], str) else " ".join(map(str, args[1]))
        # On Windows the audit event can omit the separate executable field.
        executable = args[0] or (command.split('"')[1] if command.startswith('"') else command.split()[0])
        program = Path(os.fsdecode(executable)).stem.lower()
        # External downloaders do not use Python sockets. Only allow local
        # conversions, probing and the bundled JavaScript runtime.
        if program not in ("ffmpeg", "ffprobe", "deno", "node") or "://" in command:
            raise PermissionError(INVALID)


def _worker(job, directory, cancel, connection, *, conversion_slot=None):
    """Run extraction off the UI thread and outside the server process."""
    def check():
        if cancel.is_set():
            raise Cancelled()

    def title(info):
        nonlocal name
        text = re.sub(r'[^\w .()\-]', " ", str(info.get("title") or ""))
        name = " ".join(text.split())[:60].strip(". ") or "QaesDownloader"

    name = "QaesDownloader"
    try:
        os.environ["no_proxy"] = "*"
        for key in list(os.environ):
            if key.lower() in {"http_proxy", "https_proxy", "all_proxy"}:
                del os.environ[key]
        sys.addaudithook(_guard)
        url, output, quality = job
        parts = urlsplit(url)
        addresses = socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
        if not addresses or not all(_public(entry[4][0]) for entry in addresses):
            raise MediaError(INVALID)
        path = download_media(url, output, quality, Path(directory), connection.send, check,
                              on_info=title, conversion_slot=conversion_slot)
        check()
        connection.send(("ready", path.name, name + "." + output))
    except Cancelled:
        pass
    except MediaError as error:
        connection.send(("error", str(error)))
    except Exception:
        connection.send(("error", FAILED))
    finally:
        connection.close()


def _range(header, size):
    if header is None:
        return 0, size - 1
    match = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", header)
    if match:
        left, right = match.groups()
        if left:
            first = int(left)
            last = min(int(right), size - 1) if right else size - 1
        elif right:
            first, last = max(0, size - int(right)), size - 1
        else:
            raise ValueError()
        if 0 <= first <= last < size:
            return first, last
    raise ValueError()


class _Session(ThreadingHTTPServer):
    allow_reuse_address = False

    def __init__(self, address):
        self.lock = threading.RLock()
        self.secret = secrets.token_urlsafe(32)
        self.last_use = time.monotonic()
        self.closed = False
        self.transfer_count = 0
        self.task = self.cancel = self.directory = self.path = None
        self._reset()
        super().__init__((address, 0), _Handler)
        self.authority = "%s:%d" % self.server_address

    def _reset(self, error=""):
        self.status = dict(state="error" if error else "idle", progress=0, error=error, file="", name="")
        self.path = None
        if self.directory is not None and not self.transfer_count:
            self.directory.cleanup()
            self.directory = None

    def verify_request(self, request, client_address):
        ip = ipaddress.ip_address(client_address[0])
        return not self.closed and (ip.is_loopback or any(ip in net for net in PRIVATE))

    def handle_error(self, request, client_address):
        # Never log peer addresses, credentials or media URLs.
        pass

    def service_actions(self):
        with self.lock:
            idle = self.task is None and not self.transfer_count
            if not self.closed and idle and time.monotonic() - self.last_use > IDLE_TIMEOUT:
                self.closed = True
                threading.Thread(target=self.close_session, daemon=True).start()

    def close_session(self):
        with self.lock:
            self.closed = True
            task = self.task
            if task:
                self.cancel.set()
            else:
                self._reset()
        self.shutdown()
        self.server_close()
        if task:
            task.join(6)

    def submit(self, job):
        with self.lock:
            if self.closed or self.task or self.transfer_count:
                return False
            self._reset()
            self.status.update(state="running")
            ctx = multiprocessing.get_context("spawn")
            self.cancel = ctx.Event()
            self.task = threading.Thread(target=self._monitor, args=(ctx, job), daemon=True)
            self.task.start()
            return True

    def _monitor(self, ctx, job):
        result = ("error", FAILED)
        try:
            self.directory = tempfile.TemporaryDirectory(prefix="qaes-phone-", ignore_cleanup_errors=True)
            reader, writer = ctx.Pipe(duplex=False)
            with reader, writer:
                child = ctx.Process(target=_worker, args=(job, self.directory.name, self.cancel, writer), daemon=True)
                child.start()
                writer.close()
                try:
                    while True:
                        if self.cancel.is_set():
                            break
                        if not reader.poll(0.25):
                            if not child.is_alive():
                                break
                            continue
                        value = reader.recv()
                        if isinstance(value, int):
                            with self.lock:
                                self.status["progress"] = value
                        else:
                            result = value
                            break
                finally:
                    child.join(3)
                    if child.is_alive():
                        child.terminate()
                        child.join(1)
                    child.close()
        except (EOFError, OSError, RuntimeError, ValueError):
            result = ("error", FAILED)
        finally:
            with self.lock:
                self.task = None
                self.last_use = time.monotonic()
                if self.closed or self.cancel.is_set():
                    self._reset()
                elif result[0] == "ready" and result[1] == "result." + job[1]:
                    self.path = Path(self.directory.name) / result[1]
                    for source in self.path.parent.glob("source.*"):
                        try:
                            source.unlink()
                        except OSError:
                            pass
                    link = "/file/" + secrets.token_urlsafe(32) + "." + job[1]
                    self.status.update(state="ready", progress=100, file=link, name=result[2])
                else:
                    self._reset(result[1] if result[0] == "error" else FAILED)


class _Handler(BaseHTTPRequestHandler):
    server_version = "QaesDownloader"
    sys_version = ""
    timeout = 20

    def log_message(self, *args):
        pass

    def _reply(self, status, body=b"", mime="text/plain", **headers):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                         "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def _json(self, code, value):
        self._reply(code, json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _allowed(self):
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        if (self.server.closed or hosts != [self.server.authority]
                or origins and origins != ["http://" + self.server.authority]):
            self._reply(403)
            return False
        return True

    def _authorized(self):
        auth = self.headers.get_all("Authorization", [])
        if (len(auth) != 1 or not secrets.compare_digest(auth[0].encode(), b"Bearer " + self.server.secret.encode())):
            self._reply(401)
            return False
        return True

    def do_GET(self):
        if not self._allowed():
            return
        if self.path in ASSETS:
            filename, mime = ASSETS[self.path]
            return self._reply(200, (WEB / filename).read_bytes(), mime)
        if self.path == "/api/status":
            if self._authorized():
                with self.server.lock:
                    status = dict(self.server.status)
                self._json(200, status)
            return
        if self.path.startswith("/file/"):
            return self._file()
        self._reply(404)

    do_HEAD = do_GET

    def do_POST(self):
        if not self._allowed() or not self._authorized():
            return
        if self.path not in ("/api/download", "/api/cancel"):
            return self._reply(404)
        server = self.server
        if self.path == "/api/cancel":
            with server.lock:
                if server.task:
                    server.cancel.set()
                elif not server.transfer_count:
                    server._reset()
            return self._json(200, {"ok": True})
        lengths = self.headers.get_all("Content-Length", [])
        if (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,5}", lengths[0]) or int(lengths[0]) > 16384
                or self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json"):
            return self._reply(400)
        try:
            job = _parse(json.loads(self.rfile.read(int(lengths[0]))))
        except (ValueError, RecursionError, MediaError):
            return self._json(400, {"error": "Revisa el enlace, el formato y la calidad."})
        if not server.submit(job):
            return self._json(409, {"error": "Ya hay una descarga en curso."})
        self._json(200, {"ok": True})

    def _file(self):
        server = self.server
        with server.lock:
            if not server.path or not secrets.compare_digest(self.path.encode(), server.status["file"].encode()):
                return self._reply(404)
            path, name = server.path, server.status["name"]
            server.transfer_count += 1
        try:
            with path.open("rb") as source:
                size = os.fstat(source.fileno()).st_size
                header = self.headers.get("Range")
                try:
                    start, end = _range(header, size)
                except ValueError:
                    return self._reply(416, **{"Content-Range": f"bytes */{size}"})
                self.send_response(206 if header else 200)
                self.send_header("Content-Type", "video/mp4" if path.suffix == ".mp4" else "audio/mpeg")
                self.send_header("Content-Length", str(end - start + 1))
                self.send_header("Accept-Ranges", "bytes")
                if header:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Disposition", f"attachment; filename=\"QaesDownloader{path.suffix}\"; "
                                 f"filename*=UTF-8''{quote(name)}")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                if self.command == "HEAD":
                    return
                source.seek(start)
                remaining = end - start + 1
                while remaining and not server.closed:
                    chunk = source.read(min(remaining, 256 * 1024))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        finally:
            with server.lock:
                server.transfer_count -= 1
                server.last_use = time.monotonic()
                if server.closed:
                    server._reset()


class PhoneServer:
    def __init__(self):
        self._lock = threading.Lock()
        self._server = None

    def start(self):
        with self._lock:
            if not self._server or self._server.closed:
                try:
                    server = _Session(_lan_ip())
                except OSError:
                    raise MediaError("No se pudo activar la conexión con el celular.") from None
                threading.Thread(target=server.serve_forever, args=(0.25,), daemon=True).start()
                self._server = server
            server = self._server
            server.last_use = time.monotonic()
            url = "http://" + server.authority + "/#" + server.secret
            return {"url": url, "qr": segno.make(url, micro=False).png_data_uri(scale=5)}

    def stop(self):
        with self._lock:
            server, self._server = self._server, None
        if server and not server.closed:
            server.close_session()
