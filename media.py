"""Extrae videos accesibles por HTTP(S) mediante yt-dlp."""
from __future__ import annotations

import logging
import math
import re
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

import yt_dlp


class MediaError(Exception):
    """Un problema que se puede mostrar en la ventana."""


class Cancelled(Exception):
    """El usuario canceló la operación en curso."""


_PUBLIC = "Usa un video que se pueda ver sin iniciar sesión."
_INVALID = "Pega la dirección de una publicación o un video (HTTP o HTTPS)."
_LOG = logging.Logger("qaesdownloader.media")
_LOG.addHandler(logging.NullHandler())


def normalize(url: str) -> str:
    """Valida un enlace directo; conserva las consultas que identifican el video."""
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
            or (parts.port is not None and parts.port == 0)
            or parts.username is not None
            or parts.password is not None
        ):
            raise ValueError
        return parts._replace(fragment="").geturl()
    except ValueError:
        raise MediaError(_INVALID) from None


def _tool(name: str) -> str | None:
    if getattr(sys, "frozen", False):
        local = Path(sys.executable).parent / "tools" / f"{name}.exe"
        if local.is_file():
            return str(local)
    return shutil.which(name)


def ffmpeg() -> str | None:
    return _tool("ffmpeg")


class _SingleVideo(yt_dlp.YoutubeDL):
    def process_ie_result(self, ie_result, download=True, extra_info=None):
        kind = ie_result.get("_type", "video")
        if kind not in {"video", "url", "url_transparent"} or ie_result.get("additional_urls"):
            raise MediaError("Usa el enlace de un solo video. Las listas y álbumes no son compatibles.")
        if ie_result.get("is_live") or ie_result.get("live_status") in {"is_live", "is_upcoming", "post_live"}:
            raise MediaError("Espera a que se publique la grabación de la transmisión.")
        if ie_result.get("availability") not in {None, "public", "unlisted"}:
            raise MediaError(_PUBLIC)
        return super().process_ie_result(ie_result, download, extra_info)


def _message(error: Exception, merge: bool) -> str:
    msg = str(error).lower()
    if "requested format" in msg:
        if not merge:
            return "No hay un MP4 compatible. Instala FFmpeg si el video y el audio vienen por separado."
        return "La calidad MP4 elegida no está disponible. Vuelve a analizar el enlace."
    if any(word in msg for word in ("login", "log in", "sign in", "cookie", "private", "forbidden", "403")):
        return _PUBLIC
    if "429" in msg or "rate-limit" in msg:
        return "La plataforma limitó las solicitudes. Vuelve a intentarlo en unos minutos."
    if any(word in msg for word in ("timeout", "timed out", "getaddrinfo", "network", "connection")):
        return "No se pudo conectar. Revisa tu conexión e inténtalo de nuevo."
    if "ffmpeg" in msg:
        return "No se pudo combinar el audio y el video. Comprueba la instalación de FFmpeg."
    if "no space" in msg or "disk full" in msg:
        return "No hay espacio suficiente en el disco."
    if "unsupported url" in msg:
        return "Este enlace no es compatible. Prueba con la dirección de la publicación."
    if "drm" in msg:
        return "La plataforma protege este video con DRM."
    if "only images" in msg or "no video" in msg:
        return "Esta publicación no contiene un video descargable."
    return "No se pudo obtener el video. Comprueba el enlace o prueba con otra publicación."


def _extract(
    url: str,
    quality: str = "best",
    folder: Path | None = None,
    progress: Callable[[float], None] | None = None,
    check_cancelled: Callable[[], None] = lambda: None,
) -> dict:
    url = normalize(url)
    if quality != "best" and not re.fullmatch(r"[1-9][0-9]{0,4}", quality):
        raise MediaError("Selecciona una calidad válida.")

    video = "[ext=mp4]" + ("" if quality == "best" else f"[height={quality}]")
    merger = ffmpeg()
    runtimes = {}
    for tool in ("deno", "node"):
        executable = _tool(tool)
        if executable:
            runtimes[tool] = {"path": executable}
    last = 0.0

    def select_format(context):
        selectors = [f"b{video}"]
        if merger:
            selectors.insert(0, f"bv*{video}+ba[ext=m4a]")
        if not any(fmt.get("acodec") != "none" for fmt in context["formats"]):
            selectors.append(f"bv{video}")
        return client.build_format_selector("/".join(selectors))(context)

    def hook(event):
        nonlocal last
        check_cancelled()
        total = event.get("total_bytes") or event.get("total_bytes_estimate")
        if progress and total and event.get("status") == "downloading":
            fraction = min(1.0, (event.get("downloaded_bytes") or 0) / total)
            track = event.get("info_dict") or {}
            if track.get("vcodec") == "none":
                percent = 87.0 + 10.0 * fraction
            else:
                percent = (87.0 if track.get("acodec") == "none" else 97.0) * fraction
            if percent - last >= 1:
                last = percent
                progress(last)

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
        "format_sort": ["res", "vcodec:h264"],
        "merge_output_format": "mp4",
        "ffmpeg_location": merger,
        "js_runtimes": runtimes,
        "progress_hooks": [hook],
    }
    if folder is not None:
        options.update(paths={"home": str(folder.resolve())}, outtmpl="video.%(ext)s")

    try:
        check_cancelled()
        with _SingleVideo(options) as client:
            result = client.extract_info(url, download=folder is not None)
        check_cancelled()
        if not result:
            raise MediaError("No se pudo obtener el video.")
        return result
    except (MediaError, Cancelled):
        raise
    except Exception as error:
        check_cancelled()
        raise MediaError(_message(error, bool(merger))) from None


def inspect_video(url: str, check_cancelled: Callable[[], None] = lambda: None) -> dict:
    data = _extract(url, check_cancelled=check_cancelled)
    site = urlsplit(data.get("webpage_url") or url).hostname or "Video"
    qualities = [{"id": "best", "label": "Mejor calidad"}]
    formats = data.get("formats") or []
    can_merge = ffmpeg() and any(
        f.get("ext") == "m4a" and f.get("vcodec") == "none" for f in formats
    )
    silent = all(f.get("acodec") == "none" for f in formats)
    sizes = {}
    for fmt in formats:
        height = fmt.get("height")
        if (
            fmt.get("ext") == "mp4"
            and fmt.get("vcodec") != "none"
            and (can_merge or silent or fmt.get("acodec") != "none")
            and isinstance(height, int) and height > 0
        ):
            sizes[height] = min(height, fmt.get("width") or height)
    best = data.get("height")
    if best in sizes:
        qualities[0]["label"] += f" · {sizes[best]}p"
    for height in sorted(sizes, reverse=True):
        if height != best:
            qualities.append({"id": str(height), "label": f"{sizes[height]}p"})

    duration = data.get("duration")
    return {
        "title": str(data.get("title") or site)[:240],
        "site": site.removeprefix("www."),
        "duration": duration if isinstance(duration, (float, int)) and math.isfinite(duration) else None,
        "qualities": qualities,
    }


def download_video(
    url: str,
    quality: str,
    folder: Path,
    progress: Callable[[float], None],
    check_cancelled: Callable[[], None],
) -> Path:
    """Produce un MP4 completo en la carpeta temporal de la descarga."""
    _extract(url, quality, folder, progress, check_cancelled)
    target = folder / "video.mp4"
    if not target.is_file() or target.is_symlink() or not target.stat().st_size:
        raise MediaError("No se pudo guardar un archivo MP4 completo.")
    return target
