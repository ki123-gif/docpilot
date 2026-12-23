"""Host path policy for the standard-library launchers and development API."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEGACY = ROOT / "backend" / "storage"
WEIGHTS = {
    "Qwen3-0.6B-Q8_0.gguf": "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031",
    "Qwen3-Embedding-0.6B-Q8_0.gguf": "06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439",
}


def data_home() -> Path:
    raw = os.getenv("DOCPILOT_HOME")
    home = Path(raw).expanduser() if raw else Path.home() / "DocPilotData"
    if not home.is_absolute():
        raise ValueError("DOCPILOT_HOME must be an absolute host path")
    return home.resolve()


def model_dir() -> Path:
    override = os.getenv("MODEL_DIR")
    if override:
        # Preserve the base directory used by the existing Compose file.
        return (ROOT / "deploy" / Path(override).expanduser()).resolve()
    target = data_home() / "models"
    if not os.getenv("DOCPILOT_HOME") and not all((target / name).is_file() for name in WEIGHTS):
        if (LEGACY / "models").is_dir():
            return LEGACY / "models"
    return target


def dev_documents() -> Path:
    # Moving models must not detach a development database from its originals.
    old = LEGACY / "documents"
    return old if old.is_dir() else data_home() / "dev" / "documents"


def llama_server() -> Path:
    override = os.getenv("LLAMA_SERVER")
    if override:
        return Path(override).expanduser().resolve()
    target = data_home() / "bin" / "llama-server.exe"
    old = LEGACY / "llama-b13412" / "llama-server.exe"
    return old if not target.is_file() and old.is_file() else target
