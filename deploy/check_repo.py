"""Check the Git index, including staged changes. Never print configuration values."""
from pathlib import Path, PurePosixPath
import subprocess

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = {".env.example", "deploy/stack.env.example"}
PRIVATE = ("backend/storage/", "deploy/local/", "deploy/backups/", "docpilotdata/")
SUFFIXES = (".gguf", ".gguf.part", ".safetensors", ".pyc", ".dump", ".pem", ".key", ".private", ".pfx")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def forbidden(name):
    path = PurePosixPath(name.lower())
    return (name.lower().startswith(PRIVATE)
            or path.name.endswith(SUFFIXES)
            or any(part in path.parts for part in ("__pycache__", ".venv", "node_modules", ".next"))
            or (name not in TEMPLATES and (path.name.startswith(".env.") or path.name.endswith(".env"))))


def main():
    paths = git("ls-files", "-z").decode("utf-8").split("\0")[:-1]
    problems = [f"Unexpected tracked path: {name!r}" for name in paths if forbidden(name)]
    for name in sorted(TEMPLATES):
        if name not in paths:
            problems.append(f"Missing template: {name}")
            continue
        for number, line in enumerate(git("show", ":" + name).decode("utf-8-sig").splitlines(), 1):
            key, sep, value = line.partition("=")
            key = key.strip().removeprefix("export ").strip().upper()
            if (sep and not key.startswith("#") and value.strip()
                    and key.endswith(("PASSWORD", "SECRET", "KEY", "TOKEN"))):
                problems.append(f"{name}:{number} must not contain a credential value")
    if problems:
        raise SystemExit("\n".join(problems))
    print(f"Checked {len(paths)} tracked paths and {len(TEMPLATES)} configuration templates.")


if __name__ == "__main__":
    main()
