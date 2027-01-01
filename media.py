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
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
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
    if not sizes:
        return formats
    size = max(sizes) if quality is None else min((s for s in sizes if s >= quality), default=max(sizes))
    matching = [f for f in videos if _resolution(f) == size]
    audio = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") != "none"]
    if not audio:
        # Do not accidentally pick a silent AVC track over a combined source.
        combined = [f for f in videos if f.get("acodec") != "none"]
        if combined:
            matching = [f for f in matching if f.get("acodec") != "none"]
            if not matching:
                return _select_video(combined, quality)

    # Within the chosen resolution keep yt-dlp's bitrate/fps order but favor
    # codecs the phone can play without expensive video or audio transcoding.
    avc = [f for f in matching if str(f.get("vcodec")).lower().startswith(("avc1", "avc3", "h264"))]
    aac = [f for f in audio if str(f.get("acodec")).lower().startswith(("mp4a.40", "aac"))]
    return (avc or matching) + (aac or audio)


def _extract(
    url: str,
    output: str = "mp4",
    quality: int | None = None,
    folder: Path | None = None,
    progress: Callable[[int], None] = lambda _: None,
    check_cancelled: Callable[[], None] = lambda: None,
    merging: Callable[[], None] | None = None,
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

    def postprocess(event):
        check_cancelled()
        if merging and event.get("status") == "started" and event.get("postprocessor") == "Merger":
            merging()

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
        "merge_output_format": "mp4/mkv",
        "postprocessor_hooks": [postprocess],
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


def _probe(source: Path) -> tuple[dict, dict, dict]:
    command = [
        tool("ffprobe"), "-v", "error", "-protocol_whitelist", "file,pipe", "-show_entries",
        "stream=codec_type,codec_name,width,height,pix_fmt,codec_tag_string,duration,channels:"
        "stream_disposition=attached_pic:stream_tags:format=format_name,duration:format_tags:chapter=id",
        "-of", "json", str(source),
    ]
    try:
        report = subprocess.check_output(
            command, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW, timeout=25
        )
        details = json.loads(report)
        streams = details["streams"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        raise MediaError("No se pudo leer el archivo de la publicación.") from None
    video = next((s for s in streams if s["codec_type"] == "video" and not s["disposition"]["attached_pic"]), {})
    audio = next((s for s in streams if s["codec_type"] == "audio"), {})
    info = details.get("format") or {}
    info["tracks"] = len(streams)
    info["chapters"] = bool(details.get("chapters"))
    return video, audio, info


def _duration_us(*candidates) -> int:
    for value in candidates:
        try:
            seconds = float(value)
            if seconds > 0 and math.isfinite(seconds):
                return int(seconds * 1_000_000)
        except (TypeError, ValueError, OverflowError):
            continue
    return 0


def _plain_mp4(source: Path, video: dict, audio: dict, info: dict) -> bool:
    # Keep the original metadata-stripping behavior for tagged files. Extra
    # streams, subtitles, attachments and chapters must be dropped by remuxing.
    structural = {"major_brand", "minor_version", "compatible_brands", "encoder",
                  "vendor_id", "language", "handler_name"}
    return (
        source.suffix.lower() == ".mp4" and "mp4" in info.get("format_name", "").split(",")
        and info["tracks"] == 1 + bool(audio) and not info.get("chapters")
        and video.get("codec_tag_string") in ("avc1", "avc3")
        and (not audio or audio.get("codec_tag_string") == "mp4a")
        and all(set(track.get("tags", {})) <= structural for track in (video, audio, info))
    )


def _run_ffmpeg(command, duration_us, report, check_cancelled):
    """Drain the progress pipe independently so cancellation never waits for a new frame."""
    position = 0

    def read_clock(stream):
        nonlocal position
        for line in stream:
            if line.startswith(b"out_time_us="):
                try:
                    position = max(position, int(line.split(b"=", 1)[1]))
                except ValueError:  # Missing timestamps are reported as N/A.
                    continue

    with subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=_NO_WINDOW,
    ) as process:
        reader = threading.Thread(target=read_clock, args=(process.stdout,), daemon=True)
        reader.start()
        last = 0
        try:
            while True:
                check_cancelled()
                try:
                    process.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    pass
                if process.returncode is not None:
                    reader.join()
                current = position
                if current > last:
                    last = current
                    # A moving clock is useful even for long videos where the
                    # displayed whole percentage has not yet changed.
                    report(min(99, 100 * current // duration_us) if duration_us else None)
                if process.returncode is not None:
                    break
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            reader.join()
        check_cancelled()
        return process.returncode


def _convert(source: Path, output: str, quality: int | None, check_cancelled: Callable[[], None],
             notify, conversion_slot, duration_hint=None) -> Path:
    check_cancelled()
    video, audio, info = _probe(source)
    check_cancelled()
    duration = _duration_us(info.get("duration"), video.get("duration"), audio.get("duration"), duration_hint)
    cloud = conversion_slot is not None
    transcode_video = False
    phase = "converting"
    target = source.with_name("result." + output)
    command = [
        tool("ffmpeg"), "-nostdin", "-v", "error", "-nostats", "-progress", "pipe:1",
        "-protocol_whitelist", "file,pipe",
    ]
    if cloud:
        # Bound decoder and scaling workers as well as the encoder.
        command += ["-threads", "1", "-filter_threads", "1"]
    command += ["-i", str(source), "-map_metadata", "-1", "-map_chapters", "-1"]
    if output == "mp3":
        if not audio:
            raise MediaError("La publicación no tiene una pista de audio para MP3.")
        command += ["-map", "0:a:0", "-vn", "-c:a", "libmp3lame", "-b:a", f"{quality}k", "-ac", "2", "-ar", "44100"]
    else:
        if not video:
            raise MediaError("Esta publicación solo tiene audio. Selecciona MP3.")
        command += ["-map", "0:V:0", "-map", "0:a:0?"]
        resize = quality is not None and (_resolution(video) or 0) > quality
        transcode_video = (resize or video.get("codec_name") != "h264"
                           or video.get("pix_fmt") not in ("yuv420p", "yuvj420p"))
        copy_audio = not audio or (audio.get("codec_name") == "aac" and audio.get("channels", 2) <= 2)
        if not transcode_video:
            if copy_audio:
                if _plain_mp4(source, video, audio, info):
                    check_cancelled()
                    source.replace(target)
                    notify("finalizing", 100)
                    return target
                phase = "merging"
            command += ["-c:v", "copy"]
        else:
            # FFmpeg applies display rotation before filtering. Preserve both
            # dimensions when the source already fits, including e.g. 1920x1076.
            if resize:
                scale = f"scale='if(gt(iw,ih),-2,{quality})':'if(gt(iw,ih),{quality},-2)'"
                command += ["-vf", scale]
            elif video.get("width", 0) % 2 or video.get("height", 0) % 2:
                command += ["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"]
            command += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
            if cloud:
                command += ["-preset", "ultrafast", "-crf", "22", "-threads:v", "1"]
            else:
                command += ["-preset", "veryfast", "-crf", "20"]
        command += ["-c:a", "copy"] if copy_audio else ["-c:a", "aac", "-b:a", "192k", "-ac", "2"]
        command += ["-movflags", "+faststart"]
    if cloud:
        command += ["-threads:a", "1"]
    if cloud and transcode_video:
        notify("awaiting_conversion", 0)
    check_cancelled()
    with (conversion_slot if cloud and transcode_video else nullcontext()):
        check_cancelled()
        notify(phase, 0 if duration else None)
        code = _run_ffmpeg([*command, str(target)], duration, lambda pct: notify(phase, pct), check_cancelled)
    if code or not target.is_file() or not target.stat().st_size:
        raise MediaError(f"No se pudo crear el {output.upper()}. Comprueba el espacio libre en la carpeta.")
    notify("finalizing", 100)
    return target


def download_media(
    url: str,
    output: str,
    quality: int | None,
    folder: Path,
    progress: Callable[[int | dict], None],
    check_cancelled: Callable[[], None],
    on_info: Callable[[dict], None] | None = None,
    conversion_slot: AbstractContextManager | None = None,
) -> Path:
    """Return one complete MP4 or MP3 from an empty, per-job temporary directory."""
    if output not in QUALITIES or (quality not in QUALITIES[output] and not (output == "mp4" and quality is None)):
        raise MediaError("Elige un formato y una calidad válidos.")
    if not tool("ffmpeg") or not tool("ffprobe"):
        raise MediaError("Faltan los conversores de QaesDownloader. Vuelve a instalar la app.")

    def notify(phase, conversion):
        percent = 85 + (14 * (conversion or 0) // 100)
        if conversion_slot is None:
            progress(percent)
        else:
            progress({"progress": percent, "phase": phase, "conversion": conversion})

    data = _extract(url, output, quality, folder, progress, check_cancelled, lambda: notify("merging", None))
    if on_info is not None:
        on_info(data)
    files = [f for f in folder.glob("source.*") if f.is_file() and not f.is_symlink() and f.stat().st_size]
    if len(files) != 1:
        raise MediaError("No se recibió una descarga completa.")
    return _convert(files[0], output, quality, check_cancelled, notify, conversion_slot, data.get("duration"))
