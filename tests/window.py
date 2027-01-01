"""Drive the real WebView and Python bridge on a temporary local library."""
import functools
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from unittest.mock import patch

import webview

from app import create_window
from storage import Library
from tests.test_media import FixtureHandler, sample


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        sample(root / "sample.mp4", "480x854")
        library = Library(root / "profile")
        library.set_folder(root / "Descargas")
        handler = functools.partial(FixtureHandler, directory=str(root))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        webview.settings["ALLOW_FILE_URLS"] = False
        window = create_window(library, hidden=True)
        errors = []

        def verify():
            def wait_for(condition):
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    if window.evaluate_js(condition):
                        return
                    time.sleep(.15)
                raise AssertionError((condition, window.evaluate_js("document.body.innerText.slice(0,700)")))

            try:
                if not window.events.loaded.wait(25):
                    raise AssertionError("Native WebView failed to load")
                wait_for("document.querySelector('#quality').value === '1080'")
                wait_for("document.querySelector('.social').naturalWidth > 0")
                with patch("phone._lan_ip", return_value="127.0.0.1"):
                    window.run_js("document.querySelector('#phoneBtn').click();document.querySelector('#phoneStart').click()")
                    wait_for("document.querySelector('#phoneQr').naturalWidth > 0")
                    window.run_js("document.querySelector('#phonePair .dismiss').click()")
                    wait_for("!document.querySelector('#phoneQr').hasAttribute('src') && !document.querySelector('#phoneBtn').disabled")
                window.run_js("document.querySelector('#mp3').click()")
                wait_for("document.querySelector('#quality').value === '192'")
                url = f"http://127.0.0.1:{server.server_port}/sample.mp4"
                window.run_js(f"document.querySelector('#url').value='{url} {url}?copy=2';document.querySelector('#analyze').click()")
                wait_for("document.querySelectorAll('.save:not([hidden])').length === 2")
                window.run_js("""
                    const select = document.querySelector('.format');
                    select.value = 'mp4';
                    select.dispatchEvent(new Event('change'));
                    document.querySelector('.resolution').value = '240';
                    document.querySelector('#saveAll').click()
                """)
                wait_for("document.querySelectorAll('#records article').length === 2")
                assert [row["format"] for row in library.recent()] == ["MP3", "MP4"]
                assert all(library.file(row["id"]).stat().st_size for row in library.recent())
                print("WebView, MP4 & MP3 OK")
            except Exception as error:
                errors.append(error)
            finally:
                window.destroy()

        try:
            webview.start(verify)
        finally:
            server.shutdown()
            server.server_close()
        if errors:
            raise errors[0]


if __name__ == "__main__":
    main()
