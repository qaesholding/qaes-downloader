"""Package the desktop app after building the standalone FFmpeg tools."""
from __future__ import annotations

import hashlib
import io
import os
import platform
import shutil
import ssl
import subprocess
import sys
import zipfile
from importlib.metadata import distributions
from pathlib import Path
from urllib.request import Request, urlopen

from app import REPOSITORY, VERSION

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
TOOLS = BUILD / "tools"
NOTICES = BUILD / "Licencias"
WINDOWS = sys.platform == "win32"
ARCH = "arm64" if platform.machine() == "arm64" else "x64"
TARGET = ("Windows-" if WINDOWS else "Mac-") + ARCH
DENO = "2.9.10"
DENO_ASSETS = {
    "Windows-x64": ("x86_64-pc-windows-msvc", "a450f28de01bcad49005eb4a1963883e871c19a0a1f642292882e5d079f3482d"),
    "Mac-arm64": ("aarch64-apple-darwin", "ca251cc3a3e5372d6e3e45fe897f618b85b810996d23397d5c07c2581e7d0b85"),
    "Mac-x64": ("x86_64-apple-darwin", "23cf3f22b41bed39eb3b417f75420125241a6813f82d2e13c582b3d7da54f26c"),
}


def fetch(url):
    request = Request(url, headers={"User-Agent": "QaesDownloader-build"})
    with urlopen(request, timeout=90) as response:
        return response.read()


def get_tools():
    triplet, digest = DENO_ASSETS[TARGET]
    url = f"https://github.com/denoland/deno/releases/download/v{DENO}/deno-{triplet}.zip"
    cache = BUILD / f"deno-{DENO}-{triplet}.zip"
    if not cache.is_file():
        cache.write_bytes(fetch(url))
    if hashlib.sha256(cache.read_bytes()).hexdigest() != digest:
        raise ValueError("Deno checksum mismatch")
    with zipfile.ZipFile(cache) as archive:
        archive.extract("deno.exe" if WINDOWS else "deno", TOOLS)
    for name in ("deno", "ffprobe", "ffmpeg"):
        path = TOOLS / (name + ".exe" if WINDOWS else name)
        path.chmod(0o755)
        subprocess.run([str(path), "--version" if name == "deno" else "-version"], check=True)
        yield "--add-binary"
        yield f"{path}:tools"


def notices():
    NOTICES.mkdir(parents=True, exist_ok=True)
    for file in TOOLS.glob("*.txt"):
        shutil.copy(file, NOTICES)
    for name in ("README.md", "LICENSE"):
        shutil.copy(ROOT / name, NOTICES)
    dependencies = {
        "yt-dlp", "yt-dlp-ejs", "certifi", "brotli", "pyinstaller", "pywebview", "pyperclip", "segno",
        "pythonnet", "typing-extensions", "clr-loader", "cffi", "pycparser", "proxy-tools", "bottle",
    }
    sources = [
        f"QaesDownloader {VERSION} · Hecho por QAES · {REPOSITORY}",
        f"FFmpeg 9.1, x264, dav1d y LAME · {REPOSITORY}/releases/download/v{VERSION}/FFmpeg-sources.zip",
        f"Compilación · {REPOSITORY}/blob/v{VERSION}/packaging/ffmpeg.sh",
        f"Deno {DENO} · https://github.com/denoland/deno/tree/v{DENO}",
    ]
    for dist in distributions():
        name = dist.metadata["Name"].lower().replace("_", "-")
        if name not in dependencies and not name.startswith("pyobjc-"):
            continue
        sources.append(f"{name} {dist.version} · https://pypi.org/project/{name}/{dist.version}/#files")
        for path in dist.files or ():
            if path.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")) and ".dist-info" in str(path):
                shutil.copy(dist.locate_file(path), NOTICES / (name + "-" + path.name))
    python_version = platform.python_version()
    openssl = ssl.OPENSSL_VERSION.split()[1]
    for filename, location in {
        "Python.txt": f"python/cpython/v{python_version}/LICENSE",
        "Deno.txt": f"denoland/deno/v{DENO}/LICENSE.md",
        "OpenSSL.txt": f"openssl/openssl/openssl-{openssl}/LICENSE.txt",
        "proxy-tools.txt": "jtushman/proxy_tools/master/LICENSE.txt",
        "zlib-ng.txt": "zlib-ng/zlib-ng/develop/LICENSE.md",
    }.items():
        url = f"https://raw.githubusercontent.com/{location}"
        (NOTICES / filename).write_bytes(fetch(url))
        sources.append(url)
    if WINDOWS:
        version = "1.0.3856.49"
        url = f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{version}/microsoft.web.webview2.{version}.nupkg"
        with zipfile.ZipFile(io.BytesIO(fetch(url))) as package:
            for entry in ("LICENSE.txt", "NOTICE.txt"):
                (NOTICES / f"WebView2-{entry}").write_bytes(package.read(entry))
    (NOTICES / "Fuentes.txt").write_text("\n".join(sources) + "\n", encoding="utf8")


def mac_icon():
    iconset = BUILD / "QaesDownloader.iconset"
    iconset.mkdir(exist_ok=True)
    for size in (16, 32, 128, 256, 512):
        for scale, suffix in ((1, ""), (2, "@2x")):
            filename = iconset / f"icon_{size}x{size}{suffix}.png"
            subprocess.run(["sips", "-Z", str(size * scale), "assets/qaes.png", "--out", filename], check=True)
    subprocess.run(["iconutil", "-c", "icns", iconset], check=True)
    return "build/QaesDownloader.icns"


def build():
    os.chdir(ROOT)
    args = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed", "--noupx",
        "--name", "QaesDownloader", "--add-data", f"{ROOT / 'web'}:web",
        "--collect-submodules", "yt_dlp.extractor", "--collect-submodules", "yt_dlp.postprocessor",
        "--collect-all", "yt_dlp_ejs", "--copy-metadata", "yt-dlp-ejs", "--exclude-module", "tkinter",
        "--workpath", "build", "--specpath", "build", "--distpath", "dist",
    ]
    args += list(get_tools())
    notices()
    args += ["--add-data", f"{NOTICES}:Licencias"]
    if WINDOWS:
        args += ["--icon", str(ROOT / "assets/qaes.ico"), "--version-file", str(ROOT / "packaging/windows.version")]
    else:
        args += ["--icon", str(ROOT / mac_icon()), "--osx-bundle-identifier", "com.qaesholding.downloader"]
    subprocess.run([*args, "app.py"], check=True)
    if not WINDOWS:
        app = ROOT / "dist" / "QaesDownloader.app"
        plist = app / "Contents" / "Info.plist"
        for key, value in {
            "CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION,
            "NSHumanReadableCopyright": "Hecho por QAES", "LSMinimumSystemVersion": "13.0",
            "NSLocalNetworkUsageDescription": "Conecta el celular por Wi-Fi para guardar las descargas en él.",
            "NSDownloadsFolderUsageDescription": "QaesDownloader guarda los archivos que elijas en Descargas.",
        }.items():
            subprocess.run(["plutil", "-replace", key, "-string", value, plist], check=True)
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", app], check=True)
        subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
        subprocess.run([
            "dmgbuild", "-s", "packaging/dmg.py", "QaesDownloader", f"dist/QaesDownloader-{TARGET}.dmg",
        ], check=True)


if __name__ == "__main__":
    build()
