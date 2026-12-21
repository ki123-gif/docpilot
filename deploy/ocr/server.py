"""Private, stateless OCR for DocPilot. No database, file mounts or model credentials."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from time import monotonic

from PIL import Image, ImageOps

MAX_PIXELS = 24_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS
SLOT = BoundedSemaphore(1)


def execute(command, deadline, data=None):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    return subprocess.run(command, input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=min(remaining, 15), check=True).stdout


def recognize(data, expected, deadline):
    with Image.open(BytesIO(data), formats=[expected]) as image:
        width, height = image.size
        if max(width, height) > 16000 or width * height > MAX_PIXELS or getattr(image, "n_frames", 1) > 1:
            raise OverflowError
        frame = ImageOps.exif_transpose(image)
        if frame.has_transparency_data:
            rgba = frame.convert("RGBA")
            frame = Image.new("RGB", frame.size, "white")
            frame.paste(rgba, mask=rgba.getchannel("A"))
        gray = ImageOps.autocontrast(frame.convert("L"))
        side = max(gray.size)
        factor = min(2, max(1400, min(side, 2800)) / side)
        if factor != 1:
            gray = gray.resize(tuple(max(1, round(n * factor)) for n in gray.size), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        gray.save(buffer, format="PNG")

    output = execute(["tesseract", "stdin", "stdout", "-l", "chi_sim+eng", "--psm", "6"],
                     deadline, buffer.getvalue()).decode("utf-8")
    # Tesseract inserts spaces between Chinese characters. Preserve English word boundaries.
    return re.sub(r"(?<=[\u3400-\u9fff])[ \t]+(?=[\u3400-\u9fff])", "", output).strip()


def process(data, kind, pages):
    deadline = monotonic() + 55
    if kind != "pdf":
        return [recognize(data, "PNG" if kind == "png" else "JPEG", deadline)]
    result = []
    with TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "input.pdf"
        pdf.write_bytes(data)
        for page in pages:
            # Render one requested page at a time. Never use user-provided paths.
            png = execute(["pdftoppm", "-f", str(page), "-l", str(page), "-singlefile",
                           "-scale-to", "2200", "-png", str(pdf)], deadline)
            result.append(recognize(png, "PNG", deadline))
    return result


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # No document content, request paths or identifiers in logs.

    def reply(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(200 if self.path == "/health" else 404, {})

    def do_POST(self):
        kind = self.path.removeprefix("/recognize/")
        if kind not in {"pdf", "jpg", "jpeg", "png"} or not self.path.startswith("/recognize/"):
            return self.reply(404, {})
        if not SLOT.acquire(blocking=False):
            return self.reply(503, {})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            pages = [int(x) for x in self.headers.get("X-Pages", "1").split(",")]
            if not (0 < length <= 10 * 1024 * 1024 and 1 <= len(pages) <= 20
                    and pages == sorted(set(pages)) and min(pages) >= 1 and max(pages) <= 300):
                return self.reply(400, {})
            self.connection.settimeout(10)
            data = self.rfile.read(length)
            if len(data) != length:
                return self.reply(400, {})
            texts = process(data, kind, pages)
            self.reply(200, {"pages": texts})
        except (subprocess.TimeoutExpired, TimeoutError):
            self.reply(504, {})
        except (Image.DecompressionBombError, OverflowError):
            self.reply(413, {})
        except (OSError, ValueError, SyntaxError, subprocess.CalledProcessError):
            self.reply(422, {})
        finally:
            SLOT.release()


if __name__ == "__main__":
    if not {"chi_sim", "eng"} <= set(subprocess.check_output(["tesseract", "--list-langs"], text=True).split()):
        raise RuntimeError("OCR language data unavailable")
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
