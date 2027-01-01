"""Archivos de salida y biblioteca local del usuario de Windows y macOS."""
from __future__ import annotations

import ctypes
import os
import re
import sqlite3
import sys
import uuid
from contextlib import closing
from pathlib import Path


def downloads_folder() -> Path:
    """Respeta la carpeta Descargas configurada por Windows."""
    if os.name == "nt":
        folder_id = uuid.UUID("374DE290-123F-4565-9164-39C4925E467B")
        guid = (ctypes.c_byte * 16).from_buffer_copy(folder_id.bytes_le)
        result = ctypes.c_wchar_p()
        try:
            code = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(result))
            if code == 0 and result.value:
                return Path(result.value) / "QaesDownloader"
        finally:
            ctypes.windll.ole32.CoTaskMemFree(result)
    return Path.home() / "Downloads" / "QaesDownloader"


class Library:
    def __init__(self, directory: Path | None = None):
        if directory is None:
            if sys.platform == "darwin":
                directory = Path.home() / "Library" / "Application Support" / "QaesDownloader"
            else:
                directory = Path(os.environ["LOCALAPPDATA"]) / "QaesDownloader"
        directory.mkdir(parents=True, exist_ok=True)
        self.database = directory / "library.sqlite3"
        with closing(sqlite3.connect(self.database)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS preferences (
                    name TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS downloads (
                    id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    path TEXT NOT NULL,
                    saved_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
                );
            """)

    def preference(self, name: str) -> str | None:
        with closing(sqlite3.connect(self.database)) as db:
            row = db.execute("SELECT value FROM preferences WHERE name=?", (name,)).fetchone()
        return row[0] if row else None

    def set_preference(self, name: str, value: str) -> None:
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT OR REPLACE INTO preferences VALUES (?,?)", (name, value))

    def folder(self) -> Path:
        return Path(self.preference("folder") or downloads_folder())

    def set_folder(self, folder: Path) -> None:
        self.set_preference("folder", str(folder))

    def remember(self, title: str, path: Path) -> None:
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT INTO downloads (title,path) VALUES (?,?)", (title, str(path)))
            db.execute("DELETE FROM downloads WHERE id NOT IN (SELECT id FROM downloads ORDER BY id DESC LIMIT 100)")

    def recent(self) -> list[dict]:
        with closing(sqlite3.connect(self.database)) as db:
            rows = db.execute("SELECT id, title, path, saved_at FROM downloads ORDER BY id DESC").fetchall()
        records = []
        for key, title, path, date in rows:
            file = Path(path)
            try:
                size = file.stat().st_size
            except OSError:
                size = 0
            records.append({
                "id": key, "title": title, "date": date, "size": size,
                "format": file.suffix[1:].upper(), "name": file.name,
            })
        return records

    def file(self, key: int) -> Path | None:
        with closing(sqlite3.connect(self.database)) as db:
            row = db.execute("SELECT path FROM downloads WHERE id=?", (key,)).fetchone()
        if row:
            path = Path(row[0])
            if path.suffix.lower() in {".mp4", ".mp3"} and path.is_file() and not path.is_symlink():
                return path
        return None

    def clear(self) -> None:
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("DELETE FROM downloads")


def publish_video(source: Path, directory: Path, title: str) -> Path:
    """Renombra un archivo completo dentro del volumen de destino, sin sobrescribir."""
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', " ", title)
    title = " ".join(title.split())[:96].rstrip(" .") or "Video"
    extension = source.suffix.lower()
    if extension not in {".mp3", ".mp4"}:
        raise ValueError("Formato inválido.")
    if os.name == "nt" and os.path.isreserved(title + extension):
        title = "Video " + title
    while len(title.encode("utf-8")) > 210:
        title = title[:-1]
    index = 1
    while True:
        suffix = f" ({index})" if index > 1 else ""
        destination = directory / (title + suffix + extension)
        try:
            # On macOS rename replaces existing files. Reserve our own name first.
            with destination.open("xb"):
                pass
        except FileExistsError:
            index += 1
            continue
        try:
            source.replace(destination)
        except OSError:
            destination.unlink(missing_ok=True)
            raise
        return destination
