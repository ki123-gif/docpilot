"""Exercise the documented API against an isolated deployment using the sample PDF."""

import base64
import json
from pathlib import Path
import subprocess

from ocr_samples import samples
from stack import scratch


def main():
    here = Path(__file__).resolve().parent
    docs = here.parent / "docs"
    script = (here / "e2e" / "api.py").read_text(encoding="utf-8")
    spec = json.loads((docs / "openapi.json").read_text(encoding="utf-8"))
    with scratch() as run:
        # Only the API and its dependencies. No host ports, no development DB.
        run("up", "--no-build", "--wait", "--wait-timeout", "240", "api")
        command = ("exec", "-T", "api", "python", "-B", "-c")
        output = run(*command, "from urllib.request import urlopen; import sys; "
                     "sys.stdout.buffer.write(urlopen('http://127.0.0.1:8001/openapi.json', "
                     "timeout=8).read())", stdout=subprocess.PIPE)
        if spec != json.loads(output.stdout):
            raise RuntimeError("Live API schema differs from docs/openapi.json")
        files, chinese = samples()
        files["sample"] = (docs / "demo" / "borrowing-guide.pdf").read_bytes()
        files["update"] = (docs / "demo" / "borrowing-update.md").read_bytes()
        payload = {"chinese": chinese, "files": {k: base64.b64encode(v).decode() for k, v in files.items()}}
        run(*command, script, "--isolated", input=json.dumps(payload).encode())


if __name__ == "__main__":
    main()
