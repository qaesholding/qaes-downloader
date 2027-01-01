"""Archivos de salida y biblioteca local del usuario de Windows."""
from __future__ import annotations

import ctypes
import os
import re
import sqlite3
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
        directory = directory or (Path(os.environ["LOCALAPPDATA"]) / "QaesDownloader")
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

    def folder(self) -> Path:
        with closing(sqlite3.connect(self.database)) as db:
            row = db.execute("SELECT value FROM preferences WHERE name='folder'").fetchone()
        return Path(row[0]) if row else downloads_folder()

    def set_folder(self, folder: Path) -> None:
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT OR REPLACE INTO preferences VALUES ('folder', ?)", (str(folder),))

    def remember(self, title: str, path: Path) -> None:
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT INTO downloads (title,path) VALUES (?,?)", (title, str(path)))
            db.execute("DELETE FROM downloads WHERE id NOT IN (SELECT id FROM downloads ORDER BY id DESC LIMIT 100)")

    def recent(self) -> list[tuple[str, str, str]]:
        with closing(sqlite3.connect(self.database)) as db:
            return db.execute("SELECT title, path, saved_at FROM downloads ORDER BY id DESC").fetchall()

    def clear(self) -> None:
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("DELETE FROM downloads")


def publish_video(source: Path, directory: Path, title: str) -> Path:
    """Renombra un archivo completo dentro del volumen de destino, sin sobrescribir."""
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', " ", title)
    title = " ".join(title.split())[:96].rstrip(" .") or "Video"
    if os.path.isreserved(title + ".mp4"):
        title = "Video " + title
    index = 1
    while True:
        suffix = f" ({index})" if index > 1 else ""
        destination = directory / (title + suffix + ".mp4")
        try:
            source.rename(destination)
            return destination
        except FileExistsError:
            index += 1
