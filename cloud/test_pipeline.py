"""Exercise five isolated workers with real FFmpeg and no external requests."""
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from cloud.policy import worker
from cloud.server import Service
from media import tool


def _offline(source_dir, job, directory, cancel, connection):
    def extract(url, output, quality, folder, progress, *_):
        source = Path(source_dir, job[0] + ".mkv")
        shutil.copyfile(source, folder / "source.mkv")
        progress(80)
        return {}

    with patch("socket.getaddrinfo", return_value=[(None, None, None, None, ("93.184.216.34", 443))]), \
            patch("media._extract", extract):
        worker(job, directory, cancel, connection)


class PipelineTests(unittest.TestCase):
    @unittest.skipUnless(Path("/usr/local/libexec/deno").exists(), "Requires the cloud container")
    def test_runtime_peak_is_serialized(self):
        def run(index):
            source = ("const start=Date.now(); await new Promise(r=>setTimeout(r,250));"
                      "console.log(JSON.stringify([start,Date.now()]))")
            with tempfile.TemporaryDirectory() as root:
                import os
                return json.loads(subprocess.check_output(
                    [tool("deno"), "run", "--no-config", "--no-npm", "--cached-only", "-"],
                    text=True, input=source, timeout=30, env={**os.environ, "DENO_DIR": root},
                ))
        with ThreadPoolExecutor(5) as pool:
            runs = sorted(pool.map(run, range(5)))
        for previous, current in zip(runs, runs[1:]):
            self.assertLessEqual(previous[1], current[0])

    def test_parallel_portrait_and_landscape(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        encoder = tool("ffmpeg")
        if sys.platform == "win32":
            # The Windows distribution decodes VP9 but has no VP9 encoder.
            from imageio_ffmpeg import get_ffmpeg_exe
            encoder = get_ffmpeg_exe()
        for network, size, codec in (("youtube", "1920x1076", "libvpx-vp9"), ("tiktok", "540x960", "libx264")):
            options = ["-deadline", "realtime", "-cpu-used", "8"] if network == "youtube" else []
            subprocess.run([
                encoder, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                f"color=c=purple:s={size}:r=24:d=2", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                "-c:v", codec, "-threads", "1", *options, "-pix_fmt", "yuv420p", "-c:a", "aac",
                "-t", "2", str(Path(root, network + ".mkv")),
            ], check=True, timeout=50)

        service = Service(target=partial(_offline, root))
        self.addCleanup(service.close)
        # The posts are placeholders. The worker gets local synthetic clips.
        horizontal = ("youtube", "https://www.youtube.com/watch?v=AbCdEf1_2-3", "mp4", 1080)
        portrait = ("tiktok", "https://www.tiktok.com/@creator/video/12345678901", "mp4", 1080)
        tasks = [horizontal, horizontal, (*portrait[:3], 360), portrait, (*portrait[:2], "mp3", 192), portrait]
        with service.lock:
            keys = [service.submit(args, "client") for args in tasks]
            self.assertEqual(len(service.active), 5)
            self.assertEqual(list(service.waiting), [keys[-1]])
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            with service.lock:
                self.assertLessEqual(len(service.active), 5)
                if not service.active:
                    break
            time.sleep(.1)
        for key, args in zip(keys, tasks):
            job = service.jobs[key]
            self.assertEqual(job.status["state"], "ready", job.status.get("error"))
            self.assertEqual(job.status["progress"], 100)
            report = subprocess.check_output([
                tool("ffprobe"), "-v", "error", "-show_streams", "-of", "json", str(job.path),
            ], timeout=15)
            streams = {s["codec_type"]: s for s in json.loads(report)["streams"]}
            if args[2] == "mp3":
                self.assertEqual(streams["audio"]["codec_name"], "mp3")
                self.assertNotIn("video", streams)
            else:
                video = streams["video"]
                self.assertEqual(video["codec_name"], "h264")
                self.assertEqual(streams["audio"]["codec_name"], "aac")
                if args[0] == "youtube":
                    self.assertEqual((video["width"], video["height"]), (1920, 1076))
                else:
                    self.assertEqual(video["width"], min(540, args[3]))
                    self.assertGreater(video["height"], video["width"])
