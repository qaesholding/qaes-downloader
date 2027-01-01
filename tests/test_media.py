"""Offline integration checks using short, silent synthetic clips."""
import functools
import json
import subprocess
import tempfile
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from imageio_ffmpeg import get_ffmpeg_exe

from media import QUALITIES, Cancelled, _select_video, download_media, inspect_video, tool
from storage import Library, publish_video


def sample(path, size="1920x1080"):
    subprocess.run([
        get_ffmpeg_exe(), "-nostdin", "-v", "error",
        "-f", "lavfi", "-i", f"color=c=purple:s={size}:r=10:d=0.6",
        "-f", "lavfi", "-i", "anullsrc=channel_layout=mono:sample_rate=44100",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", "0.6", str(path),
    ], check=True)


class FixtureHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class DownloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        sample(cls.root / "sample.mp4")
        sample(cls.root / "vertical.mp4", "360x640")
        handler = functools.partial(FixtureHandler, directory=str(cls.root))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.base = f"http://127.0.0.1:{server.server_port}/"
        threading.Thread(target=server.serve_forever, daemon=True).start()

    def convert(self, name, output, quality):
        with tempfile.TemporaryDirectory(dir=self.root) as job:
            path = download_media(self.base + name, output, quality, Path(job), lambda _: None, lambda: None)
            self.assertEqual(path.suffix, "." + output)
            report = subprocess.check_output([
                tool("ffprobe"), "-v", "error", "-show_streams", "-of", "json", str(path),
            ])
            return {stream["codec_type"]: stream for stream in json.loads(report)["streams"]}

    def test_formats(self):
        self.assertEqual(inspect_video(self.base + "sample.mp4")["title"], "sample")
        for height in QUALITIES["mp4"]:
            with self.subTest(height=height):
                streams = self.convert("sample.mp4", "mp4", height)
                self.assertEqual(streams["video"]["height"], height)
                self.assertEqual(streams["video"]["codec_name"], "h264")
                self.assertEqual(streams["audio"]["codec_name"], "aac")
        for rate in QUALITIES["mp3"]:
            with self.subTest(rate=rate):
                streams = self.convert("sample.mp4", "mp3", rate)
                self.assertNotIn("video", streams)
                self.assertEqual(streams["audio"]["codec_name"], "mp3")
                self.assertEqual(int(streams["audio"]["bit_rate"]), rate * 1000)

    def test_portrait_and_no_upscale(self):
        for request, width in ((240, 240), (1080, 360), (None, 360)):
            video = self.convert("vertical.mp4", "mp4", request)["video"]
            self.assertEqual(video["width"], width)
            self.assertGreater(video["height"], width)

    def test_split_tracks(self):
        audio = {"vcodec": "none", "acodec": "aac"}
        tracks = [{"width": width, "height": 1920, "acodec": "none"} for width in (360, 720, 1080)]
        self.assertEqual(_select_video([audio, *tracks], 480), [tracks[1], audio])
        self.assertEqual(_select_video([audio, *tracks], 1080), [tracks[-1], audio])

    def test_cancel(self):
        def cancel():
            raise Cancelled
        with tempfile.TemporaryDirectory(dir=self.root) as job:
            with self.assertRaises(Cancelled):
                download_media(self.base + "sample.mp4", "mp3", 128, Path(job), lambda _: None, cancel)
            self.assertEqual(list(Path(job).iterdir()), [])

    def test_history_and_duplicate_titles(self):
        library = Library(self.root / "library")
        for index, suffix in enumerate((".mp4", ".mp4", ".mp3")):
            temp = self.root / ("entrada" + suffix)
            temp.write_bytes(bytes([index]))
            path = publish_video(temp, self.root, "Prueba / de título")
            library.remember("Prueba", path)
        recent = library.recent()
        self.assertEqual(len({entry["name"] for entry in recent}), 3)
        self.assertEqual([library.file(row["id"]).read_bytes()[0] for row in recent], [2, 1, 0])
        library.clear()
        self.assertEqual(library.recent(), [])
        self.assertTrue(path.is_file())


if __name__ == "__main__":
    unittest.main()
