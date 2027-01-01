"""Build an unsigned APK with only JDK 17 and Android SDK platform/build-tools 35."""
import argparse
import base64
from hashlib import sha256
import io
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
from urllib.request import Request, urlopen
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
VERSION = "0.18.1"
BASE = "https://repo.maven.apache.org/maven2/io/github/junkfood02/youtubedl-android"
PACKAGES = {
    "library": "579b5fb480892b1abc2b218c2089699d52759cc8d7ba256bf876453f0365faef",
    "ffmpeg": "0a87ffa6cf912b0fe76c1a99b9107f543ee2f247935fae2c71f0822eb7bc5f49",
}
YTDLP = "https://github.com/yt-dlp/yt-dlp/releases/download/2026.12.12/yt-dlp"
DIGEST = "64dc23fcd1838b1c085d20b4e60c63add7d8847f93348f58f28dc91ddf9a07cf"


def fetch(name, url, digest):
    target = HERE / "build" / "deps" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file() or sha256(target.read_bytes()).hexdigest() != digest:
        with urlopen(Request(url, headers={"User-Agent": "QaesDownloader-Build"}), timeout=150) as r:
            data = r.read()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"Integrity check failed: {name}")
        target.write_bytes(data)
    return target


def assets(abi, out):
    web = ROOT / "web"
    html = (HERE / "index.html").read_text(encoding="utf8")
    for file, mime in [("qaes.png", "image/png"), ("social.svg", "image/svg+xml"),
                       ("brand.svg", "image/svg+xml"), ("jakarta.woff2", "font/woff2")]:
        html = html.replace(file, "data:" + mime + ";base64," + base64.b64encode((web / file).read_bytes()).decode())
    (out / "index.html").write_text(html, encoding="utf8")
    notices = [HERE / "NOTICES.md", ROOT / "LICENSE", web / "OFL.txt", *sorted((HERE / "licenses").glob("*.txt"))]
    (out / "notices.txt").write_text("\n\n".join(
        path.name + "\n" + path.read_text(encoding="utf8") for path in notices), encoding="utf8")
    binaries = {}
    links = []
    with ZipFile(out / "runtime.zip", "w", ZIP_DEFLATED) as package:
        package.write(ROOT / "media.py", "media.py")
        package.write(HERE / "engine.py", "engine.py")
        package.write(fetch("yt-dlp", YTDLP, DIGEST), "yt-dlp", ZIP_STORED)
        for module, digest in PACKAGES.items():
            name = module + "-" + VERSION + ".aar"
            url = f"{BASE}/{module}/{VERSION}/{name}"
            prefix = "python" if module == "library" else "ffmpeg"
            libs = ["libpython.so", "libqjs.so"] if module == "library" else ["libffmpeg.so", "libffprobe.so"]
            with ZipFile(fetch(name, url, digest)) as aar:
                for lib in libs:
                    raw = aar.read(f"jni/{abi}/{lib}")
                    if raw[:4] != b"\x7fELF":
                        raise ValueError(f"Not an Android executable: {lib}")
                    binaries[f"lib/{abi}/{lib}"] = raw
                bundle = aar.read(f"jni/{abi}/lib{prefix}.zip.so")
            with ZipFile(io.BytesIO(bundle)) as native:
                for entry in native.infolist():
                    if entry.is_dir():
                        continue
                    path = f"{prefix}/{entry.filename}"
                    if not entry.filename.startswith("usr/") or ".." in PurePosixPath(path).parts:
                        raise ValueError("Unexpected runtime path")
                    content = native.read(entry)
                    if stat.S_ISLNK(entry.external_attr >> 16):
                        target = content.decode("utf8")
                        if target.startswith("/") or ".." in PurePosixPath(target).parts:
                            raise ValueError("Unexpected runtime link")
                        links.append(path + "\t" + target)
                    else:
                        package.writestr(path, content)
    (out / "links.tsv").write_text("\n".join(links) + "\n", encoding="utf8")
    return binaries


def run(*args):
    subprocess.run([str(arg) for arg in args], check=True)


def build(test):
    abi = "x86_64" if test else "arm64-v8a"
    out = HERE / "build" / abi
    for directory in ("res/drawable", "src", "classes", "assets"):
        (out / directory).mkdir(parents=True, exist_ok=True)
    binaries = assets(abi, out / "assets")
    home = Path(os.environ["ANDROID_HOME"])
    tools = home / "build-tools/35.0.0"
    jar = home / "platforms/android-35/android.jar"
    shutil.copy(ROOT / "site/icon-192.png", out / "res/drawable/qaes.png")
    src = (HERE / "MainActivity.java").read_text(encoding="utf8")
    activity = out / "src/MainActivity.java"
    activity.write_text(src, encoding="utf8")
    downloader = out / "src/Downloader.java"
    java = (HERE / "Downloader.java").read_text(encoding="utf8")
    if test:
        java = java.replace('if (!row.startsWith', 'android.util.Log.i("QAES_TEST", row); if (!row.startsWith')
    downloader.write_text(java, encoding="utf8")
    sources = [activity, downloader]
    if test:
        sources.append(HERE / "Smoke.java")
    manifest = HERE / "AndroidManifest.xml"
    if test:
        template = manifest.read_text(encoding="utf8")
        manifest = out / "AndroidManifest.xml"
        manifest.write_text(template.replace("</manifest>",
            '<instrumentation android:name=".Smoke" android:targetPackage="com.qaesholding.downloader"/>'
            '</manifest>'), encoding="utf8")
    run(tools / "aapt2", "compile", "--dir", out / "res", "-o", out / "resources.zip")
    apk = out / "unaligned.apk"
    run(tools / "aapt2", "link", "-I", jar, "--manifest", manifest, "-o", apk, out / "resources.zip")
    run("javac", "-encoding", "UTF-8", "--release", "8", "-classpath", jar, "-d", out / "classes", *sources)
    run(tools / "d8", "--lib", jar, "--output", out, "--release", "--min-api", 29,
        *sorted((out / "classes").rglob("*.class")))
    with ZipFile(apk, "a", ZIP_DEFLATED) as z:
        z.write(out / "classes.dex", "classes.dex")
        for path, binary in binaries.items():
            z.writestr(path, binary)
        for path in sorted((out / "assets").iterdir()):
            z.write(path, "assets/" + path.name, ZIP_STORED if path.suffix == ".zip" else ZIP_DEFLATED)
    dest = out / ("emulator.apk" if test else "QaesDownloader-Android.apk")
    run(tools / "zipalign", "-f", "-P", "16", "4", apk, dest)
    run(tools / "zipalign", "-c", "-P", "16", "4", dest)
    with ZipFile(dest) as z:
        assert not z.testzip()
        assert "AndroidManifest.xml" in z.namelist()
        assert (b"Lcom/qaesholding/downloader/Smoke;" in z.read("classes.dex")) == test
        assert not any(name.startswith("META-INF/") for name in z.namelist())
        assert set(name for name in z.namelist() if name.startswith("lib/")) == set(binaries)
    print(f"{dest.name} ({abi}), unsigned, SHA-256 {sha256(dest.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--emulator", action="store_true", help="Build a separate x86_64 test package")
    build(parser.parse_args().emulator)
