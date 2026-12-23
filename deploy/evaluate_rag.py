"""Run DocPilot's synthetic, local-only RAG benchmark in a disposable deployment."""
import argparse
import base64
from datetime import UTC, datetime
import hashlib
import io
import json
from pathlib import Path
import subprocess

from stack import paths, scratch

HERE = Path(__file__).resolve().parent
QUALITY = HERE / "quality"
OUTPUT = paths.data_home() / "reports" / "quality"


def make_pdf(pages):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen.canvas import Canvas

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    buffer = io.BytesIO()
    canvas = Canvas(buffer, invariant=True)
    for text in pages:
        canvas.setFont("STSong-Light", 12)
        for index, start in enumerate(range(0, len(text), 40)):
            canvas.drawString(48, 760 - index * 22, text[start:start + 40])
        canvas.showPage()
    canvas.save()
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def collect(corpus):
    files = {key: make_pdf(doc["pages"]) for key, doc in corpus["documents"].items()}
    script = (QUALITY / "probe.py").read_text(encoding="utf-8")
    with scratch() as run:
        run("up", "--no-build", "--wait", "--wait-timeout", "240", "api")
        image = run("images", "-q", "api", stdout=subprocess.PIPE).stdout.decode().strip()
        result = run("exec", "-T", "api", "python", "-B", "-X", "utf8", "-c", script, "--isolated",
                     input=json.dumps({**corpus, "files": files}).encode(), stdout=subprocess.PIPE)
    return {**json.loads(result.stdout), "image": image}


def main():
    from quality.metrics import evaluate, validate

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail on a quality gate violation")
    args = parser.parse_args()
    corpus = json.loads((QUALITY / "cases.json").read_text(encoding="utf-8"))
    validate(corpus)
    raw = collect(corpus)
    digest = hashlib.sha256(json.dumps(corpus, sort_keys=True).encode()).hexdigest()
    report = evaluate(corpus, raw)
    now = datetime.now(UTC)
    report.update(created=now.isoformat(timespec="seconds"), dataset=digest)
    folder = OUTPUT / now.strftime("%Y%m%dT%H%M%SZ")
    folder.mkdir(parents=True)
    data = json.dumps(report, ensure_ascii=False, indent=2)
    (folder / "results.json").write_text(data + "\n", encoding="utf-8")
    template = (QUALITY / "report.html").read_text(encoding="utf-8")
    (folder / "report.html").write_text(template.replace("__REPORT__", data.replace("<", "\\u003c")),
                                        encoding="utf-8")
    print(json.dumps(report["metrics"], ensure_ascii=False, indent=2))
    print("Report:", folder / "report.html")
    for warning in report["warnings"]:
        print("WARNING:", warning)
    if report["metrics"]["errors"] or (args.check and report["warnings"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
