"""QaesDownloader desktop app. Hecho por QAES."""
from __future__ import annotations

if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()

import base64
import hashlib
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path

import pyperclip
import webview

from media import QUALITIES, Cancelled, MediaError, download_media, inspect_video
from storage import Library, publish_video
from phone import PhoneServer

VERSION = "1.2.0"
REPOSITORY = "https://github.com/qaesholding/qaes-downloader"
WEB = Path(__file__).parent / "web"


def page() -> str:
    """Keep the web UI inside the native window, without opening a listening port."""
    html = (WEB / "index.html").read_text(encoding="utf8")
    css = (WEB / "style.css").read_text(encoding="utf8")
    script = (WEB / "client.js").read_text(encoding="utf8")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = html.replace("SCRIPT_DIGEST", digest)
    html = html.replace('<link rel="stylesheet" href="style.css">', f"<style>{css}</style>")
    html = html.replace('<script src="client.js"></script>', f"<script>{script}</script>")
    for asset, mime in (
        ("brand.svg", "image/svg+xml"), ("social.svg", "image/svg+xml"),
        ("empty.svg", "image/svg+xml"), ("qaes.png", "image/png"), ("jakarta.woff2", "font/woff2"),
    ):
        data = base64.b64encode((WEB / asset).read_bytes()).decode()
        html = html.replace(asset, f"data:{mime};base64,{data}")
    return html


def _open(path: Path) -> None:
    try:
        if sys.platform == "darwin":
            subprocess.run(["/usr/bin/open", str(path)], check=True)
        else:
            os.startfile(path)
    except (OSError, subprocess.CalledProcessError):
        raise MediaError("No se pudo abrir el archivo o la carpeta.") from None


class Desktop:
    """Only public methods are accessible from the bundled page."""

    def __init__(self, library: Library):
        self._library = library
        self._busy = threading.Lock()
        self._cancel = threading.Event()
        self._progress = 0
        self._closing = False
        self._window = None
        self._phone = PhoneServer()
        self._phone_lock = threading.Lock()

    def state(self):
        return {
            "version": VERSION,
            "folder": str(self._library.folder()),
            "history": self._library.recent(),
            "theme": self._library.preference("theme") or "light",
            "qualities": QUALITIES,
        }

    def theme(self, mode):
        if mode in ("light", "dark"):
            self._library.set_preference("theme", mode)

    def paste(self):
        return pyperclip.paste()[:49164]

    def analyze(self, url):
        return inspect_video(url)

    def download(self, url, title, output, quality):
        if self._closing or not self._busy.acquire(blocking=False):
            raise MediaError("Ya hay una descarga en curso.")
        self._progress = 0
        self._cancel.clear()
        try:
            directory = self._library.folder()
            directory.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="qaes-", dir=directory) as temp:
                source = download_media(
                    url, output, quality, Path(temp), self._report, self._check_cancelled,
                )
                self._check_cancelled()
                destination = publish_video(source, directory, title)
            try:
                self._library.remember(title, destination)
            except sqlite3.Error:
                return {"warning": "Archivo guardado. No se pudo actualizar el historial."}
            self._progress = 100
            return {"name": destination.name}
        except Cancelled:
            return {"cancelled": True}
        except OSError:
            raise MediaError("Comprueba el espacio libre y los permisos de la carpeta de destino.") from None
        finally:
            self._busy.release()
            if self._closing:
                self._window.destroy()

    def _check_cancelled(self):
        if self._cancel.is_set():
            raise Cancelled

    def _report(self, percent):
        self._progress = percent

    def progress(self):
        return self._progress

    def cancel(self):
        self._cancel.set()

    def start_phone(self):
        with self._phone_lock:
            if self._closing:
                return None
            try:
                return self._phone.start()
            except Exception:
                self._phone.stop()
                raise MediaError("Conecta tu equipo a una red Wi-Fi privada e inténtalo de nuevo.") from None

    def stop_phone(self):
        with self._phone_lock:
            self._phone.stop()

    def _on_closing(self):
        self._closing = True
        self.stop_phone()
        if self._busy.locked():
            self.cancel()
            return False
        return True

    def choose_folder(self):
        if self._busy.locked():
            raise MediaError("Espera a que termine la descarga para cambiar de carpeta.")
        folder = self._library.folder()
        result = self._window.create_file_dialog(
            webview.FileDialog.FOLDER, directory=str(folder if folder.is_dir() else folder.parent)
        )
        if result:
            self._library.set_folder(Path(result[0]))
        return str(self._library.folder())

    def open_folder(self):
        folder = self._library.folder()
        folder.mkdir(parents=True, exist_ok=True)
        _open(folder)

    def play(self, key):
        path = self._library.file(key)
        if path is None:
            raise MediaError("El archivo se movió o se eliminó.")
        _open(path)

    def clear(self):
        self._library.clear()

    def project(self):
        webbrowser.open(REPOSITORY)


def create_window(library: Library, hidden=False) -> webview.Window:
    bridge = Desktop(library)
    window = webview.create_window(
        "QaesDownloader", html=page(), js_api=bridge, width=1180, height=820,
        min_size=(700, 540), background_color="#f8f9fd", text_select=True, hidden=hidden,
    )
    bridge._window = window
    window.events.closing += bridge._on_closing
    return window


def main():
    webview.settings["ALLOW_FILE_URLS"] = False
    create_window(Library())
    webview.start(gui="edgechromium" if os.name == "nt" else None)


if __name__ == "__main__":
    main()
