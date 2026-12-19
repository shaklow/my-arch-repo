"""Extract only the public Erhai firmware inventory from the pinned Android boot tail."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

archive, output = map(Path, sys.argv[1:])
with zipfile.ZipFile(archive) as z:
    image = z.read("boot.img")
    if hashlib.sha256(image).hexdigest() != z.read("SHA256SUMS").decode().split()[0]:
        sys.exit("Boot checksum mismatch")
offset = image.index(bytes.fromhex("e2e1f5e0")) - 1024
if image[:8] != b'ANDROID!' or offset <= 4096 or offset % 4096:
    sys.exit("Unexpected boot tail")
Path("tail.erofs").write_bytes(image[offset:])
subprocess.run(["fsck.erofs", "--extract=tail", "tail.erofs"], check=True)
root = Path("tail/7.3.7-devices157-erhai/firmware")
inventory = []
for line in Path("firmware.sha256").read_text().splitlines():
    digest, name = line.split("  ")
    source = root / name
    if not source.resolve().is_relative_to(root.resolve()) or source.is_symlink():
        sys.exit("Invalid firmware path")
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        sys.exit("Firmware mismatch: " + name)
    inventory.append(dict(install=name, size=len(data), sha256=digest))
# Preserve paths requested by the existing UniXNU OPD2413 DTB.
for target, original in {
    "awinic/erhai/aw88261_acf.bin": "qcom/sm8750/erhai/aw88261_acf.bin",
    "novatek/nt36536-xn242.bin": "novatek/erhai/novatek_nt36536_fw.bin",
}.items():
    entry = next(row for row in inventory if row["install"] == original)
    (root / target).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(root / original, root / target)
    inventory.append(dict(entry, install=target))
for row in inventory:
    target = output / "usr/lib/firmware" / row["install"]
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(root / row["install"], target)
    target.chmod(0o644)
manifest = output / "usr/share/erhai-firmware/firmware-manifest.json"
manifest.parent.mkdir(parents=True, exist_ok=True)
manifest.write_text(json.dumps(dict(source=archive.name, files=inventory), indent=2) + "\n")
