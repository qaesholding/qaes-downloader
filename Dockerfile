FROM python:3.14-slim-trixie AS tools
ARG TARGETARCH
RUN python - "$TARGETARCH" <<'PY'
import hashlib
import io
from pathlib import Path
import platform
import sys
import urllib.request
import zipfile

platforms = {
    "amd64": ("x86_64", "8ce63c0f2940d01c56d01c24669876398f2308ace98791f0648e882e09cb2b63"),
    "arm64": ("aarch64", "1bd35139f9c0834e9b79d251584109cbe645954262f6378de313dae527d98e2c"),
}
arch = sys.argv[1] or {"x86_64": "amd64", "aarch64": "arm64"}[platform.machine()]
target, expected = platforms[arch]
url = f"https://github.com/denoland/deno/releases/download/v2.9.10/deno-{target}-unknown-linux-gnu.zip"
with urllib.request.urlopen(url, timeout=120) as response:
    archive = response.read()
if hashlib.sha256(archive).hexdigest() != expected:
    raise RuntimeError("Deno checksum mismatch")
with zipfile.ZipFile(io.BytesIO(archive)) as package:
    Path("/deno").write_bytes(package.read("deno"))
Path("/deno").chmod(0o755)
PY

FROM python:3.14-slim-trixie
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080 \
    DENO_NO_UPDATE_CHECK=1 MALLOC_ARENA_MAX=2 OMP_NUM_THREADS=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates ffmpeg tini \
    && rm -rf /var/lib/apt/lists/*
COPY --from=tools /deno /usr/local/bin/deno
COPY cloud/requirements.txt /app/cloud/requirements.txt
RUN python -m pip install --no-cache-dir --disable-pip-version-check -r cloud/requirements.txt
COPY media.py phone.py /app/
COPY cloud/__init__.py cloud/server.py cloud/policy.py /app/cloud/
USER 10001:10001
RUN deno --version && ffprobe -version && ffmpeg -version && python -c "import cloud.server, waitress"
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/healthz',timeout=3)"
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["python", "-m", "cloud.server"]
