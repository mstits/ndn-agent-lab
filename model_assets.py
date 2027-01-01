"""Fetch the pinned English model once. The Rust loader also checks every asset."""
import hashlib
from pathlib import Path
import subprocess
import tempfile

MODEL = Path(__file__).resolve().parent / ".build/potion"
REV = "bf8b056651a2c21b8d2565580b8569da283cab23"
BASE = f"https://huggingface.co/minishlab/potion-base-8M/resolve/{REV}"
FILES = {
    "config.json": (202, "2a6ac0e9aaa356a68a5688070db78fc3a464fefe85d2f06a1905ce3718687553"),
    "tokenizer.json": (683666, "e67e803f624fb4d67dea1c730d06e1067e1b14d830e2c2202569e3ef0f70bb50"),
    "model.safetensors": (30236760, "f65d0f325faadc1e121c319e2faa41170d3fa07d8c89abd48ca5358d9a223de2"),
}


def valid(path, size, digest):
    if not path.is_file() or path.is_symlink() or path.stat().st_size != size:
        return False
    return hashlib.sha256(path.read_bytes()).hexdigest() == digest


def install(directory=MODEL):
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        for name, (size, digest) in FILES.items():
            final = directory / name
            if valid(final, size, digest):
                continue
            target = Path(tmp) / name
            subprocess.run(["curl", "--fail", "--location", "--silent", "--show-error",
                            "--proto", "=https", "--proto-redir", "=https", "--retry", "2",
                            "--max-time", "120", "--max-filesize", str(size), "--output", target,
                            f"{BASE}/{name}"], check=True)
            if not valid(target, size, digest):
                raise ValueError(f"Unexpected model file {name}")
            target.replace(final)
    return directory


if __name__ == "__main__":
    print(install())
