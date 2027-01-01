"""Public, single-post downloads and local conversion for QaesDownloader."""
from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

import yt_dlp


class MediaError(Exception):
    """A message suitable for display in the app."""


class Cancelled(Exception):
    """The download or conversion was cancelled."""


QUALITIES = {"mp4": (240, 360, 480, 720, 1080), "mp3": (128, 192, 256, 320)}
_PUBLIC = "Usa una publicación que se pueda ver sin iniciar sesión."
_INVALID = "Pega la dirección de un video público (HTTP o HTTPS)."
_LOG = logging.Logger("qaesdownloader.media")
_LOG.addHandler(logging.NullHandler())
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def normalize(url: str) -> str:
    """Keep query parameters that identify the post, but never accept credentials."""
    if not isinstance(url, str):
        raise MediaError(_INVALID)
    url = url.strip()
    if not url or len(url) > 4096 or re.search(r"[\s\\\x00-\x1f\x7f]", url):
        raise MediaError(_INVALID)
    if "://" not in url:
        url = "https://" + url
    try:
        parts = urlsplit(url)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.port == 0
            or parts.username is not None
            or parts.password is not None
        ):
            raise ValueError
        return parts._replace(fragment="").geturl()
    except ValueError:
        raise MediaError(_INVALID) from None


def tool(name: str) -> str | None:
    filename = name + (".exe" if os.name == "nt" else "")
    if getattr(sys, "frozen", False):
        executable = Path(sys._MEIPASS) / "tools" / filename
        return str(executable) if executable.is_file() else None
    local = Path(__file__).parent / "build" / "tools" / filename
    return str(local) if local.is_file() else shutil.which(name)


class _SingleVideo(yt_dlp.YoutubeDL):
    def process_ie_result(self, ie_result, download=True, extra_info=None):
        kind = ie_result.get("_type", "video")
        if kind not in {"video", "url", "url_transparent"} or ie_result.get("additional_urls"):
            raise MediaError("Usa el enlace de una sola publicación en lugar de una lista o álbum.")
        if ie_result.get("is_live") or ie_result.get("live_status") in {"is_live", "is_upcoming", "post_live"}:
            raise MediaError("Espera a que se publique la grabación de la transmisión.")
        if ie_result.get("availability") not in {None, "public", "unlisted"}:
            raise MediaError(_PUBLIC)
        return super().process_ie_result(ie_result, download, extra_info)


def _message(error: Exception) -> str:
    msg = str(error).lower()
    if any(word in msg for word in ("login", "log in", "sign in", "cookie", "private", "forbidden", "403")):
        return _PUBLIC
    if "429" in msg or "rate-limit" in msg:
        return "La plataforma limitó las solicitudes. Vuelve a intentarlo en unos minutos."
    if any(word in msg for word in ("timeout", "timed out", "getaddrinfo", "network", "connection")):
        return "No se pudo conectar. Revisa tu conexión e inténtalo de nuevo."
    if "no space" in msg or "disk full" in msg:
        return "No hay espacio suficiente en el disco."
    if "drm" in msg:
        return "La plataforma protege esta publicación con DRM."
    if "unsupported url" in msg or "only images" in msg:
        return "Prueba con el enlace directo a una publicación que contenga video o audio."
    if "requested format" in msg:
        return "La publicación no tiene una pista compatible con el formato elegido."
    return "No se pudo obtener el archivo. Comprueba que el enlace sea público o prueba con otro."


def _resolution(fmt: dict) -> int | None:
    sizes = [fmt.get("width"), fmt.get("height")]
    return min((n for n in sizes if isinstance(n, int) and n > 0), default=None)


def _select_video(formats: list[dict], quality: int | None) -> list[dict]:
    """Use the smallest source at or above the requested short edge, or the best below."""
    videos = [f for f in formats if f.get("vcodec") != "none"]
    sizes = {size for fmt in videos if (size := _resolution(fmt))}
    if not sizes or quality is None:
        return formats
    size = min((s for s in sizes if s >= quality), default=max(sizes))
    matching = [f for f in videos if _resolution(f) == size]
    audio = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") != "none"]
    if not audio and all(f.get("acodec") == "none" for f in matching):
        combined = [f for f in videos if f.get("acodec") != "none"]
        if combined:
            return _select_video(combined, quality)
    return matching + audio


def _extract(
    url: str,
    output: str = "mp4",
    quality: int | None = None,
    folder: Path | None = None,
    progress: Callable[[int], None] = lambda _: None,
    check_cancelled: Callable[[], None] = lambda: None,
) -> dict:
    url = normalize(url)
    last = 0

    def select_format(context):
        check_cancelled()
        if output == "mp3":
            return client.build_format_selector("ba/b")(context)
        candidates = _select_video(context["formats"], quality)
        selector = "bv*+ba/b/bv" if folder is not None else "bv*+ba/b/bv/ba"
        return client.build_format_selector(selector)({**context, "formats": candidates})

    def hook(event):
        nonlocal last
        check_cancelled()
        total = event.get("total_bytes") or event.get("total_bytes_estimate")
        if total and event.get("status") == "downloading":
            fraction = min(1, (event.get("downloaded_bytes") or 0) / total)
            track = event.get("info_dict") or {}
            if output == "mp4" and track.get("vcodec") == "none":
                percent = 70 + 10 * fraction
            else:
                percent = (70 if track.get("acodec") == "none" else 80) * fraction
            if int(percent) > last:
                last = int(percent)
                progress(last)

    runtimes = {}
    for runtime in ("deno", "node"):
        if executable := tool(runtime):
            runtimes[runtime] = {"path": executable}
            break
    options = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "cachedir": False,
        "logger": _LOG,
        "geo_bypass": False,
        "noplaylist": True,
        "enable_file_urls": False,
        "allow_unplayable_formats": False,
        "socket_timeout": 15,
        "retries": 2,
        "fragment_retries": 2,
        "extractor_retries": 1,
        "skip_unavailable_fragments": False,
        "format": select_format,
        "format_sort": ["res", "vcodec:h264", "acodec:aac"],
        "merge_output_format": "mkv",
        "ffmpeg_location": tool("ffmpeg"),
        "js_runtimes": runtimes,
        "progress_hooks": [hook],
    }
    if folder is not None:
        options.update(paths={"home": str(folder.resolve())}, outtmpl="source.%(ext)s")

    try:
        check_cancelled()
        with _SingleVideo(options) as client:
            result = client.extract_info(url, download=folder is not None)
        check_cancelled()
        if not result:
            raise MediaError("No se pudo obtener la publicación.")
        return result
    except (MediaError, Cancelled):
        raise
    except Exception as error:
        check_cancelled()
        raise MediaError(_message(error)) from None


def inspect_video(url: str) -> dict:
    data = _extract(url)
    site = urlsplit(data.get("webpage_url") or url).hostname or "Video"
    formats = data.get("formats") or [data]
    thumbnail = data.get("thumbnail") or ""
    duration = data.get("duration")
    return {
        "title": str(data.get("title") or site)[:240],
        "platform": site.removeprefix("www."),
        "author": str(data.get("uploader") or data.get("channel") or "")[:120],
        "thumbnail": thumbnail if thumbnail.startswith("https://") else "",
        "duration": duration if isinstance(duration, (float, int)) and math.isfinite(duration) else None,
        "maxResolution": max((_resolution(f) or 0 for f in formats if f.get("vcodec") != "none"), default=0),
        "audio": any(f.get("acodec") != "none" for f in formats),
        "video": any(f.get("vcodec") != "none" for f in formats),
    }


def _probe(source: Path) -> tuple[dict, dict]:
    command = [
        tool("ffprobe"), "-v", "error", "-protocol_whitelist", "file,pipe", "-show_entries",
        "stream=codec_type,codec_name,width,height,pix_fmt:stream_disposition=attached_pic",
        "-of", "json", str(source),
    ]
    try:
        report = subprocess.check_output(
            command, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW, timeout=25
        )
        streams = json.loads(report)["streams"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        raise MediaError("No se pudo leer el archivo de la publicación.") from None
    video = next((s for s in streams if s["codec_type"] == "video" and not s["disposition"]["attached_pic"]), {})
    audio = next((s for s in streams if s["codec_type"] == "audio"), {})
    return video, audio


def _convert(source: Path, output: str, quality: int | None, check_cancelled: Callable[[], None]) -> Path:
    video, audio = _probe(source)
    target = source.with_name("result." + output)
    command = [
        tool("ffmpeg"), "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe", "-i", str(source),
        "-map_metadata", "-1", "-map_chapters", "-1",
    ]
    if output == "mp3":
        if not audio:
            raise MediaError("La publicación no tiene una pista de audio para MP3.")
        command += ["-map", "0:a:0", "-vn", "-c:a", "libmp3lame", "-b:a", f"{quality}k", "-ac", "2", "-ar", "44100"]
    else:
        if not video:
            raise MediaError("Esta publicación solo tiene audio. Selecciona MP3.")
        command += ["-map", "0:V:0", "-map", "0:a:0?"]
        resize = quality is not None and (_resolution(video) or 0) > quality
        if not resize and video["codec_name"] == "h264" and video.get("pix_fmt") == "yuv420p":
            command += ["-c:v", "copy"]
        else:
            # FFmpeg applies rotation metadata before scaling, including portrait recordings.
            edge = quality if resize else "trunc(min(iw,ih)/2)*2"
            scale = f"scale='if(gt(iw,ih),-2,{edge})':'if(gt(iw,ih),{edge},-2)'"
            command += ["-vf", scale, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
        command += ["-c:a", "copy"] if audio.get("codec_name") == "aac" else ["-c:a", "aac", "-b:a", "192k"]
        command += ["-movflags", "+faststart"]
    check_cancelled()
    with subprocess.Popen(
        [*command, str(target)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW,
    ) as process:
        try:
            while process.poll() is None:
                check_cancelled()
                try:
                    process.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    check_cancelled()
    if process.returncode or not target.is_file() or not target.stat().st_size:
        raise MediaError(f"No se pudo crear el {output.upper()}. Comprueba el espacio libre en la carpeta.")
    return target


def download_media(
    url: str,
    output: str,
    quality: int | None,
    folder: Path,
    progress: Callable[[int], None],
    check_cancelled: Callable[[], None],
    on_info: Callable[[dict], None] | None = None,
) -> Path:
    """Return one complete MP4 or MP3 from an empty, per-job temporary directory."""
    if output not in QUALITIES or (quality not in QUALITIES[output] and not (output == "mp4" and quality is None)):
        raise MediaError("Elige un formato y una calidad válidos.")
    if not tool("ffmpeg") or not tool("ffprobe"):
        raise MediaError("Faltan los conversores de QaesDownloader. Vuelve a instalar la app.")
    data = _extract(url, output, quality, folder, progress, check_cancelled)
    if on_info is not None:
        on_info(data)
    files = [f for f in folder.glob("source.*") if f.is_file() and not f.is_symlink() and f.stat().st_size]
    if len(files) != 1:
        raise MediaError("No se recibió una descarga completa.")
    progress(85)
    return _convert(files[0], output, quality, check_cancelled)
