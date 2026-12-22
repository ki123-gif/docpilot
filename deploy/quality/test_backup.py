"""Archive checks run on synthetic data without Docker or document volumes."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
import tempfile
import unittest
from uuid import uuid4

from deploy.stack import pdf_hashes, verify_originals


class BackupTests(unittest.TestCase):
    def test_changed_content_same_length_and_legacy_files(self):
        key = str(uuid4())
        name = key + ".pdf"
        legacy = str(uuid4()) + ".txt"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "documents.tar"
            with tarfile.open(path, "w") as archive:
                for filename in (name, legacy):
                    entry = tarfile.TarInfo(filename)
                    entry.size = 4
                    archive.addfile(entry, BytesIO(b"data"))
            files = pdf_hashes(path, {name: 4, legacy: 4})
        verify_originals(files, {key: sha256(b"data").hexdigest()})
        verify_originals(files, {})
        with self.assertRaisesRegex(RuntimeError, "differs") as failure:
            verify_originals(files, {key: sha256(b"edit").hexdigest()})
        self.assertNotIn(key, str(failure.exception))

    def test_missing_or_ambiguous_original_is_rejected(self):
        key = str(uuid4())
        with self.assertRaises(RuntimeError):
            verify_originals({}, {key: "expected"})
        with self.assertRaises(RuntimeError):
            verify_originals({key + ".pdf": "a", key + ".jpg": "b"}, {key: "a"})
