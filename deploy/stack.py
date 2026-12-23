"""Operations for the standalone DocPilot Compose project, never the development DB."""

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import ssl
import subprocess as sp
import sys
import tarfile
import time
import urllib.request
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

HERE = Path(__file__).resolve().parent
# Share path rules with run_models.py without importing the web framework.
sys.path.insert(0, str(HERE.parent / "backend"))
from app import runtime_paths as paths  # noqa: E402

DEFAULT_PROJECT = "docpilot-stack"
DB = ("-U", "docpilot_admin", "-d", "docpilot")
TABLES = ("users", "knowledge_bases", "documents", "document_chunks", "conversations", "messages")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def docker(*args, **options):
    return sp.run(["docker", *args], check=True, cwd=HERE, **options)


def stack(project=DEFAULT_PROJECT, port=None, *, extra_env=None):
    env = os.environ.copy()
    env["MODEL_DIR"] = str(paths.model_dir())
    if extra_env:
        env.update(extra_env)
    if port:
        env["HTTPS_PORT"] = str(port)

    def run(*args, **options):
        return docker("compose", "-p", project, "--env-file", "stack.env.example",
                      "-f", "compose.yaml", *args, env=env, **options)

    return run


def require_unused(project):
    for resource in ("volume", "network", "container"):
        flags = ["-a"] if resource == "container" else []
        existing = docker(resource, "ls", *flags, "-q", "--filter",
                          "label=com.docker.compose.project=" + project, stdout=sp.PIPE)
        require(not existing.stdout.strip(), "Project already exists")


@contextmanager
def scratch(port=None):
    # Cleanup is only allowed for a unique project created by this invocation.
    project = "docpilot-check-" + uuid4().hex
    require_unused(project)
    run = stack(project, port)
    print("Isolated validation:", project, flush=True)
    try:
        yield run
    finally:
        run("down", "-v", "--timeout", "15", stdout=sp.DEVNULL)


def health(run, port, folder=None):
    # Import only this deployment's public root into a short-lived SSL context.
    pem = run("exec", "-T", "edge", "cat", "/data/caddy/pki/authorities/local/root.crt",
              stdout=sp.PIPE).stdout
    context = ssl.create_default_context(cadata=pem.decode("ascii"))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                        urllib.request.HTTPSHandler(context=context))
    site = f"https://localhost:{port}"
    for attempt in range(20):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
                with context.wrap_socket(raw, server_hostname="localhost") as tls:
                    leaf = tls.getpeercert(binary_form=True)
            break
        except (OSError, ssl.SSLError):
            if attempt == 19:
                raise
            time.sleep(1)
    if folder:
        (folder / "leaf.der").write_bytes(leaf)
    for path in ("/health", "/health/db", "/login", "/"):
        with opener.open(site + path, timeout=12) as response:
            require(response.status == 200, path)
            if path.startswith("/health"):
                result = json.load(response)
                require(result.get("status") == "ok", path)
                if path == "/health/db":
                    require(result.get("connection") == "connected", path)
            else:
                require("text/html" in response.headers["Content-Type"], path)
            print("TLS verified", path, response.status, flush=True)
    run("exec", "-T", "api", "python", "-c",
        "import urllib.request as u; print('Internal /docs',u.urlopen('http://127.0.0.1:8001/docs',timeout=5).status)")
    return site


def snapshot(run):
    # Older backups predate the notebook. Preserve their manifest shape until migration.
    has_notebook = run("exec", "-T", "db", "psql", *DB, "-XAt", "-c",
                       "SELECT to_regclass('public.saved_items') IS NOT NULL",
                       stdout=sp.PIPE).stdout.strip() == b"t"
    tables = TABLES + (("saved_items",) if has_notebook else ())
    items = [f"'{t}', (SELECT count(*) FROM {t})" for t in tables]
    items.extend([
        "'revision', (SELECT version_num FROM alembic_version)",
        "'vectors', (SELECT count(*) FROM document_chunks WHERE embedding IS NOT NULL)",
        "'pdfs', (SELECT coalesce(json_object_agg(id::text || '.' || lower(regexp_replace(filename, '^.*[.]', '')), size_bytes), '{}'::json) FROM documents)",
    ])
    sql = "SELECT json_build_object(" + ", ".join(items) + ")"
    return json.loads(run("exec", "-T", "db", "psql", *DB, "-XAt", "-v", "ON_ERROR_STOP=1",
                          "-c", sql, stdout=sp.PIPE).stdout)


def upload_digests(run):
    # JSON lookup also works with databases predating the content_sha256 column.
    sql = """
        SELECT coalesce(json_object_agg(id::text, to_jsonb(d)->>'content_sha256'), '{}'::json)
        FROM documents d WHERE to_jsonb(d)->>'content_sha256' IS NOT NULL
    """
    return json.loads(run("exec", "-T", "db", "psql", *DB, "-XAt", "-v", "ON_ERROR_STOP=1",
                          "-c", sql, stdout=sp.PIPE).stdout)


def verify_originals(files, digests):
    # Archive paths are UUID.ext. Never include document names or fingerprints in errors.
    by_id = {Path(name).stem: value for name, value in files.items()}
    require(len(by_id) == len(files) and all(by_id.get(key) == value for key, value in digests.items()),
            "Document content differs from the upload record")


def digest(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def pdf_hashes(archive, expected):
    found = {}
    with tarfile.open(archive, "r:") as tar:
        for item in tar:
            require(item.isfile() and item.name not in found and item.size == expected.get(item.name),
                    "Unexpected document archive entry")
            with tar.extractfile(item) as data:
                found[item.name] = hashlib.file_digest(data, "sha256").hexdigest()
    require(found.keys() == expected.keys(), "Files do not match document records")
    return found


def pdf_tool(run, action, **streams):
    script = (HERE / "pdf_archive.py").read_text(encoding="utf-8")
    return run("run", "--rm", "-T", "--no-deps", "api", "python", "-c", script, action, **streams)


def backup(run, parent):
    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    dest = parent / name
    dest.mkdir(parents=True, mode=0o700)
    container = run("ps", "-q", "api", stdout=sp.PIPE).stdout.decode().strip()
    require(container and "\n" not in container, "Expected one running API")
    # Stop the only writer while taking the PostgreSQL and document snapshots together.
    try:
        docker("stop", "--timeout", "90", container, stdout=sp.DEVNULL)
        state = snapshot(run)
        originals = upload_digests(run)
        with (dest / "database.dump").open("xb") as dump:
            run("exec", "-T", "db", "pg_dump", *DB, "-Fc", "--no-owner", "--no-acl", stdout=dump)
        with (dest / "documents.tar").open("xb") as archive:
            pdf_tool(run, "save", stdout=archive)
    finally:
        docker("start", container, stdout=sp.DEVNULL)
        for _ in range(45):
            if docker("inspect", "-f", "{{.State.Health.Status}}", container,
                      stdout=sp.PIPE).stdout.strip() == b"healthy":
                break
            time.sleep(1)
        else:
            raise RuntimeError("API did not recover after backup")
    files = pdf_hashes(dest / "documents.tar", state["pdfs"])
    verify_originals(files, originals)
    manifest = {
        "state": state,
        "pdf_sha256": files,
        "sha256": {n: digest(dest / n) for n in ("database.dump", "documents.tar")},
    }
    with (dest / "manifest.json").open("x", encoding="utf-8") as out:
        json.dump(manifest, out, indent=2)
    print("Backup verified:", dest, flush=True)
    return dest


def verified_manifest(source):
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    for name in ("database.dump", "documents.tar"):
        require(digest(source / name) == manifest["sha256"][name], "Checksum mismatch: " + name)
    require(pdf_hashes(source / "documents.tar", manifest["state"]["pdfs"]) == manifest["pdf_sha256"],
            "Document checksum mismatch")
    return manifest


def restore_into(run, source, manifest):
    run("up", "--wait", "--wait-timeout", "120", "--no-build", "db")
    with (source / "database.dump").open("rb") as data:
        run("exec", "-T", "db", "pg_restore", *DB, "--no-owner", "--no-acl",
            "--exit-on-error", "--single-transaction", stdin=data)
    require(snapshot(run) == manifest["state"], "Restored SQL state mismatch")
    run("run", "--rm", "--no-deps", "-T", "migrate")
    with (source / "documents.tar").open("rb") as data:
        actual = json.loads(pdf_tool(run, "restore", stdin=data, stdout=sp.PIPE).stdout)
    require(actual == manifest["pdf_sha256"], "Restored document checksum mismatch")
    verify_originals(actual, upload_digests(run))
    run("run", "--rm", "--no-deps", "-T", "api", "python", "-c",
        "from app.db.session import get_engine\n"
        "with get_engine().connect() as conn:\n"
        "    conn.exec_driver_sql('SELECT count(embedding) FROM document_chunks').one()")
    print("Restore verified:", {k: v for k, v in manifest["state"].items() if k != "pdfs"})


def restore_test(source):
    manifest = verified_manifest(source)
    with scratch() as run:
        restore_into(run, source, manifest)
    return manifest["state"]


def show_paths(project):
    locations = {
        "Data home": paths.data_home(),
        "Models": paths.model_dir(),
        "Host llama.cpp": paths.llama_server(),
        "Host originals (default)": paths.dev_documents(),
        "Backups": paths.data_home() / "backups",
        "Quality reports": paths.data_home() / "reports" / "quality",
    }
    for label, location in locations.items():
        print(f"{label}: {location}")
    print(f"Docker volumes: {project}_postgres, {project}_documents")


def check_models(folder, *, hashes):
    for name, expected in paths.WEIGHTS.items():
        file = folder / name
        require(file.is_file() and file.stat().st_size > 0, f"Missing model: {file}")
        if hashes:
            require(digest(file) == expected, f"Model SHA-256 mismatch: {name}")
            print("Model verified:", name)


def check_model_mount(folder):
    # A valid file on Windows may still be unreadable in the Docker Desktop VM.
    probe = """
from pathlib import Path
import sys
for name, size in zip(sys.argv[1::2], sys.argv[2::2], strict=True):
    file = Path("/models") / name
    with file.open("rb") as handle:
        if file.stat().st_size != int(size) or handle.read(4) != b"GGUF":
            sys.exit(f"Unexpected model in Docker: {name}")
"""
    files = [arg for name in paths.WEIGHTS for arg in (name, str((folder / name).stat().st_size))]
    source = str(folder).replace('"', '""')
    try:
        docker("run", "--rm", "--read-only", "--network", "none", "--mount",
               f'type=bind,"source={source}",target=/models,readonly',
               "python:3.14-slim", "python", "-B", "-c", probe, *files)
    except sp.CalledProcessError as exc:
        raise RuntimeError(f"Docker model mount check failed: {folder}. Check file sharing and image availability.") from exc
    print("Docker read-only model mount verified")


def install_models(source):
    # Verify the complete input pair first. Never move a file or replace a different weight.
    check_models(source, hashes=True)
    target = paths.data_home() / "models"
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, expected in paths.WEIGHTS.items():
        out = target / name
        if out.exists():
            require(out.is_file() and digest(out) == expected, f"Refusing to overwrite {out}")
    for name, expected in paths.WEIGHTS.items():
        out = target / name
        if out.exists():
            continue
        with (source / name).open("rb") as data, out.open("xb") as dest:
            try:
                shutil.copyfileobj(data, dest, length=1024 * 1024)
                dest.flush()
                require(digest(out) == expected, f"Copy verification failed: {name}")
            except BaseException:
                dest.close()
                out.unlink(missing_ok=True)
                raise
    print("Installed in:", target)
    if target.resolve() != paths.model_dir():
        print("MODEL_DIR overrides this destination. Active directory:", paths.model_dir())


def site_health(run):
    published = run("port", "edge", "443", stdout=sp.PIPE).stdout.decode().strip()
    require(published.startswith("127.0.0.1:"), "Expected a loopback-only HTTPS port")
    return health(run, int(published.rsplit(":", 1)[1]))


def restore_new(source, port):
    # Never restore into the primary project, including when it is stopped.
    require(1024 <= port <= 65535, "Choose a port from 1024 to 65535")
    manifest = verified_manifest(source)
    check_models(paths.model_dir(), hashes=False)
    project = "docpilot-recovery-" + uuid4().hex
    require_unused(project)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", port))
    run = stack(project, port)
    print("New recovery project:", project, flush=True)
    restore_into(run, source, manifest)
    run("up", "--no-build", "--wait", "--wait-timeout", "240")
    print("Recovered site:", site_health(run), flush=True)
    print(f"Manage with: python deploy/stack.py --project {project} check")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=DEFAULT_PROJECT, help="Existing local or recovery project")
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("up", "start", "check", "backup", "stop", "e2e", "paths", "preflight"):
        commands.add_parser(name)
    for name in ("restore-test", "restore-new", "install-models"):
        sub = commands.add_parser(name)
        sub.add_argument("directory", type=Path)
        if name == "restore-new":
            sub.add_argument("--port", type=int, default=8450)
    args = parser.parse_args()
    if args.project != DEFAULT_PROJECT:
        if not re.fullmatch(r"docpilot-recovery-[0-9a-f]{32}", args.project):
            parser.error("Expected the exact project name printed by restore-new")
        if args.action not in ("paths", "check", "backup", "stop", "start"):
            parser.error("Use --project only to manage an existing recovery site")
    if args.action == "paths":
        show_paths(args.project)
        return
    if args.action == "install-models":
        install_models(args.directory.resolve())
        return
    if args.action == "e2e":
        from browser_test import browser_test
        browser_test(scratch, health, backup, restore_test)
        return
    if args.action == "restore-test":
        restore_test(args.directory.resolve())
        return
    if args.action == "restore-new":
        restore_new(args.directory.resolve(), args.port)
        return
    run = stack(args.project)
    if args.action == "preflight":
        show_paths(args.project)
        docker("version", "--format", "{{.Server.Version}}")
        run("config", "--quiet")
        check_models(paths.model_dir(), hashes=True)
        check_model_mount(paths.model_dir())
    elif args.action == "stop":
        run("stop")
    elif args.action == "backup":
        backup(run, paths.data_home() / "backups")
    else:
        if args.action == "up":
            check_models(paths.model_dir(), hashes=False)
            run("build", "api", "ocr", "web")
            run("up", "--no-build", "--wait", "--wait-timeout", "240")
        if args.action == "start":
            run("start", "--wait", "--wait-timeout", "240", "db", "embed", "llm", "ocr", "api", "web", "edge")
        site_health(run)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, KeyError, tarfile.TarError, sp.CalledProcessError) as exc:
        raise SystemExit(f"DocPilot: {exc}") from None
