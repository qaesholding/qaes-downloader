"""Smoke-test a packaged copy in a disposable profile on the build machine."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

windows = sys.platform == "win32"
app = Path(sys.argv[1]).resolve()
binary = app / ("QaesDownloader.exe" if windows else "Contents/MacOS/QaesDownloader")
tools = app / ("_internal/tools" if windows else "Contents/Frameworks/tools")
for tool in ("ffmpeg", "ffprobe", "deno"):
    path = tools / (tool + ".exe" if windows else tool)
    subprocess.run([path, "--version" if tool == "deno" else "-version"], check=True)

with tempfile.TemporaryDirectory() as temp:
    env = os.environ.copy()
    env["LOCALAPPDATA" if windows else "HOME"] = temp
    profile = Path(temp) if windows else Path(temp) / "Library/Application Support"
    database = profile / "QaesDownloader/library.sqlite3"
    process = subprocess.Popen([binary], env=env)
    try:
        for attempt in range(60):
            if process.poll() is not None:
                raise RuntimeError(f"Unexpected exit {process.returncode}")
            if database.is_file():
                break
            time.sleep(.5)
        if not database.is_file():
            raise RuntimeError("The app could not initialize its profile")
        time.sleep(6)
        db = sqlite3.connect(database)
        assert db.execute("SELECT count(*) FROM downloads").fetchone() == (0,)
        db.close()
        if process.poll() is not None:
            raise RuntimeError("App closed during startup")
        print("Packaged app opened with a clean local profile")
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)
