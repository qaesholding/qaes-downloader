"""Private child process. Read one job from stdin and return small progress records."""
import json
import os
import sys
from pathlib import Path

import media

BIN = Path(os.environ["QAES_BIN"])
JOB = Path.cwd()


def native_tool(name):
    return str(BIN / f"lib{name}.so") if name in {"ffmpeg", "ffprobe"} else None


class AndroidClient(media._SingleVideo):
    def __init__(self, options):
        options["js_runtimes"] = {"quickjs": {"path": str(BIN / "libqjs.so")}}
        options["nopart"] = False
        super().__init__(options)


def send(**fields):
    print(json.dumps(fields, ensure_ascii=True), flush=True)


def check_cancelled():
    if (JOB / "cancel").exists():
        raise media.Cancelled()


def run():
    media.tool = native_tool
    media._SingleVideo = AndroidClient
    request = json.load(sys.stdin)
    kind = request["format"]
    result = {}
    target = media.download_media(
        request["url"], kind, int(request["quality"]), JOB,
        lambda percent: send(progress=percent), check_cancelled,
        on_info=lambda info: result.update(title=info.get("title") or "QaesDownloader"),
    )
    if not target.is_file() or target.stat().st_size < 1:
        raise media.MediaError("No se recibió un archivo completo.")
    send(title=str(result["title"])[:110])


if __name__ == "__main__":
    try:
        run()
    except media.Cancelled:
        send(cancelled=True)
        sys.exit(2)
    except media.MediaError as error:
        send(error=str(error))
        sys.exit(1)
    except (OSError, ValueError, KeyError):
        send(error="No se pudo preparar el archivo. Revisa el espacio disponible y el enlace.")
        sys.exit(1)
