"""Run the offline backend suite from a clean copy against a disposable pgvector DB."""
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def isolated_backend():
    with TemporaryDirectory(prefix="docpilot-tests-") as temp:
        work = Path(temp)
        for name in ("pytest.ini", ".env.example", "backend/alembic.ini", "docs/openapi.json"):
            (work / name).parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT / name, work / name)
        for name in ("app", "alembic", "tests"):
            shutil.copytree(ROOT / "backend" / name, work / "backend" / name,
                            ignore=shutil.ignore_patterns("__pycache__", ".env*", "*.pyc"))

        env = {k: v for k, v in os.environ.items() if k.upper() not in {
            "DEEPSEEK_API_KEY", "LLM_API_KEY", "EMBEDDING_API_KEY", "PYTHONPATH",
        }}
        env.update(POSTGRES_DB="docpilot", POSTGRES_USER="docpilot",
                   POSTGRES_PASSWORD=secrets.token_hex(32), POSTGRES_HOST="127.0.0.1",
                   JWT_SECRET_KEY=secrets.token_hex(32), SQLALCHEMY_ECHO="false",
                   DOCPILOT_CONTAINER="0", DOCPILOT_TEST_MODELS="0", LLM_PROVIDER="local",
                   DOCUMENT_STORAGE_DIR=str(work / "documents"))
        cid = subprocess.check_output([
            "docker", "run", "--rm", "-d", "-p", "127.0.0.1::5432",
            "-e", "POSTGRES_DB", "-e", "POSTGRES_USER", "-e", "POSTGRES_PASSWORD",
            "pgvector/pgvector:pg17",
        ], env=env, text=True).strip()
        try:
            address = subprocess.check_output(["docker", "port", cid, "5432/tcp"], text=True)
            host, port = address.strip().rsplit(":", 1)
            if host != "127.0.0.1" or not port.isdigit():
                raise RuntimeError("Expected one local PostgreSQL port")
            env["POSTGRES_PORT"] = port
            for _ in range(60):
                if subprocess.run(["docker", "exec", cid, "pg_isready", "-q", "-h",
                                   "127.0.0.1", "-U", "docpilot"]).returncode == 0:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("Test database did not start")
            python = [sys.executable, "-B", "-X", "utf8", "-m"]
            subprocess.run([*python, "alembic", "upgrade", "head"], env=env,
                           cwd=work / "backend", check=True)
            yield work, env
        finally:
            subprocess.run(["docker", "stop", cid], check=True, stdout=subprocess.DEVNULL)


def main():
    with isolated_backend() as (work, env):
        subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "pytest", "-q", "--tb=short", "backend/tests"],
                       env=env, cwd=work, check=True)


if __name__ == "__main__":
    main()
