"""Stage reviewed Phonewave packages for the signed ARM64 repository."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import tempfile

from repo_index import indexed_packages

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://packages.denialwm.org/phone/aarch64"
FPR = "AE4108FA5E91E26BE0EE331E0F5B3AD16E023091"
POLICY = ROOT / "pkgs/denial-phone.json"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def fetch(url, path, limit):
    subprocess.run(["curl", "-fsSL", "--proto", "=https", "--retry", "2", "--max-time", "90",
                    "--max-filesize", str(limit), "-o", path, url], check=True)
    require(0 < path.stat().st_size <= limit, "invalid download size")


def verify(home, signature, path):
    status = subprocess.check_output([
        "gpg", "--homedir", home, "--batch", "--no-auto-key-retrieve", "--status-fd", "1",
        "--verify", signature, path], text=True)
    valid = [line.split()[-1] for line in status.splitlines() if line.startswith("[GNUPG:] VALIDSIG ")]
    require(valid == [FPR], "unexpected Denial signing key")


def archive(path):
    with subprocess.Popen(["zstd", "-dc", "--memory=64MB", path], stdout=subprocess.PIPE) as proc:
        data = proc.stdout.read(32 * 1024**2 + 1)
        proc.stdout.close()
        require(len(data) <= 32 * 1024**2 and proc.wait() == 0, "invalid or oversized archive")
    return tarfile.open(fileobj=io.BytesIO(data), mode="r:")


def catalog(work, home):
    key = work / "denial.asc"
    fetch("https://packages.denialwm.org/denial-repo-key.asc", key, 65536)
    subprocess.run(["gpg", "--batch", "--homedir", home, "--import", key], check=True)
    db = work / "denial-phone.db"
    sig = work / "db.sig"
    fetch(f"{BASE}/denial-phone.db", db, 4 * 1024**2)
    fetch(f"{BASE}/denial-phone.db.sig", sig, 65536)
    verify(home, sig, db)
    entries = {}
    with archive(db) as repo:
        for item in repo:
            if item.isfile() and item.name.endswith("/desc"):
                fields = dict(field.split("\n", 1) for field in
                              repo.extractfile(item).read().decode().strip().split("\n\n"))
                name = fields["%NAME%"]
                require(name not in entries, "duplicate upstream package")
                entries[name] = fields
    return entries


def inspect(pkg, name, version, rule):
    allowed = rule["files"]
    seen = set()
    dirs = {str(parent) for path in allowed for parent in PurePosixPath(path).parents}
    meta = {}
    with archive(pkg) as contents:
        for member in contents:
            path = member.name
            require(path not in seen and not member.mode & 0o7022 and
                    member.uid == member.gid == 0 and not any("xattr" in k.lower()
                    for k in member.pax_headers), "duplicate, privileged or writable entry")
            seen.add(path)
            if member.isdir() and path in dirs:
                continue
            require(member.isfile(), "unexpected directory or link")
            if path in {".BUILDINFO", ".MTREE"}:
                continue
            data = contents.extractfile(member).read()
            if path == ".PKGINFO":
                for line in data.decode().splitlines():
                    if line and not line.startswith("#"):
                        k, v = line.split(" = ", 1)
                        meta.setdefault(k, []).append(v)
                continue
            require(path in allowed, "unreviewed payload, hook or install script")
            if allowed[path] == "elf":
                require(data.startswith(b"\x7fELF\x02\x01") and data[18:20] == b"\xb7\x00"
                        and member.mode == 0o755, "expected ARM64 executable")
            else:
                require(member.mode == 0o644 and hashlib.sha256(data).hexdigest() == allowed[path],
                        "changed service, D-Bus policy or license")
    require(set(allowed) <= seen, "missing reviewed file")
    require(meta.get("pkgname") == [name] and meta.get("pkgver") == [version] and
            meta.get("arch") == ["aarch64"] and meta.get("license") == ["MIT"],
            "changed identity, architecture or license")
    require(sorted(meta.get("depend", [])) == sorted(rule["depends"]), "changed dependencies")
    require(not set(meta).intersection({"conflict", "replaces", "provides", "backup", "optdepend"}),
            "new package relationship or configuration")


def owners(database):
    files = database.with_name("myarchrepo.files.tar.gz")
    require(files.is_file() and database.is_file(), "need existing signed repository indexes")
    indexed = indexed_packages(database)
    require(indexed_packages(files) == indexed, "inconsistent repository indexes")
    result = {}
    with tarfile.open(files) as repo:
        for member in repo:
            if member.isfile() and member.name.endswith("/files"):
                name = member.name.split("/")[0].rsplit("-", 2)[0]
                for path in repo.extractfile(member).read().decode().splitlines():
                    if path.startswith("usr/") and not path.endswith("/"):
                        result.setdefault(path, set()).add(name)
    return result


def check_conflicts(name, rule, existing):
    for path in rule["files"]:
        require(not existing.get(path, set()) - {name}, f"file conflict: {path}")
    subprocess.run(["pacman", "-Sp", "--noconfirm", *rule["depends"]],
                   stdout=subprocess.DEVNULL, check=True)
    result = subprocess.run(["pacman", "-Fq", *rule["files"]], capture_output=True)
    require(result.returncode == 1 and not result.stdout and not result.stderr,
            "Arch file conflict or file lookup failure")


def stage(name, rule, entry, current, assets, work, home, out, existing):
    version = entry["%VERSION%"]
    require(re.fullmatch(r"[0-9][a-zA-Z0-9.+_~]*-[0-9]+", version), "unexpected version")
    filename = f"{name}-{version}-aarch64.pkg.tar.zst"
    require(filename == entry["%FILENAME%"], "unexpected filename")
    digest = entry["%SHA256SUM%"]
    if current:
        order = int(subprocess.check_output(["vercmp", version, current["%VERSION%"]]))
        require(order >= 0, "upstream version rollback")
        if order == 0:
            require(current["%SHA256SUM%"] == digest, "same-version replacement")
            if {filename, filename + ".sig"} <= assets:
                print(f"{name} already current")
                return
    pkg = work / filename
    fetch(f"{BASE}/{filename}", pkg, 16 * 1024**2)
    require(pkg.stat().st_size == int(entry["%CSIZE%"]) and
            hashlib.sha256(pkg.read_bytes()).hexdigest() == digest, "size or hash mismatch")
    sig = work / "package.sig"
    sig.write_bytes(base64.b64decode(entry["%PGPSIG%"], validate=True))
    verify(home, sig, pkg)
    inspect(pkg, name, version, rule)
    check_conflicts(name, rule, existing)
    require(not (out / filename).exists(), "already staged")
    pkg.rename(out / filename)
    print(f"Staged {filename}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("assets", type=Path)
    args = parser.parse_args()
    policies = json.loads(POLICY.read_text())
    paths = [p for rule in policies.values() for p in rule["files"]]
    require(len(paths) == len(set(paths)), "overlapping allowlist")
    existing = owners(args.database)
    indexed = indexed_packages(args.database)
    assets = set(args.assets.read_text().splitlines())
    with tempfile.TemporaryDirectory(dir=args.database.parent) as tmp:
        work = Path(tmp)
        home = work / "gpg"
        home.mkdir(mode=0o700)
        entries = catalog(work, home)
        for name, rule in policies.items():
            try:
                stage(name, rule, entries[name], indexed.get(name), assets, work, home,
                      args.database.parent, existing)
            except (ValueError, KeyError, OSError, subprocess.CalledProcessError, tarfile.TarError) as exc:
                reason = str(exc) if type(exc) is ValueError else type(exc).__name__
                print(f"::warning title=Denial phone review::{name} held: {reason}")


if __name__ == "__main__":
    main()
