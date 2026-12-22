"""Run inside an isolated API container as the non-root document owner."""

import hashlib
import json
import os
import sys
import tarfile
from pathlib import Path
from uuid import UUID


directory = Path("/data/documents")
extensions = {".pdf", ".docx", ".txt", ".md", ".markdown", ".png", ".jpg", ".jpeg"}
if sys.argv[1] == "save":
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as archive:
        for file in sorted(directory.iterdir()):
            if file.suffix not in extensions:
                continue
            if file.is_symlink() or not file.is_file():
                raise ValueError("Expected a regular file")
            archive.add(file, arcname=file.name, recursive=False)
elif sys.argv[1] == "restore":
    if any(directory.iterdir()):
        raise ValueError("Restore requires an empty volume")
    restored = {}
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as archive:
        for entry in archive:
            suffix = Path(entry.name).suffix
            name = str(UUID(Path(entry.name).stem)) + suffix
            if (suffix not in extensions or not entry.isfile() or entry.name != name
                    or not 0 < entry.size <= 10 * 1024 * 1024):
                raise ValueError("Invalid document entry")
            path = directory / name
            with open(path, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as output, \
                    archive.extractfile(entry) as data:
                while block := data.read(1024 * 1024):
                    output.write(block)
            with path.open("rb") as data:
                restored[name] = hashlib.file_digest(data, "sha256").hexdigest()
    print(json.dumps(restored))
else:
    raise ValueError("Unknown archive action")
