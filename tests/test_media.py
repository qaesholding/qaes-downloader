"""Offline integration checks using short, silent synthetic clips."""
import functools
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import contextmanager
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from imageio_ffmpeg import get_ffmpeg_exe

import media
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

    def test_select_compatible_tracks_without_losing_resolution_or_audio(self):
        avc = {"width": 1080, "height": 1920, "vcodec": "avc1.640028", "acodec": "none"}
        vp9 = {**avc, "vcodec": "vp9"}
        aac = {"vcodec": "none", "acodec": "mp4a.40.2"}
        opus = {"vcodec": "none", "acodec": "opus"}
        self.assertEqual(_select_video([avc, vp9, aac, opus], 1080), [avc, aac])
        self.assertEqual(_select_video([{**avc, "width": 720}, vp9, opus], 1080), [vp9, opus])
        combined = {**vp9, "acodec": "opus"}
        self.assertEqual(_select_video([avc, combined], 1080), [combined])

    def test_cloud_direct_mp4(self):
        events = []
        with tempfile.TemporaryDirectory(dir=self.root) as job, patch(
            "media._run_ffmpeg", side_effect=AssertionError("A compatible MP4 should pass through")
        ):
            result = download_media(self.base + "sample.mp4", "mp4", 1080, Path(job),
                                    events.append, lambda: None, conversion_slot=object())
            self.assertEqual(result.read_bytes(), (self.root / "sample.mp4").read_bytes())
        self.assertEqual(events[-1], {"phase": "finalizing", "progress": 99, "conversion": 100})

    def test_cloud_copies_video_when_only_audio_needs_conversion(self):
        with tempfile.TemporaryDirectory(dir=self.root) as job:
            source = Path(job) / "source.mkv"
            subprocess.run([
                get_ffmpeg_exe(), "-nostdin", "-v", "error", "-i", str(self.root / "vertical.mp4"),
                "-c:v", "copy", "-c:a", "libmp3lame", str(source),
            ], check=True)
            with patch("media._run_ffmpeg", wraps=media._run_ffmpeg) as run:
                # A sentinel that cannot be entered guards against waiting for a video slot.
                result = media._convert(source, "mp4", 1080, lambda: None, lambda *_: None, object())
            command = run.call_args.args[0]
            self.assertEqual(command[command.index("-c:v") + 1], "copy")
            video, audio, _ = media._probe(result)
            self.assertEqual((video["width"], video["height"], audio["codec_name"]), (360, 640, "aac"))

    def test_cloud_vp9_tracks_real_progress_without_upscale(self):
        subprocess.run([
            get_ffmpeg_exe(), "-nostdin", "-v", "error",
            "-f", "lavfi", "-i", "color=c=purple:s=1920x1076:r=24:d=1.5",
            "-f", "lavfi", "-i", "anullsrc=channel_layout=mono:sample_rate=48000",
            "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-threads", "2",
            "-c:a", "libopus", "-t", "1.5", str(self.root / "sample.webm"),
        ], check=True)
        events = []

        @contextmanager
        def slot():
            self.assertEqual(events[-1]["phase"], "awaiting_conversion")
            yield
            self.assertEqual(events[-1]["phase"], "converting")

        with tempfile.TemporaryDirectory(dir=self.root) as job, patch(
            "media._run_ffmpeg", wraps=media._run_ffmpeg
        ) as run:
            result = download_media(self.base + "sample.webm", "mp4", 1080, Path(job),
                                    events.append, lambda: None, conversion_slot=slot())
            command = run.call_args.args[0]
            self.assertNotIn("-vf", command)
            self.assertEqual(command[command.index("-threads:v") + 1], "1")
            video, audio, _ = media._probe(result)
            self.assertEqual((video["width"], video["height"]), (1920, 1076))
            self.assertEqual((video["codec_name"], video["pix_fmt"], audio["codec_name"]),
                             ("h264", "yuv420p", "aac"))
        phases = [event for event in events if isinstance(event, dict)]
        self.assertEqual(phases[0]["phase"], "awaiting_conversion")
        self.assertTrue(any(0 < event["conversion"] < 100 for event in phases))
        self.assertEqual(phases[-1], {"phase": "finalizing", "progress": 99, "conversion": 100})

    def test_ffmpeg_clock_heartbeat_and_indeterminate_progress(self):
        child = [sys.executable, "-u", "-c", (
            'import time; print("out_time_us=1234000"); time.sleep(.6); print("out_time_us=2345000")'
        )]
        for duration, expected in [(720_000_000, [0, 0]), (0, [None, None])]:
            events = []
            self.assertEqual(media._run_ffmpeg(child, duration, events.append, lambda: None), 0)
            self.assertEqual(events, expected)

    def test_ffmpeg_cancels_even_when_silent(self):
        checks = iter([False, True])

        def cancel():
            if next(checks):
                raise Cancelled

        with self.assertRaises(Cancelled):
            media._run_ffmpeg([sys.executable, "-c", "import time; time.sleep(8)"], 0, self.fail, cancel)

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
