"""Run the two local llama.cpp model endpoints used by the example configuration."""

import subprocess
import time
from pathlib import Path


STORAGE = Path(__file__).resolve().parent / "storage"
SERVER = STORAGE / "llama-b13412" / "llama-server.exe"


def start(model: str, port: int, *options: str) -> subprocess.Popen:
    weights = STORAGE / "models" / f"{model}-Q8_0.gguf"
    if not weights.is_file():
        raise SystemExit(f"Missing model: {weights}")
    return subprocess.Popen(
        [
            str(SERVER), "--model", str(weights), "--alias", model,
            "--host", "127.0.0.1", "--port", str(port),
            "--no-ui", "--parallel", "1", "--threads", "4",
            "--no-warmup", "--log-disable", *options,
        ]
    )


def main() -> None:
    if not SERVER.is_file():
        raise SystemExit(f"Missing llama.cpp CPU server: {SERVER}")
    processes = []
    try:
        processes.append(start(
            "Qwen3-Embedding-0.6B", 18181, "--embedding", "--pooling", "last",
            "--ctx-size", "4096", "--batch-size", "4096", "--ubatch-size", "4096",
        ))
        processes.append(start("Qwen3-0.6B", 18182, "--ctx-size", "8192", "--reasoning", "off"))
        print("Starting local model servers on ports 18181 and 18182. Press Ctrl+C to stop.", flush=True)
        while all(process.poll() is None for process in processes):
            time.sleep(1)
        raise SystemExit("A model server stopped. Check the model files and ports.")
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
            process.wait()


if __name__ == "__main__":
    main()
