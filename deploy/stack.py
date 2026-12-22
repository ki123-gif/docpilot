"""Operations for the standalone DocPilot Compose project, never the development DB."""

import argparse
import hashlib
import json
import os
import socket
import ssl
import subprocess as sp
import tarfile
import time
import urllib.request
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

HERE = Path(__file__).resolve().parent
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
    if extra_env:
        env.update(extra_env)
    if port:
        env["HTTPS_PORT"] = str(port)

    def run(*args, **options):
        return docker("compose", "-p", project, "--env-file", "stack.env.example",
                      "-f", "compose.yaml", *args, env=env, **options)

    return run


@contextmanager
def scratch(port=None):
    # Cleanup is only allowed for a unique project created by this invocation.
    project = "docpilot-check-" + uuid4().hex
    for resource in ("volume", "network", "container"):
        flags = ["-a"] if resource == "container" else []
        existing = docker(resource, "ls", *flags, "-q", "--filter",
                          "label=com.docker.compose.project=" + project, stdout=sp.PIPE)
        require(not existing.stdout.strip(), "Scratch project already exists")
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


def restore_test(source):
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    for name in ("database.dump", "documents.tar"):
        require(digest(source / name) == manifest["sha256"][name], "Checksum mismatch: " + name)
    require(pdf_hashes(source / "documents.tar", manifest["state"]["pdfs"]) == manifest["pdf_sha256"],
            "Document checksum mismatch")
    with scratch() as run:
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
    return manifest["state"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("up", "check", "backup", "stop", "e2e"):
        commands.add_parser(name)
    commands.add_parser("restore-test").add_argument("directory", type=Path)
    args = parser.parse_args()
    if args.action == "e2e":
        from browser_test import browser_test
        browser_test(scratch, health, backup, restore_test)
        return
    if args.action == "restore-test":
        restore_test(args.directory.resolve())
        return
    run = stack()
    if args.action == "stop":
        run("stop")
    elif args.action == "backup":
        backup(run, HERE / "backups")
    else:
        if args.action == "up":
            run("build", "api", "ocr", "web")
            run("up", "--no-build", "--wait", "--wait-timeout", "240")
        published = run("port", "edge", "443", stdout=sp.PIPE).stdout.decode().strip()
        require(published.startswith("127.0.0.1:"), "Expected a loopback-only HTTPS port")
        health(run, int(published.rsplit(":", 1)[1]))


if __name__ == "__main__":
    main()
