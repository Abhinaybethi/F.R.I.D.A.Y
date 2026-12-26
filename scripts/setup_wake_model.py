"""Explicit, one-time install of the official small English Vosk wake model.

Run from the repository root after installing requirements-wake.txt.
No network request is made by importing this file or launching Friday.
"""
from __future__ import annotations

import argparse
import shutil
import stat
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

NAME = "vosk-model-small-en-us-0.15"
URL = f"https://alphacephei.com/vosk/models/{NAME}.zip"
MAX_ARCHIVE = 100 * 1024 * 1024
MAX_EXTRACTED = 300 * 1024 * 1024
ROOT = Path(__file__).resolve().parents[1] / "models" / "wake"


def valid_model(path: Path) -> bool:
    return (path / "am" / "final.mdl").is_file() and (path / "conf" / "model.conf").is_file()


def install(archive: Path | None = None, root: Path = ROOT) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    target = root / NAME
    if valid_model(target):
        return target
    if target.exists():
        raise RuntimeError(f"Incomplete model at {target}; move it aside before retrying.")
    with tempfile.TemporaryDirectory(dir=root, prefix="wake-setup-") as temp:
        work = Path(temp)
        if archive is None:
            archive = work / f"{NAME}.zip"
            with urllib.request.urlopen(URL, timeout=30) as response, archive.open("wb") as out:
                total = 0
                for block in iter(lambda: response.read(1024 * 1024), b""):
                    total += len(block)
                    if total > MAX_ARCHIVE:
                        raise RuntimeError("Model download exceeds expected archive size.")
                    out.write(block)
        if archive.stat().st_size > MAX_ARCHIVE:
            raise RuntimeError("Archive too large.")
        with zipfile.ZipFile(archive) as zf:
            infos = zf.infolist()
            if sum(i.file_size for i in infos) > MAX_EXTRACTED:
                raise RuntimeError("Extracted model exceeds size limit.")
            for info in infos:
                path = PurePosixPath(info.filename)
                if (not path.parts or path.parts[0] != NAME or path.is_absolute()
                        or ".." in path.parts or "\\" in info.filename or ":" in info.filename
                        or stat.S_ISLNK(info.external_attr >> 16)):
                    raise ValueError("Unsafe or unexpected model archive entry.")
            zf.extractall(work)
        if not valid_model(work / NAME):
            raise RuntimeError("The archive is missing the expected Vosk model files.")
        shutil.move(str(work / NAME), str(target))
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Use a manually downloaded official model zip instead.")
    args = parser.parse_args()
    print(f"Wake model installed: {install(args.archive)}")


if __name__ == "__main__":
    main()
