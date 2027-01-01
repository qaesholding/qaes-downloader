"""Allow only individual public posts and their platform's media infrastructure."""
from __future__ import annotations

from contextlib import contextmanager
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit

from media import QUALITIES, Cancelled, MediaError, normalize
from phone import _public, _worker

INVALID = "Usa el enlace de una publicación pública compatible, no un perfil o una lista."
NETWORKS = {
    "youtube": ("youtube.com", "youtube-nocookie.com", "youtu.be", "googlevideo.com",
                "ytimg.com", "youtubei.googleapis.com", "jnn-pa.googleapis.com"),
    "instagram": ("instagram.com", "cdninstagram.com", "fbcdn.net", "facebook.com"),
    "facebook": ("facebook.com", "fb.watch", "fbcdn.net", "fbsbx.com"),
    "x": ("x.com", "twitter.com", "twimg.com"),
    "tiktok": ("tiktok.com", "tiktokv.com", "tiktokv.us", "tiktokcdn.com", "tiktokcdn-us.com",
               "tiktokcdn-eu.com", "tiktokcdn-us.net", "tiktokcdn-eu.net", "muscdn.com",
               "byteoversea.com", "ibytedtos.com", "ibyteimg.com", "tiktok-us.org"),
    "reddit": ("reddit.com", "redd.it", "redditmedia.com"),
    "vimeo": ("vimeo.com", "vimeocdn.com"),
}
# Rebuild the canonical URL instead of submitting arbitrary query/redirect parameters.
POSTS = [
    ("instagram", ("instagram.com",), r"/(?:p|reels?|tv)/[\w-]{5,45}"),
    ("tiktok", ("tiktok.com",), r"/(?:@[\w.-]{1,40}/video/\d{10,22}|t/[\w-]{6,30})"),
    ("tiktok", ("vt.tiktok.com", "vm.tiktok.com"), r"/[\w-]{5,30}"),
    ("facebook", ("facebook.com", "m.facebook.com"), r"/(?:reel/\d{4,25}|share/[rv]/[\w-]{5,60}|[\w.]+/videos/\d{4,25})"),
    ("facebook", ("fb.watch",), r"/[\w-]{5,40}"),
    ("x", ("x.com", "twitter.com", "mobile.twitter.com"), r"/(?:i/web|[\w]{1,24})/status/\d{5,24}"),
    ("reddit", ("reddit.com", "old.reddit.com"), r"/r/[\w]{1,32}/comments/[\w]{4,16}(?:/[\w-]{1,200})?"),
    ("reddit", ("v.redd.it", "redd.it"), r"/[a-zA-Z0-9]{4,22}"),
    ("vimeo", ("vimeo.com",), r"/\d{4,16}"),
]


def post_url(raw):
    parts = urlsplit(normalize(raw))
    if not parts.netloc.isascii() or parts.port is not None:
        raise MediaError(INVALID)
    host = parts.netloc.lower().removeprefix("www.")
    path = parts.path.removesuffix("/")
    if host in {"youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}:
        if host == "youtu.be":
            video = path.removeprefix("/")
        elif path == "/watch":
            video = parse_qs(parts.query).get("v", [""])[0]
        elif re.fullmatch(r"/(shorts|live|embed)/[\w-]{11}", path, re.ASCII):
            video = path.rsplit("/", 1)[1]
        else:
            raise MediaError(INVALID)
        if re.fullmatch(r"[\w-]{11}", video, re.ASCII):
            return "youtube", "https://www.youtube.com/watch?v=" + video
    if host in {"facebook.com", "m.facebook.com"} and path in {"/watch", "/video.php"}:
        video = parse_qs(parts.query).get("v", [""])[0]
        if re.fullmatch(r"[0-9]{4,25}", video):
            return "facebook", "https://www.facebook.com/watch/?v=" + video
    for network, hosts, pattern in POSTS:
        if host in hosts and re.fullmatch(pattern, path, re.ASCII):
            if host in {"tiktok.com", "instagram.com", "facebook.com", "reddit.com"}:
                host = "www." + host
            if network == "instagram" or host in {"vm.tiktok.com", "vt.tiktok.com", "fb.watch"}:
                path += "/"
            return network, "https://" + host + path
    raise MediaError(INVALID)


def parse_job(data):
    if not isinstance(data, dict) or set(data) != {"url", "format", "quality"}:
        raise MediaError(INVALID)
    ext, quality = data["format"], data["quality"]
    if ext not in ("mp4", "mp3") or type(quality) is not int or quality not in QUALITIES[ext]:
        raise MediaError("Elige un formato y una calidad válidos.")
    network, url = post_url(data["url"])
    return network, url, ext, quality


def check_network(network, event, args):
    if event == "urllib.Request":
        url = urlsplit(args[0])
        if url.scheme != "https" or url.port not in (443, None) or url.username is not None:
            raise PermissionError(INVALID)
        check_network(network, "socket.getaddrinfo", (url.hostname,))
    elif event in {"socket.getaddrinfo", "socket.gethostbyname"}:
        host = args[0]
        if isinstance(host, bytes):
            host = host.decode("ascii", "strict")
        if not isinstance(host, str) or not any(host.lower() == domain or host.lower().endswith("." + domain)
                                                 for domain in NETWORKS[network]):
            raise PermissionError(INVALID)
    elif event == "socket.connect":
        if not isinstance(args[1], tuple) or args[1][1] != 443 or not _public(args[1][0]):
            raise PermissionError(INVALID)
    elif event == "subprocess.Popen":
        command = args[1]
        if isinstance(command, (list, tuple)):
            if any(str(arg).startswith(("--allow-", "-A", "--unsafely-ignore-certificate-errors"))
                   for arg in command):
                raise PermissionError(INVALID)


def worker(job, directory, cancel, connection):
    # An isolated process per request. phone._worker additionally checks each
    # actual destination IP at connect time, and blocks URL-based subprocesses.
    network, *media_job = job
    if sys.platform == "linux":
        import resource

        os.setsid()
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_CPU, (360, 1805))
        try:
            os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
        except OSError:
            pass
        os.environ.clear()
        os.environ.update(PATH="/usr/local/bin:/usr/bin:/bin", HOME=directory,
                          TMPDIR=directory, DENO_DIR=directory + "/deno", DENO_NO_UPDATE_CHECK="1",
                          OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", LANG="C.UTF-8")
    os.chdir(directory)
    sys.addaudithook(lambda event, args: check_network(network, event, args))

    @contextmanager
    def conversion_slot():
        # The parent releases the slot on exit, even on a forced cancellation.
        connection.send("encode")
        while not connection.poll(.2):
            if cancel.is_set():
                raise Cancelled()
        if connection.recv() != "encode" or cancel.is_set():
            raise Cancelled()
        if sys.platform == "linux":
            # Re-encoding a long HD clip can take more than six CPU minutes.
            resource.setrlimit(resource.RLIMIT_CPU, (1800, 1805))
        yield

    _worker(media_job, directory, cancel, connection, conversion_slot=conversion_slot())
