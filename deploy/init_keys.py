"""Create private, per-project credentials once. Never print their values."""

import os
import secrets
from pathlib import Path

for volume, filename, group in (
    ("admin-key", "postgres_password", 999),
    ("db-key", "postgres_password", 10001),
    ("jwt-key", "jwt_secret_key", 10001),
):
    path = Path("/run", volume, filename)
    if not path.exists():
        with path.open("x", encoding="ascii") as stream:
            stream.write(secrets.token_hex(32))
    if path.stat().st_size != 64:
        raise SystemExit("Unexpected secret length. Check the key volume.")
    os.chown(path, 0, group)
    path.chmod(0o440)
