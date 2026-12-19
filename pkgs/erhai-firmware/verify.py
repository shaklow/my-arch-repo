"""List verified firmware for the Arch Erhai initramfs builder."""
import hashlib
import json
from pathlib import Path
import sys


def verify(root, manifest):
    names = []
    for entry in json.loads(manifest.read_text())["files"]:
        path = root / entry["install"]
        if not path.resolve().is_relative_to(root.resolve()) or path in names:
            raise ValueError(f"Invalid path: {path}")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if path.stat().st_size != entry["size"] or digest != entry["sha256"]:
            raise ValueError(f"Firmware mismatch: {path}")
        names.append(path)
    if len(names) != 83:
        raise ValueError("Incomplete Erhai firmware")
    return names


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--installed-paths":
        sys.exit("Expected --installed-paths MANIFEST")
    for name in verify(Path("/usr/lib/firmware"), Path(sys.argv[2])):
        print(name)
