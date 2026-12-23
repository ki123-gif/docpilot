"""Host directory and recovery policy, with no access to the installed site."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from deploy import stack


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.old = self.root / "repo" / "backend" / "storage"
        self.home = self.root / "DocPilotData"
        self.enterContext(patch.dict(os.environ, {}))
        for key in ("DOCPILOT_HOME", "MODEL_DIR", "LLAMA_SERVER"):
            os.environ.pop(key, None)
        self.enterContext(patch.object(stack.paths, "LEGACY", self.old))
        self.enterContext(patch.object(stack.paths, "ROOT", self.root / "repo"))
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.enterContext(patch.object(stack.paths, "WEIGHTS", {
            "one.gguf": sha256(b"one").hexdigest(), "two.gguf": sha256(b"two").hexdigest(),
        }))
        self.enterContext(redirect_stdout(StringIO()))

    def test_external_defaults_and_explicit_paths(self):
        self.assertEqual(stack.paths.model_dir(), self.home / "models")
        self.assertEqual(stack.paths.dev_documents(), self.home / "dev" / "documents")
        os.environ["DOCPILOT_HOME"] = "relative"
        with self.assertRaises(ValueError):
            stack.paths.data_home()
        os.environ["DOCPILOT_HOME"] = str(self.root / "shared files")
        self.assertEqual(stack.paths.model_dir(), self.root / "shared files" / "models")
        os.environ["MODEL_DIR"] = "../weights"
        self.assertEqual(stack.paths.model_dir(), self.root / "repo" / "weights")
        with patch.object(stack, "docker") as docker:
            stack.stack()("config", "--quiet")
            self.assertEqual(docker.call_args.kwargs["env"]["MODEL_DIR"], str(stack.paths.model_dir()))

    def test_legacy_and_copy_do_not_detach_originals(self):
        src = self.old / "models"
        src.mkdir(parents=True)
        (self.old / "documents").mkdir()
        self.assertEqual(stack.paths.model_dir(), src)
        for name in stack.paths.WEIGHTS:
            (src / name).write_bytes(Path(name).stem.encode())
        stack.install_models(src)
        stack.install_models(src)
        self.assertEqual(stack.paths.model_dir(), self.home / "models")
        self.assertEqual((src / "two.gguf").read_bytes(), b"two")
        os.environ["DOCPILOT_HOME"] = str(self.root / "another")
        self.assertEqual(stack.paths.dev_documents(), self.old / "documents")

    def test_bad_source_and_different_destination(self):
        src = self.root / "source"
        src.mkdir()
        (src / "one.gguf").write_bytes(b"one")
        (src / "two.gguf").write_bytes(b"bad")
        with self.assertRaisesRegex(RuntimeError, "SHA-256"):
            stack.install_models(src)
        self.assertFalse(self.home.exists())
        (src / "two.gguf").write_bytes(b"two")
        dest = self.home / "models"
        dest.mkdir(parents=True)
        (dest / "two.gguf").write_bytes(b"keep")
        with self.assertRaisesRegex(RuntimeError, "overwrite"):
            stack.install_models(src)
        self.assertEqual((dest / "two.gguf").read_bytes(), b"keep")
        self.assertFalse((dest / "one.gguf").exists())

    def test_invalid_backup_never_starts_recovery(self):
        with patch.object(stack, "docker") as docker:
            with self.assertRaises(FileNotFoundError):
                stack.restore_new(self.root, 8450)
            docker.assert_not_called()

    def test_used_project_is_rejected(self):
        with patch.object(stack, "docker") as docker:
            docker.return_value.stdout = b"existing"
            with self.assertRaisesRegex(RuntimeError, "already exists"):
                stack.require_unused("docpilot-recovery-" + "0" * 32)
            self.assertEqual(docker.call_count, 1)
