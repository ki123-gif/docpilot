"""Exercise the documented API against an isolated deployment using the sample PDF."""

import json
from pathlib import Path
import subprocess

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
        with (docs / "demo" / "borrowing-guide.pdf").open("rb") as pdf:
            run(*command, script, "--isolated", stdin=pdf)


if __name__ == "__main__":
    main()
